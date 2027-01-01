from 需求預測 import Forecasts, ROOT, HORIZONS, NAMES, VERSION
import csv, io, math
from flask import (
    Flask,
    jsonify,
    request,
    abort,
    send_from_directory,
    Response,
    redirect,
)
from pathlib import Path
from 追單入口 import home, check
from 方案比較 import run


def create_app(f):
    web = Flask(__name__, static_folder=None)
    web.config.update(
        MAX_CONTENT_LENGTH=32768, TRUSTED_HOSTS=["127.0.0.1", "localhost"]
    )
    web.json.ensure_ascii = False
    web.add_url_rule("/demo", view_func=home)
    web.add_url_rule("/plan", view_func=run, methods=["POST"])
    web.add_url_rule("/check", view_func=check)

    @web.after_request
    def secure(r):
        r.headers["Cache-Control"] = "no-store"
        r.headers["X-Frame-Options"] = "DENY"
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "no-referrer"
        return r

    @web.get("/")
    def ui():
        return send_from_directory(Path(__file__).parent, "預測工作台.html")

    @web.get("/assets/<name>")
    def asset(name):
        if name not in ("介面.js", "工作台.css"):
            abort(404)
        return send_from_directory(Path(__file__).parent, name)

    @web.get("/api/quality")
    def quality():
        return jsonify(f.quality)

    @web.get("/api/catalog")
    def catalog():
        return jsonify(f.rows)

    def sku_id(k):
        if k not in f.idx:
            abort(404)
        return f.idx[k]

    @web.get("/api/item/<sku>")
    def detail(sku):
        return jsonify(f.detail(sku_id(sku)))

    @web.get("/api/scores")
    def report():
        return jsonify(
            {p: {h: f.summary[p, h] for h in HORIZONS} for p in ("selection", "test")}
        )

    def horizon(i):
        h = request.args.get("weeks", "lead")
        if h == "lead":
            return max(1, int(f.leads[i]))
        if not h.isdigit() or len(h) > 3 or not 1 <= int(h) <= f.active.shape[1]:
            abort(400)
        return int(h)

    @web.get("/api/v1/forecast/<sku>")
    def demand(sku):
        i = sku_id(sku)
        return jsonify(f.output(i, horizon(i)))

    def csvfile(name, rows):
        def stream():
            buf = io.StringIO()
            writer = csv.writer(buf)
            buf.write("\ufeff")
            for n, row in enumerate(rows):
                writer.writerow(row)
                if n % 500 == 0:
                    yield buf.getvalue()
                    buf.seek(0)
                    buf.truncate()
            yield buf.getvalue()

        return Response(
            stream(),
            content_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=" + name + ".csv"},
        )

    @web.get("/export/forecast")
    def forecasts():
        k = request.args.get("sku")
        ids = range(len(f.ids)) if k is None else [sku_id(k)]
        horizon(ids[0])
        h = request.args.get("weeks", "lead")

        def rows():
            cols = [
                "sku",
                "model",
                "basis",
                "status",
                "origin",
                "lead_weeks",
                "horizon",
                "unit",
                "source",
                "input_source",
                "version",
                "generated_at",
                "dataset_sha256",
            ]
            yield cols + ["week_offset", "forecast_units"]
            for i in ids:
                o = f.output(i, max(1, int(f.leads[i])) if h == "lead" else int(h))
                for w in o["weekly"]:
                    yield [o[a] for a in cols] + [w["offset"], w["units"]]

        return csvfile("forecast-" + (k or "all") + "-" + h, rows())

    @web.get("/export/errors")
    def errors():
        k = request.args.get("sku")
        phase = request.args.get("phase", "test")
        h = request.args.get("weeks", "1")
        if not h.isdigit() or len(h) > 2:
            abort(400)
        h = int(h)
        if (phase, h) not in f.summary:
            abort(400)
        t, ids, y, models = f.sample(phase, h, sku_id(k) if k else None)

        def rows():
            yield [
                "sku",
                "phase",
                "origin_week",
                "target_week",
                "horizon",
                "model",
                "selected_model",
                "actual_sum",
                "forecast_sum",
                "error_sum",
                "absolute_error_sum",
                "actual_last",
                "forecast_last",
                "error_last",
                "issue_time_status",
                "version",
            ]
            totals = y.sum(axis=1)
            for name, v in models.items():
                for j, total in enumerate(v.sum(axis=1)):
                    e = total - totals[j]
                    yield [
                        f.ids[ids[j]],
                        phase,
                        t[j] if name != "company" else None,
                        t[j] + h,
                        h,
                        name,
                        NAMES[f.choice[ids[j]]] if name == "Selected" else "",
                        totals[j],
                        total,
                        e,
                        abs(e),
                        y[j, -1],
                        v[j, -1],
                        v[j, -1] - y[j, -1],
                        "UNVERIFIED" if name == "company" else "ROLLING_ORIGIN",
                        VERSION,
                    ]

        return csvfile(f'errors-{k or "all"}-{phase}-{h}', rows())

    return web


if __name__ == "__main__":
    f = Forecasts()
    print("Baseline", f.base, flush=True)
    for key, v in f.summary.items():
        print(
            key,
            v["n"],
            [(m["model"], round(m["wape"], 4)) for m in v["scores"]],
            flush=True,
        )
    create_app(f).run(host="127.0.0.1", port=8541, debug=False, use_reloader=False)
