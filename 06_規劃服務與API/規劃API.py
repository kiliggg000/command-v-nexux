"""Flask API for the planning workbench (localhost only)."""

from __future__ import annotations

import os

from flask import Flask, jsonify, request, send_file
from werkzeug.exceptions import HTTPException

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
    "RULE_NOT_FOUND": 404,
    "OVERRIDE_NOT_FOUND": 404,
    "MODEL_NOT_FOUND": 404,
    "EVALUATION_NOT_FOUND": 404,
    "SCENARIO_NOT_FOUND": 404,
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
    "RULE_INVALID": 422,
    "MASTER_OVERRIDE_INVALID": 422,
    "SPECS_INVALID": 422,
    "PUBLISH_BLOCKED": 409,
    "EVALUATION_INVALID": 422,
    "SCENARIO_INVALID": 422,
    "ORDERS_EMPTY": 422,
    "MODEL_UNAVAILABLE": 422,
    "STOCK_INVALID": 422,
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

    @app.errorhandler(413)
    def _413(_exc):
        return error("PAYLOAD_TOO_LARGE", "request body is too large", 413)

    @app.errorhandler(Exception)
    def _unexpected(exc: Exception):
        # Werkzeug HTTP errors (413, 400, 415, ...) are client errors: keep their status, never 500
        if isinstance(exc, HTTPException):
            code = (exc.name or "HTTP_ERROR").upper().replace(" ", "_")
            return error(code, exc.description or exc.name or "request error", exc.code or 400)
        # never leak stack traces, secrets or arbitrary server paths
        app.logger.exception("unexpected error")
        return error("INTERNAL_ERROR", f"unexpected server error ({type(exc).__name__})", 500)

    # ------------------------------------------------------------ UI
    @app.get("/")
    def home():
        if os.path.exists(UI_PATH):
            return send_file(UI_PATH, max_age=0)
        return jsonify({"name": "Command+V planning API", "ui": False})

    # ------------------------------------------------------------ status / params / skus
    @app.get("/api/status")
    def api_status():
        return jsonify(svc.status())

    @app.get("/api/params")
    def api_params():
        return jsonify(svc.params_payload())

    @app.get("/api/params/export")
    def api_params_export():
        text = svc.params_export_csv()
        resp = app.response_class(text, mimetype="text/csv; charset=utf-8")
        resp.headers["Content-Disposition"] = "attachment; filename=planning_params.csv"
        return resp

    @app.get("/api/skus")
    def api_skus():
        return jsonify(svc.list_skus(request.args.get("q", ""), request.args.get("status", ""),
                                     request.args.get("run_id") or None))

    @app.get("/api/review-cycles")
    def api_review_cycles():
        return jsonify(svc.review_cycles())

    @app.get("/api/skus/<sku>")
    def api_sku(sku):
        return jsonify(svc.sku_detail(sku, request.args.get("run_id") or None))

    @app.post("/api/skus/stock/bulk")
    def api_bulk_stock():
        body = request.get_json(silent=True) or {}
        return jsonify(svc.bulk_stock(body.get("rows"), body.get("actor", ""), body.get("reason", "")))

    @app.put("/api/skus/<sku>/settings")
    def api_settings(sku):
        body = request.get_json(silent=True) or {}
        result = svc.update_settings(sku, body.get("settings", body), body.get("actor", ""), body.get("reason", ""))
        return jsonify({"settings": result})

    @app.post("/api/skus/<sku>/master-override")
    def api_master_override(sku):
        body = request.get_json(silent=True) or {}
        return jsonify({"override": svc.save_master_override(sku, body, body.get("actor", ""), body.get("reason", ""))})

    @app.delete("/api/skus/<sku>/master-override")
    def api_master_override_remove(sku):
        body = request.get_json(silent=True) or {}
        return jsonify(svc.remove_master_override(sku, body.get("actor", ""), body.get("reason", "")))

    @app.post("/api/events")
    def api_event():
        return jsonify({"event": svc.add_event(request.get_json(silent=True) or {})})

    @app.post("/api/overrides")
    def api_override():
        return jsonify({"override": svc.save_override(request.get_json(silent=True) or {})})

    @app.delete("/api/overrides/<override_id>")
    def api_override_clear(override_id):
        body = request.get_json(silent=True) or {}
        return jsonify({"override": svc.clear_override(override_id, body.get("actor", ""), body.get("reason", ""))})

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

    @app.get("/api/sources/browse")
    def api_sources_browse():
        return jsonify(svc.browse_sources(request.args.get("path", "")))

    @app.get("/api/sources/check")
    def api_sources_check():
        return jsonify({"sources": svc.check_sources()})

    @app.post("/api/sources/preview")
    def api_preview():
        body = request.get_json(silent=True) or {}
        return jsonify(svc.preview_source(body.get("path", "")))

    @app.post("/api/sources/commit")
    def api_commit():
        body = request.get_json(silent=True) or {}
        return jsonify(svc.commit_source(body.get("path", ""), body.get("assignments") or {},
                                         body.get("actor", ""), body.get("sheets") or None))

    @app.get("/api/issues")
    def api_issues():
        blocking = str(request.args.get("blocking", "")).lower() in ("1", "true", "yes")
        return jsonify(svc.list_issues(request.args.get("code", ""), blocking))

    # ------------------------------------------------------------ rules
    @app.get("/api/rules")
    def api_rules():
        return jsonify(svc.list_rules(request.args.get("type", ""), request.args.get("scope", ""),
                                      request.args.get("status", "")))

    @app.get("/api/master-overrides")
    def api_master_overrides():
        return jsonify({"overrides": svc.list_master_overrides()})

    @app.post("/api/rules/<rule_id>/confirm")
    def api_rule_confirm(rule_id):
        body = request.get_json(silent=True) or {}
        return jsonify({"rule": svc.confirm_rule(rule_id, body.get("actor", ""))})

    @app.post("/api/rules/<rule_id>/disable")
    def api_rule_disable(rule_id):
        body = request.get_json(silent=True) or {}
        return jsonify({"rule": svc.disable_rule(rule_id, body.get("actor", ""))})

    @app.post("/api/rules/<rule_id>/edit")
    def api_rule_edit(rule_id):
        body = request.get_json(silent=True) or {}
        return jsonify({"rule": svc.edit_rule(rule_id, body.get("changes") or {}, body.get("actor", ""),
                                              body.get("reason", ""))})

    # ------------------------------------------------------------ container specs
    @app.get("/api/settings/container-specs")
    def api_specs_get():
        return jsonify({"specs": svc.container_specs()})

    @app.put("/api/settings/container-specs")
    def api_specs_put():
        body = request.get_json(silent=True) or {}
        return jsonify({"specs": svc.set_container_specs(body.get("specs", body))})

    @app.post("/api/settings/container-specs/import")
    def api_specs_import():
        body = request.get_json(silent=True) or {}
        return jsonify({"specs": svc.import_container_specs(body.get("path", ""))})

    # ------------------------------------------------------------ plans
    @app.get("/api/plans")
    def api_runs():
        return jsonify({"runs": svc.list_runs(), "latest": svc.latest_run()})

    @app.post("/api/plans")
    def api_plan():
        body = request.get_json(silent=True) or {}
        return jsonify(svc.create_plan(body.get("actor", "")))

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
        split = {}
        for key in ("first_decision_week", "step", "validation_weeks"):
            val = request.args.get(key, "").strip()
            if val:
                try:
                    split[key] = int(val)
                except ValueError:
                    raise ContractError("EVALUATION_INVALID", f"{key} must be an integer", key)
        tail = request.args.get("tail_holdout", "").strip().lower()
        if tail:
            split["tail_holdout"] = tail in ("1", "true", "yes", "on")
        return jsonify(svc.evaluate_forecast(request.args.get("dataset", "all"), request.args.get("sku", ""),
                                             split or None, request.args.get("actor", "")))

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

    @app.get("/api/evaluations/policies/<version>/gates")
    def api_policy_gates(version):
        return jsonify(svc.policy_gates(version))

    @app.post("/api/evaluations/policies/<version>/compare")
    def api_policy_compare(version):
        body = request.get_json(silent=True) or {}
        return jsonify(svc.compare_policy(version, body.get("dataset", "all"), body.get("actor", ""),
                                          body.get("folds"), body.get("h_eval")))

    @app.get("/api/models")
    def api_models():
        return jsonify({"models": svc.list_models(), "active": svc.active_model()["version"]})

    @app.post("/api/models")
    def api_model_register():
        body = request.get_json(silent=True) or {}
        return jsonify(svc.register_model(body))

    @app.post("/api/models/<version>/evaluate")
    def api_model_evaluate(version):
        body = request.get_json(silent=True) or {}
        return jsonify(svc.evaluate_model(version, body.get("dataset", "all"), body.get("actor", ""),
                                          body.get("folds"), body.get("h_eval")))

    @app.post("/api/models/<version>/publish")
    def api_model_publish(version):
        body = request.get_json(silent=True) or {}
        return jsonify(svc.publish_model(version, body.get("actor", "")))

    @app.post("/api/models/<version>/rollback")
    def api_model_rollback(version):
        body = request.get_json(silent=True) or {}
        return jsonify(svc.rollback_model(version, body.get("actor", "")))

    @app.get("/api/models/<version>/gates")
    def api_model_gates(version):
        return jsonify(svc.model_gates(version))

    # ------------------------------------------------------------ decision backtest / orders / scenarios
    @app.get("/api/evaluations/decision")
    def api_decision_list():
        return jsonify({"evaluations": svc.list_evaluations("decision_backtest")})

    @app.post("/api/evaluations/decision")
    def api_decision_run():
        body = request.get_json(silent=True) or {}
        return jsonify(svc.run_decision_backtest(body))

    @app.get("/api/evaluations/decision/<eval_id>")
    def api_decision_get(eval_id):
        return jsonify(svc.get_evaluation(eval_id))

    @app.get("/api/evaluations/decision/<eval_id>/ledger")
    def api_decision_ledger(eval_id):
        return jsonify(svc.backtest_ledger(eval_id, request.args.get("fold", ""), request.args.get("sku", "")))

    @app.post("/api/evaluations/orders")
    def api_orders_import():
        body = request.get_json(silent=True) or {}
        return jsonify(svc.import_real_orders(body.get("path", ""), body.get("actor", "")))

    @app.get("/api/evaluations/orders")
    def api_orders_list():
        return jsonify({"orders": svc.list_real_orders()})

    @app.get("/api/evaluations/records")
    def api_eval_records():
        return jsonify({"evaluations": svc.list_evaluations(request.args.get("kind", ""))})

    @app.get("/api/scenarios")
    def api_scenarios():
        return jsonify({"scenarios": svc.list_scenarios()})

    @app.post("/api/scenarios")
    def api_scenario_save():
        body = request.get_json(silent=True) or {}
        return jsonify({"scenario": svc.save_scenario(body)})

    @app.delete("/api/scenarios/<scenario_id>")
    def api_scenario_delete(scenario_id):
        return jsonify(svc.delete_scenario(scenario_id))

    @app.post("/api/scenarios/<scenario_id>/run")
    def api_scenario_run(scenario_id):
        body = request.get_json(silent=True) or {}
        return jsonify(svc.run_scenario(scenario_id, body.get("actor", "")))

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

    @app.get("/api/backups/<backup_id>/preview")
    def api_backup_preview(backup_id):
        return jsonify(svc.preview_restore(backup_id))

    @app.post("/api/backups/<backup_id>/restore")
    def api_backup_restore(backup_id):
        body = request.get_json(silent=True) or {}
        if not body.get("confirm"):
            raise ContractError("CONFIRM_REQUIRED", "restore requires explicit confirmation", "confirm")
        return jsonify(svc.restore_backup(backup_id))

    return app
