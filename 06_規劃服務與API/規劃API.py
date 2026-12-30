"""Flask API for the planning workbench (localhost only)."""

from __future__ import annotations

import os

from flask import Flask, jsonify, request, send_file

from 本地CSV儲存庫 import StoreError
from 規劃資料契約 import ContractError
from 規劃應用服務 import PlanningService

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI_PATH = os.path.join(ROOT, "07_互動決策工作台", "規劃工作台.html")

ERROR_STATUS = {
    "FILE_NOT_FOUND": 404,
    "SKU_NOT_FOUND": 404,
    "RUN_NOT_FOUND": 404,
    "POLICY_NOT_FOUND": 404,
    "BACKUP_NOT_FOUND": 404,
    "NO_DATA": 409,
    "NO_SOURCE": 409,
    "EVAL_DATASET_EMPTY": 422,
    "ALERT_BLOCKING": 409,
    "BACKUP_EXISTS": 409,
    "BACKUP_CORRUPT": 409,
    "SOURCE_NOT_ALLOWED": 403,
    "SOURCE_DIR_INVALID": 400,
    "PATH_OUT_OF_BOUNDS": 403,
    "UNSUPPORTED_FILE": 400,
    "PATH_REQUIRED": 400,
    "REASON_REQUIRED": 422,
    "CONFIRM_REQUIRED": 422,
    "SETTINGS_INVALID": 422,
    "POLICY_INVALID": 422,
    "APPROVAL_INVALID": 422,
    "EVENT_INVALID": 422,
    "EVENT_DUPLICATE": 409,
    "OVERRIDE_INVALID": 422,
    "EXPORT_KIND_INVALID": 400,
}


