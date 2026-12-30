import os as _os, sys as _sys
_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
for _n in sorted(_os.listdir(_ROOT)):
    _p = _os.path.join(_ROOT, _n)
    if _os.path.isdir(_p) and _n[:2].isdigit() and _p not in _sys.path:
        _sys.path.insert(0, _p)

"""Versioned local integration run. Never writes source data."""

import sys, json, hashlib, uuid
from datetime import datetime, timezone
import pandas as pd
from 生成模擬資料 import ROOT, LABEL, fixture
from 核對資料表關聯 import validate
from 重建決策時點庫存 import build, outcomes
from 歷史訂購決策模型 import decide
from 歷史決策誤差評估 import evaluate, walk_forward

BASE = ROOT.parents[1]
ARCHIVE = BASE / "outputs" / "drill"


def digest(b):
    return hashlib.sha256(b).hexdigest()


def encode(x):
    return json.dumps(
        x, ensure_ascii=False, default=str, sort_keys=True, indent=2
    ).encode()


def save(files, config, result, owner, root=ARCHIVE):
    ts = datetime.now(timezone.utc)
    rid = ts.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex
    folder = root / rid
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)

    def write(n, b):
        f = folder / n
        with f.open("xb") as h:
            h.write(b)
        f.chmod(0o400)
        return digest(b)

    source = {
        n: dict(copy=f"input{i}", sha256=write(f"input{i}", files[n]))
        for i, n in enumerate(sorted(files))
    }
    code = {
        p.name: write(p.name + ".txt", p.read_bytes())
        for p in sorted(BASE.glob("*.py"))
    }
    results = {k: write(k + ".json", encode(v)) for k, v in result.items()}
    manifest = dict(
        owner=owner,
        imported=ts.isoformat(),
        dataset=digest(encode(source)),
        mapping=digest(encode(config.get("config", config))),
        model="v0.3-" + digest(encode(code))[:16],
        output=rid,
        source=source,
        code=code,
        results=results,
        config=config,
        python=sys.version,
        pandas=pd.__version__,
    )
    write("manifest.json", encode(manifest))
    return folder


def verify(folder):
    m = json.loads((folder / "manifest.json").read_bytes())
    return all(
        digest((folder / f).read_bytes()) == h
        for f, h in [(s["copy"], s["sha256"]) for s in m["source"].values()]
        + [(n + ".json", h) for n, h in m["results"].items()]
        + [(n + ".txt", h) for n, h in m["code"].items()]
    )


def chronological(p, a):
    dates = sorted({x["DecisionDate"] for x in p})
    if len(dates) < 3:
        return dict(status="时点不足")
    # Fit on train only. Select identity or ratio on labels available before holdout.
    cal, test = dates[-2:]
    train = [x for x in p if x["DecisionDate"] < cal]
    labels = {(x["Batch"], x["SKU"]): x for x in a}

    def pairs(group, cut=None):
        for x in group:
            y = labels.get((x["Batch"], x["SKU"]))
            if (
                y
                and y.get("Quantity") is not None
                and (
                    cut is None
                    or (
                        y.get("OutcomeKnownAt") is not None
                        and y["OutcomeKnownAt"] < cut
                    )
                )
            ):
                yield x["Quantity"], y["Quantity"]

    fit = list(pairs(train, cal))
    valid = list(pairs([x for x in p if x["DecisionDate"] == cal], test))
    hold = list(pairs([x for x in p if x["DecisionDate"] == test]))
    total = sum(x for x, y in fit)
    if not total or not valid or not hold:
        return dict(status="可见标签不足")
    ratio = sum(y for x, y in fit) / total

    def mae(g, c):
        return sum(abs(y - c * x) for x, y in g) / len(g)

    chosen = min([1, ratio], key=lambda c: mae(valid, c))
    return dict(
        train=dates[:-2],
        calibration=cal,
        test=test,
        N=[len(fit), len(valid), len(hold)],
        ratio=ratio,
        selected=chosen,
        testMAE=mae(hold, 1),
        diagnosticMAE=mae(hold, chosen),
    )


def run(files):
    d, report = validate(files)
    result = dict(
        validation=report, orphans=report["orphans"], duplicates=report["duplicates"]
    )
    for auto in [False, True]:
        inputs, trace = build(d, report, auto)
        pred, status = decide(inputs, auto)
        actual = outcomes(d)
        scores, errors, diag, cov = evaluate(pred, actual)
        result["auto" if auto else "known"] = dict(
            snapshots=trace,
            status=status,
            actual=actual,
            pred=pred,
            coverage=cov,
            metrics=[m for m in scores if m["维度"] == "All"],
            errors=errors,
            diagnosis=diag,
            split=chronological(pred, actual),
        )
    return result


def execute():
    files = {p.stem.rsplit("_", 1)[-1]: p.read_bytes() for p in ROOT.glob("*.csv")}
    if files != fixture():
        raise ValueError("TEST ONLY 数据与固定生成版本不符")
    result = run(files)
    folder = save(
        {k + ".csv": v for k, v in files.items()},
        dict(
            mapping="TEST ONLY relational v1",
            zone="Asia/Hong_Kong",
            units="CASE × Pack / EA",
            split="expanding train, penultimate calibration, last holdout",
            modes=["known", "auto"],
        ),
        result,
        LABEL,
    )
    if not verify(folder):
        raise ValueError("归档校验失败")
    return folder


if __name__ == "__main__":
    print(execute())
