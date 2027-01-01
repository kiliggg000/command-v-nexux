"""Technical stage-2 rule extraction, review and held-out forecast diagnostics."""

from dataclasses import asdict
from tempfile import NamedTemporaryFile
from pathlib import Path
import json, sqlite3, hashlib
from flask import request, abort, jsonify
import numpy as np
import MOQ規則導入服務 as importer
from 銷量來源 import SOURCE
from 需求預測 import now, CUT
from functools import lru_cache
import sys

sys.path.append(str(Path(__file__).parent / ".forecast_lib"))


def candidate(y, t, k):
    try:
        from lightgbm import LGBMRegressor
    except (ImportError, OSError):
        return None
    train = np.lib.stride_tricks.sliding_window_view(y[:, :CUT], 5, axis=1).reshape(
        -1, 5
    )
    train = train[np.isfinite(train).all(axis=1)]
    if not len(train):
        return None
    model = LGBMRegressor(
        n_estimators=80, num_leaves=20, n_jobs=2, random_state=42, verbosity=-1
    )
    model.fit(train[:, :4], train[:, 4])
    features = y[k[:, None], t[:, None] - np.arange(4, 0, -1)]
    return np.maximum(0, model.booster_.predict(features, num_threads=2))[:, None]


def preview(path, f, label):
    raw = importer.discover(str(path))
    out = []
    issues = list(raw["issues"])
    master = {r["sku"]: r for r in f.rows}
    for b in raw["blocks"]:
        rules, bad = importer.extract_rules(
            b,
            b["suggested_kind"],
            b["scope_type"],
            master,
            raw["sha256"],
            source_file=label,
        )
        issues.extend(bad)
        for rule in rules:
            r = asdict(rule)
            r["status"] = "unconfirmed"
            out.append(r)
    return dict(
        source=raw["sha256"], rules=out, issues=issues, blocks=len(raw["blocks"])
    )


def attach(app, db, f):
    with sqlite3.connect(db) as con:
        con.execute(
            "CREATE TABLE IF NOT EXISTS rule_review(id INTEGER PRIMARY KEY, stamp TEXT, note TEXT, report TEXT, digest TEXT)"
        )

    @lru_cache(maxsize=1)
    def comparison():
        t, k, obs, models = f.sample("test", 1)
        pred = candidate(f.y, t, k)
        if pred is not None:
            models["LightGBM"] = pred
        return obs, models

    @app.post("/rules")
    def rules():
        if request.headers.get(
            "Origin", request.host_url.rstrip("/")
        ) != request.host_url.rstrip("/"):
            abort(403)
        b = request.get_json()
        with sqlite3.connect(db) as con:
            if b.get("op") == "history":
                return jsonify(
                    con.execute(
                        "select id,stamp,note,digest from rule_review order by id desc"
                    ).fetchall()
                )
            if b.get("op") == "read":
                row = con.execute(
                    "select report,digest from rule_review where id=?", (b["id"],)
                ).fetchone()
                if not row or hashlib.sha256(row[0].encode()).hexdigest() != row[1]:
                    abort(409)
                return jsonify(json.loads(row[0]))
            if b.get("op") == "band":
                band = float(b["band"])
                if not 0 <= band <= 99:
                    abort(400)
                obs, models = comparison()
                total = obs[np.isfinite(models["company"][:, 0])].sum()
                mask = np.isfinite(models["company"][:, 0])
                return jsonify(
                    n=int(mask.sum()),
                    wape={
                        k: (
                            float(np.abs(obs[mask] - m[mask]).sum() / total * 100)
                            if total
                            else None
                        )
                        for k, m in models.items()
                    },
                    rates={
                        k: (
                            float(
                                np.mean(
                                    np.abs(obs[mask] - m[mask]) <= band * m[mask] / 100
                                )
                                * 100
                            )
                            if mask.any()
                            else None
                        )
                        for k, m in models.items()
                    },
                )
            with NamedTemporaryFile(suffix=".csv") as tmp:
                if b.get("text"):
                    tmp.write(b["text"].encode("utf-8-sig"))
                    label = "manual.csv"
                else:
                    import pandas as pd

                    tmp.write(
                        pd.read_excel(
                            SOURCE, sheet_name="MOQ Sample", header=None, dtype=str
                        )
                        .to_csv(index=False, header=False)
                        .encode("utf-8-sig")
                    )
                    label = SOURCE.name + " / MOQ Sample"
                tmp.flush()
                result = preview(tmp.name, f, label)
                for issue in result["issues"]:
                    issue["sheet"] = label
                for r in result["rules"]:
                    r["source_sheet"] = label
            if b.get("op") == "save":
                note = b["note"].strip()
                if not note or not result["rules"] or b["source"] != result["source"]:
                    abort(409)
                payload = json.dumps(result, ensure_ascii=False, allow_nan=False)
                con.execute(
                    "insert into rule_review(stamp,note,report,digest) values(?,?,?,?)",
                    (
                        now(),
                        note[:250],
                        payload,
                        hashlib.sha256(payload.encode()).hexdigest(),
                    ),
                )
            return jsonify(result)