def create_app(data_dir: str, source_dirs: list[str] | None = None) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024
    app.config["JSON_AS_ASCII"] = False
    svc = PlanningService(data_dir, source_dirs)
    app.config["SERVICE"] = svc

    def error(code: str, message: str, status: int, field: str = "", details=None):
        return jsonify({"error": {"code": code, "message": message, "field": field,
                                  "details": details or {}}}), status

    @app.errorhandler(ContractError)
    def _contract(exc: ContractError):
        return error(exc.code, exc.message, ERROR_STATUS.get(exc.code, 400), exc.field, exc.details)

    @app.errorhandler(StoreError)
    def _store(exc: StoreError):
        return error(exc.code, exc.message, ERROR_STATUS.get(exc.code, 500))

    @app.errorhandler(404)
    def _404(_exc):
        return error("NOT_FOUND", "endpoint not found", 404)

    @app.errorhandler(405)
    def _405(_exc):
        return error("METHOD_NOT_ALLOWED", "method not allowed", 405)

    @app.errorhandler(Exception)
    def _unexpected(exc: Exception):
        # never leak stack traces, secrets or arbitrary server paths
        app.logger.exception("unexpected error")
        return error("INTERNAL_ERROR", f"unexpected server error ({type(exc).__name__})", 500)

    # ------------------------------------------------------------ UI
    @app.get("/")
    def home():
        if os.path.exists(UI_PATH):
            return send_file(UI_PATH, max_age=0)
        return jsonify({"name": "Command+V planning API", "ui": False})

    # ------------------------------------------------------------ status / skus
    @app.get("/api/status")
    def api_status():
        return jsonify(svc.status())

    @app.get("/api/skus")
    def api_skus():
        return jsonify(svc.list_skus(request.args.get("q", ""), request.args.get("status", "")))

    @app.get("/api/skus/<sku>")
    def api_sku(sku):
        return jsonify(svc.sku_detail(sku, request.args.get("run_id") or None))

    @app.put("/api/skus/<sku>/settings")
    def api_settings(sku):
        body = request.get_json(silent=True) or {}
        result = svc.update_settings(sku, body.get("settings", body), body.get("actor", ""), body.get("reason", ""))
        return jsonify({"settings": result})

    @app.post("/api/events")
    def api_event():
        return jsonify({"event": svc.add_event(request.get_json(silent=True) or {})})

    @app.post("/api/overrides")
    def api_override():
        return jsonify({"override": svc.save_override(request.get_json(silent=True) or {})})

    # ------------------------------------------------------------ sources
    @app.get("/api/settings/sources")
    def api_sources_get():
        return jsonify({"source_dirs": svc.source_dirs})

    @app.post("/api/settings/sources")
    def api_sources_add():
        body = request.get_json(silent=True) or {}
        if isinstance(body.get("source_dirs"), list):
            return jsonify({"source_dirs": svc.set_source_dirs(body["source_dirs"])})
        return jsonify({"source_dirs": svc.add_source_dir(body.get("path", ""))})

    @app.delete("/api/settings/sources")
    def api_sources_remove():
        body = request.get_json(silent=True) or {}
        return jsonify({"source_dirs": svc.remove_source_dir(body.get("path", ""))})

    @app.post("/api/sources/preview")
    def api_preview():
        body = request.get_json(silent=True) or {}
        return jsonify(svc.preview_source(body.get("path", "")))

    @app.post("/api/sources/commit")
    def api_commit():
        body = request.get_json(silent=True) or {}
        return jsonify(svc.commit_source(body.get("path", ""), body.get("assignments") or {},
                                         body.get("actor", "")))

    # ------------------------------------------------------------ plans
    @app.post("/api/plans")
    def api_plan():
        return jsonify(svc.create_plan())

    @app.post("/api/plans/<run_id>/what-if")
    def api_what_if(run_id):
        body = request.get_json(silent=True) or {}
        return jsonify(svc.what_if(run_id, body.get("sku", ""), body.get("changes") or {}))

    @app.post("/api/plans/<run_id>/skus/<sku>/approval")
    def api_approval(run_id, sku):
        body = request.get_json(silent=True) or {}
        return jsonify(svc.approve(run_id, sku, body))

    @app.get("/api/plans/<run_id>/export")
    def api_export(run_id):
        kind = request.args.get("kind", "final")
        text = svc.export_csv(run_id, kind)
        resp = app.response_class(text, mimetype="text/csv; charset=utf-8")
        resp.headers["Content-Disposition"] = f"attachment; filename=plan_{run_id}_{kind}.csv"
        return resp

    # ------------------------------------------------------------ evaluation / policy
    @app.get("/api/evaluations/datasets")
    def api_eval_datasets():
        return jsonify({"datasets": svc.list_datasets()})

    @app.post("/api/evaluations/dataset-preview")
    def api_eval_dataset_preview():
        body = request.get_json(silent=True) or {}
        return jsonify(svc.preview_dataset(body.get("dataset", "all"), body.get("sku", "")))

    @app.get("/api/evaluations/forecast")
    def api_eval_forecast():
        return jsonify(svc.evaluate_forecast(request.args.get("dataset", "all"), request.args.get("sku", "")))

    @app.get("/api/evaluations/policies")
    def api_policies():
        return jsonify({"policies": svc.list_policies(), "active": svc.active_policy()["version"]})

    @app.post("/api/evaluations/policies")
    def api_policy_create():
        body = request.get_json(silent=True) or {}
        return jsonify(svc.create_policy(body.get("params") or {}, body.get("actor", ""), body.get("note", "")))

    @app.post("/api/evaluations/policies/<version>/publish")
    def api_policy_publish(version):
        body = request.get_json(silent=True) or {}
        return jsonify(svc.publish_policy(version, body.get("actor", "")))

    @app.post("/api/evaluations/policies/<version>/rollback")
    def api_policy_rollback(version):
        body = request.get_json(silent=True) or {}
        return jsonify(svc.rollback_policy(version, body.get("actor", "")))

    @app.get("/api/models")
    def api_models():
        return jsonify({"models": svc.list_models(), "active": svc.active_model()["version"]})

    # ------------------------------------------------------------ backups
    @app.get("/api/backups")
    def api_backups():
        return jsonify({"backups": svc.list_backups()})

    @app.post("/api/backups")
    def api_backup_create():
        body = request.get_json(silent=True) or {}
        return jsonify(svc.create_backup(body.get("note", "")))

    @app.post("/api/backups/<backup_id>/verify")
    def api_backup_verify(backup_id):
        return jsonify(svc.verify_backup(backup_id))

    @app.post("/api/backups/<backup_id>/restore")
    def api_backup_restore(backup_id):
        body = request.get_json(silent=True) or {}
        if not body.get("confirm"):
            raise ContractError("CONFIRM_REQUIRED", "restore requires explicit confirmation", "confirm")
        return jsonify(svc.restore_backup(backup_id))

    return app
