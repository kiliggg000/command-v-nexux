import 整合
from 工作 import *
from flask import request, jsonify, send_file, abort, Response
import shutil, zipfile, tempfile
from functools import wraps

NODE = shutil.which("node")
def application(f, root=HERE / "快取"):
    jobs = Jobs(f, root)
    db = root / "整合情境.sqlite"
    origin = HERE.parent / "16_成本與績效/績效情境.sqlite"
    if not db.exists() and origin.exists():
        with sqlite3.connect(
            origin.as_uri() + "?mode=ro", uri=True
        ) as src, sqlite3.connect(db) as dst:
            src.backup(dst)
    app = server(f, db)
    整合.attach(app, db)
    import 規則整合

    規則整合.attach(app, db, f)
    prior = app.view_functions["ui"]

    def ui():
        result = prior()
        result.set_data(
            整合.page(
                result.get_data(as_text=True).replace(
                    "</head>",
                    '<script defer src="/study.js"></script><link rel="stylesheet" href="/study.css"></head>',
                )
            )
        )
        return result

    app.view_functions["ui"] = ui

    @app.get("/study.js")
    def study_js():
        return send_file(HERE / "歷史.js")

    @app.get("/study.css")
    def study_css():
        return send_file(HERE / "歷史.css")

    @app.post("/study")
    def study():
        if request.headers.get(
            "Origin", request.host_url.rstrip("/")
        ) != request.host_url.rstrip("/"):
            abort(403)
        body = request.get_json()
        try:
            action = body["op"]
            if action == "init":
                return jsonify(
                    spec=SPEC,
                    defaults=profile({}),
                    options=OPTIONS,
                    suppliers=sorted({r["supplier"] for r in f.rows}),
                    coos=sorted({r["coo"] for r in f.rows}),
                    templates=整合.TEMPLATES,
                    **整合.inventory(jobs, db),
                )
            if action == "saveProfile":
                return jsonify(整合.save(db, jobs, body))
            if action == "preview":
                return jsonify(整合.preview(f, body))
            if action == "run":
                return jsonify(jobs.submit(body["profile"]))
            if action == "risk":
                return jsonify(risk(body["profile"]))
            k = body["id"]
            d = jobs.folder(k)
            if action == "cancel":
                if k in jobs.jobs:
                    jobs.jobs[k]["event"].set()
                return jsonify(jobs.status(k))
            if action == "status":
                return jsonify(jobs.status(k))
            if not (d / "result.json").exists():
                raise ValueError("interrupted")
            if action == "review":
                return jsonify(jobs.review(k, body.get("entry")))
            if action == "result":
                return send_file(d / "result.json", max_age=0)
            if action == "week":
                return jsonify(detail(d, body["arm"], body["week"]))
            raise ValueError("action")
        except (
            ValueError,
            TypeError,
            KeyError,
            FileNotFoundError,
            OverflowError,
        ) as ex:
            return jsonify(error=str(ex)), 400

    export_lock = Lock()

    @app.get("/report/<k>/<kind>")
    def study_report(k, kind):
        if not re.fullmatch("[0-9a-f]{20}", k) or kind not in ["zip", "xlsx"]:
            abort(404)
        d = jobs.folder(k)
        if not (d / "result.json").is_file():
            abort(404)
        folder = root / "outputs" / k
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / ("歷史採購績效." + kind)
        with export_lock:
            if kind == "xlsx":
                if (
                    not path.exists()
                    or path.stat().st_mtime < (HERE / "績效匯出.mjs").stat().st_mtime
                ):
                    subprocess.run(
                        [NODE, HERE / "績效匯出.mjs", d, folder],
                        check=True,
                        timeout=150,
                    )
            else:
                with zipfile.ZipFile(
                    path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=2
                ) as out:
                    out.write(d / "result.json", "result.json")
                    out.writestr(
                        "reviews.json", json.dumps(jobs.review(k), ensure_ascii=False)
                    )
                    for file in d.glob("*.gz"):
                        with gzip.open(file, "rb") as content:
                            out.writestr("weeks/" + file.stem + ".json", content.read())
            return send_file(
                path,
                as_attachment=True,
                download_name="Hybrid-" + k + "." + kind,
                max_age=0,
            )

    return app


if __name__ == "__main__":
    application(Forecasts()).run("127.0.0.1", 8549)
