"""Application service: import, plan runs, what-if, approvals, exports, evaluation, backups."""

from __future__ import annotations

import ast
import csv
import io
import json
import os
from datetime import datetime, timezone

import 補貨決策服務 as replenish
import 決策政策與評估服務 as policy_mod
import MOQ規則導入服務 as ingest
import 需求預測服務 as forecast_mod
from SKU狀態服務 import SkuStateService
from 本地CSV儲存庫 import CsvStore, StoreError
from 規劃共用工具 import clean_path_text, now_iso, read_json, to_float, write_json
from 規劃資料契約 import (APPROVAL_STATUSES, ContractError, DEFAULT_POLICY_PARAMS, HARD_BLOCK_ALERTS,
                     ModelVersion, PolicyVersion, validate_policy_params)
from 補貨決策服務 import RuleBook

ALLOWED_SUFFIXES = (".csv", ".xlsx", ".xlsm")


def _parse_json(text, default):
    """Parse a JSON cell; tolerate legacy Python-repr cells (single quotes) from older files."""
    if text in ("", None):
        return default
    if isinstance(text, (dict, list)):
        return text
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        pass
    try:
        value = ast.literal_eval(str(text))
    except (ValueError, SyntaxError, TypeError):
        return default
    if isinstance(default, dict):
        return value if isinstance(value, dict) else default
    if isinstance(default, list):
        return value if isinstance(value, list) else default
    return value


class PlanningService:
    def __init__(self, data_dir: str, source_dirs: list[str] | None = None):
        self.data_dir = os.path.abspath(data_dir)
        self.store = CsvStore(self.data_dir)
        self.sku_state = SkuStateService(self.store)
        self.source_dirs = [os.path.abspath(d) for d in (source_dirs or self._configured_source_dirs())]
        self._eval_cache = {}
        self._panel_cache = {}
        self._discover_cache = {}
        self._ensure_defaults()

    # ------------------------------------------------------------ configuration
    def _configured_source_dirs(self) -> list[str]:
        env = os.environ.get("NEXUX_SOURCE_DIRS", "")
        dirs = [d for d in env.split(os.pathsep) if d.strip()]
        cfg = read_json(os.path.join(self.data_dir, "sources.json"), {}) or {}
        dirs += [d for d in cfg.get("source_dirs", []) if d]
        if not dirs:
            dirs = [self.data_dir, os.path.dirname(self.data_dir), os.getcwd()]
        return dirs

    def set_source_dirs(self, dirs: list[str]) -> list[str]:
        cleaned = []
        for d in dirs or []:
            raw = clean_path_text(d)
            if not raw:
                continue
            p = os.path.abspath(raw)
            if not os.path.isdir(p):
                raise ContractError("SOURCE_DIR_INVALID", f"folder not found: {p}", "path")
            cleaned.append(p)
        self.source_dirs = cleaned
        write_json(os.path.join(self.data_dir, "sources.json"), {"source_dirs": self.source_dirs})
        return self.source_dirs

    def add_source_dir(self, path: str) -> list[str]:
        """Allow one more folder (or the folder containing a file) as a data source."""
        raw = clean_path_text(path)
        if not raw:
            raise ContractError("PATH_REQUIRED", "a folder path is required", "path")
        p = os.path.abspath(raw)
        if os.path.isfile(p):
            p = os.path.dirname(p)
        if not os.path.isdir(p):
            raise ContractError("SOURCE_DIR_INVALID", f"folder not found: {p}", "path")
        real = os.path.realpath(p)
        if real not in {os.path.realpath(d) for d in self.source_dirs}:
            self.set_source_dirs(self.source_dirs + [p])
        return self.source_dirs

    def remove_source_dir(self, path: str) -> list[str]:
        real = os.path.realpath(os.path.abspath(clean_path_text(path)))
        return self.set_source_dirs([d for d in self.source_dirs if os.path.realpath(d) != real])

    def _check_source_path(self, path: str) -> str:
        path = clean_path_text(path)
        if not path:
            raise ContractError("PATH_REQUIRED", "a source path is required", "path")
        path = os.path.abspath(path)
        if not path.lower().endswith(ALLOWED_SUFFIXES):
            raise ContractError("UNSUPPORTED_FILE", "only .csv and .xlsx sources are supported", "path")
        if not os.path.exists(path):
            raise ContractError("FILE_NOT_FOUND", f"source not found: {path}", "path")
        real = os.path.realpath(path)
        allowed = [os.path.realpath(d) for d in self.source_dirs]
        ok = False
        for d in allowed:
            try:
                if os.path.commonpath([d, real]) == d:
                    ok = True
                    break
            except ValueError:
                continue
        if not ok:
            raise ContractError("SOURCE_NOT_ALLOWED",
                                "path is outside the allowed source folders. Add its folder under "
                                "Data & Settings -> Allowed source folders.", "path",
                                {"source_dirs": self.source_dirs, "suggested_dir": os.path.dirname(path)})
        return path

    # ------------------------------------------------------------ defaults
    def _ensure_defaults(self):
        if not self.store.read("model_versions"):
            self.store.write("model_versions", [
                ModelVersion(version="M1", name="MA4 (4-week trailing mean)", kind="ma4", status="active",
                             params={"window": 4}, note="baseline champion").to_dict(),
                ModelVersion(version="M2", name="LightGBM (pooled, candidate)", kind="lightgbm",
                             status="candidate",
                             params={"n_estimators": 120, "learning_rate": 0.08},
                             note="available" if forecast_mod._candidate_available()
                             else "dependency lightgbm not installed: candidate unavailable").to_dict(),
            ])
        if not self.store.read("policy_versions"):
            self.store.write("policy_versions", [
                PolicyVersion(version="P1", name="Default provisional policy", status="active",
                              params=dict(DEFAULT_POLICY_PARAMS), created_by="system",
                              note="provisional defaults; confirm with business owner").to_dict()])

    def active_model(self) -> dict:
        rows = self.store.read("model_versions")
        for r in rows:
            if r.get("status") == "active":
                return {"version": r["version"], "name": r["name"], "kind": r["kind"],
                        "params": _parse_json(r.get("params"), {}), "metrics": _parse_json(r.get("metrics"), {})}
        return {"version": "M1", "name": "MA4", "kind": "ma4", "params": {}, "metrics": {}}

    def list_models(self) -> list[dict]:
        return [dict(r, params=_parse_json(r.get("params"), {}), metrics=_parse_json(r.get("metrics"), {}))
                for r in self.store.read("model_versions")]

    def active_policy(self) -> dict:
        rows = self.store.read("policy_versions")
        for r in rows:
            if r.get("status") == "active":
                params = validate_policy_params(_parse_json(r.get("params"), {}))
                return {"version": r["version"], "name": r["name"], "params": params}
        return {"version": "P1", "name": "Default", "params": validate_policy_params(dict(DEFAULT_POLICY_PARAMS))}

    def list_policies(self) -> list[dict]:
        return [dict(r, params=_parse_json(r.get("params"), {})) for r in self.store.read("policy_versions")]

    # ------------------------------------------------------------ status
    def status(self) -> dict:
        model = self.active_model()
        pol = self.active_policy()
        sources = self.store.read("sources")
        runs = self.store.read("runs")
        blocks = self.store.read("moq_blocks")
        last_run = runs[-1] if runs else None
        counts = {"skus": len(self.store.read("sku_master")), "sales_rows": len(self.store.read("sales")),
                  "rules": len(self.store.read("rules")), "blocks": len(blocks),
                  "unclassified_blocks": sum(1 for b in blocks if b.get("status") == "unclassified")}
        return {
            "watermark": self.store.watermark(),
            "data_source": sources[-1] if sources else None,
            "sources": sources,
            "model": model, "policy": pol, "counts": counts,
            "last_run": last_run, "source_dirs": self.source_dirs,
        }

    # ------------------------------------------------------------ sources
    def _discover(self, path: str) -> dict:
        key = (path, os.path.getmtime(path), os.path.getsize(path))
        if key not in self._discover_cache:
            self._discover_cache.clear()
            self._discover_cache[key] = ingest.discover(path)
        return self._discover_cache[key]

    def preview_source(self, path: str) -> dict:
        path = self._check_source_path(path)
        pv = ingest.summarise(self._discover(path))
        pv["allowed"] = True
        return pv

    def commit_source(self, path: str, assignments: dict | None = None, actor: str = "") -> dict:
        path = self._check_source_path(path)
        d = self._discover(path)
        assignments = assignments or {}
        sha = d["sha256"]
        batch_id = f"B-{sha[:10]}"
        existing_sources = {r["batch_id"]: r for r in self.store.read("sources")}
        is_repeat = batch_id in existing_sources

        # master
        master_rows = [dict(r, batch_id=batch_id) for r in d["master"]]
        existing_skus = {r["sku"] for r in self.store.read("sku_master")}
        new_master = [r for r in master_rows if r["sku"] not in existing_skus]
        master_added = self.store.append("sku_master", new_master, key="sku") if new_master else 0

        # sales
        sales_rows = [dict(r, batch_id=batch_id) for r in d["sales"]]
        existing_sales = self.store.read("sales")
        if not existing_sales:
            self.store.write("sales", sales_rows)
            sales_added = len(sales_rows)
        else:
            seen = {(r["sku"], str(r["week"])) for r in existing_sales}
            fresh = []
            for r in sales_rows:
                key = (r["sku"], str(r["week"]))
                if key not in seen:
                    seen.add(key)
                    fresh.append(r)
            if fresh:
                self.store.write("sales", existing_sales + fresh)
            sales_added = len(fresh)

        # MOQ blocks and rules
        master_map = {r["sku"]: r for r in self.store.read("sku_master")}
        block_rows, new_rules, rule_issues = [], [], []
        for b in d["blocks"]:
            assign = assignments.get(b["block_id"]) or {}
            kind = assign.get("kind") or b.get("assigned_kind") or ""
            scope = assign.get("scope_type") or b.get("scope_type") or "supplier"
            status = "classified" if kind and kind != "unclassified" else "unclassified"
            block_rows.append({
                "block_id": f"{batch_id}-{b['block_id']}", "batch_id": batch_id, "sheet": b["sheet"],
                "section": b["section"], "header_row": b["header_row"], "start_row": b["start_row"],
                "end_row": b["end_row"], "rows": b["rows"], "supplier": b["supplier"],
                "headers": json.dumps(b["headers"], ensure_ascii=False),
                "suggested_kind": b["suggested_kind"], "assigned_kind": kind, "scope_type": scope,
                "status": status, "confirmed_by": actor if status == "classified" else "",
                "note": " | ".join(n["text"] for n in b.get("notes", []))[:500],
            })
            if status == "classified":
                rules, issues = ingest.extract_rules(b, kind, scope, master_map, batch_id, actor,
                                                     os.path.basename(path))
                new_rules.extend(rules)
                rule_issues.extend(issues)
            else:
                rule_issues.append({"sheet": b["sheet"], "row": b["header_row"], "code": "BLOCK_UNCLASSIFIED",
                                    "message": f"MOQ block {b['block_id']} ({b['supplier']}) is not classified; "
                                               f"its rules are not applied", "value": b["supplier"]})
        # replace blocks and rules for this batch (re-classification is idempotent)
        existing_blocks = [r for r in self.store.read("moq_blocks") if r.get("batch_id") != batch_id]
        self.store.write("moq_blocks", existing_blocks + block_rows)
        existing_rules = [r for r in self.store.read("rules") if r.get("batch_id") != batch_id]
        prior_ids = {r["rule_id"] for r in self.store.read("rules") if r.get("batch_id") != batch_id}
        rule_dicts = [r.to_dict() for r in new_rules if r.rule_id not in prior_ids]
        # de-duplicate within the batch by rule_id
        dedup = {}
        for r in rule_dicts:
            dedup[r["rule_id"]] = r
        rule_dicts = list(dedup.values())
        self.store.write("rules", existing_rules + rule_dicts)
        rules_added = 0 if is_repeat else len(rule_dicts)
        if is_repeat:
            # on re-classification count only rules that were not already there before this call
            before_ids = {r["rule_id"] for r in self.store.read("rules")
                          if r.get("batch_id") != batch_id}
            rules_added = len([r for r in rule_dicts if r["rule_id"] not in before_ids]) if assignments else 0

        # issues
        issues = d["issues"] + rule_issues
        issue_rows = [{"batch_id": batch_id, "sheet": i.get("sheet", ""), "row": i.get("row", 0),
                       "code": i.get("code", ""), "message": i.get("message", ""), "value": i.get("value", "")}
                      for i in issues]
        self.store.replace_where("issues", lambda r: r.get("batch_id") == batch_id, issue_rows)

        # settings for new SKUs
        self.sku_state.ensure_for_master(self.store.read("sku_master"))

        if not is_repeat:
            self.store.append("sources", [{
                "batch_id": batch_id, "kind": os.path.splitext(path)[1].lstrip(".").lower(),
                "path": os.path.basename(path), "sha256": sha, "imported_at": now_iso(),
                "status": "committed", "note": f"actor={actor or 'unknown'}",
                "rows": len(sales_rows) + len(master_rows)}], key="batch_id")
        return {"batch_id": batch_id, "sha256": sha, "sales_added": sales_added, "master_added": master_added,
                "rules_added": rules_added, "rules_total": len(self.store.read("rules")),
                "blocks": [{"block_id": r["block_id"], "status": r["status"], "assigned_kind": r["assigned_kind"],
                            "rows": r["rows"]} for r in block_rows],
                "issues": issues[:200], "issue_count": len(issues), "idempotent_repeat": is_repeat}

    # ------------------------------------------------------------ planning
    def _require_data(self):
        if self.store.row_count("sku_master") <= 0 or self.store.row_count("sales") <= 0:
            raise ContractError("NO_DATA", "no master/sales data imported yet; import a source first", "data")

    def _panel(self):
        digest = self.store.table_hashes().get("sales", "")
        if self._panel_cache.get("hash") != digest:
            self._panel_cache = {"hash": digest, "panel": forecast_mod.build_panel(self.store.read("sales"))}
        return self._panel_cache["panel"]

    def _rules(self) -> RuleBook:
        return RuleBook(self.store.read("rules"))

    def _overrides(self) -> dict:
        out = {}
        for r in self.store.read("overrides"):
            if str(r.get("active", "1")) in ("1", "True", "true"):
                try:
                    out.setdefault(r["sku"], {})[int(r["week"])] = float(r["value"])
                except (TypeError, ValueError, KeyError):
                    continue
        return out

    def create_plan(self) -> dict:
        self._require_data()
        master = self.store.read("sku_master")
        settings = self.sku_state.all_settings()
        model = self.active_model()
        pol = self.active_policy()
        panel = self._panel()
        forecasts = forecast_mod.planning_forecast(panel, model["kind"])
        overrides = self._overrides()
        rules = self._rules()
        events = self.store.read("inventory_events")
        lines = replenish.compute_plan(master, settings, forecasts, overrides, rules, pol["params"], events)
        run_id = "RUN-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        wm = self.store.watermark()
        for line in lines:
            line["run_id"] = run_id
        # store plan lines (flat columns; nested values as JSON text)
        flat_rows = []
        for line in lines:
            row = {k: v for k, v in line.items()
                   if k not in ("ledger", "forecast")}
            row["ledger"] = json.dumps(line["ledger"], ensure_ascii=False)
            row["forecast"] = json.dumps(line["forecast"], ensure_ascii=False)
            flat_rows.append({k: ("" if v is None else v) for k, v in row.items()})
        self.store.replace_where("plan_lines", lambda r: r.get("run_id") == run_id, flat_rows)
        self.store.append("runs", [{"run_id": run_id, "created_at": now_iso(),
                                    "decision_week": 1, "model_version": model["version"],
                                    "policy_version": pol["version"], "watermark": wm,
                                    "status": "complete", "note": f"lines={len(lines)}"}], key="run_id")
        return {"run_id": run_id, "lines": len(lines), "model_version": model["version"],
                "policy_version": pol["version"], "watermark": wm,
                "blocking": sum(1 for l in lines if l["blocking"])}

    def latest_run(self) -> dict | None:
        runs = self.store.read("runs")
        return runs[-1] if runs else None

    def _run_id(self, run_id: str | None) -> str:
        if run_id:
            if not any(r["run_id"] == run_id for r in self.store.read("runs")):
                raise ContractError("RUN_NOT_FOUND", f"unknown run {run_id}", "run_id")
            return run_id
        last = self.latest_run()
        if not last:
            raise ContractError("RUN_NOT_FOUND", "no plan run exists yet", "run_id")
        return last["run_id"]

    def _lines(self, run_id: str, full: bool = True) -> dict[str, dict]:
        out = {}
        for r in self.store.read("plan_lines"):
            if r.get("run_id") != run_id:
                continue
            out[r["sku"]] = self._expand_line(r, full)
        return out

    def _expand_line(self, r: dict, full: bool = True) -> dict:
        line = dict(r)
        for key in ("alerts", "cost_detail", "container_plan"):
            line[key] = _parse_json(r.get(key), [] if key == "alerts" else {})
        if full:
            line["ledger"] = _parse_json(r.get("ledger"), [])
            line["forecast"] = _parse_json(r.get("forecast"), {})
        else:
            line["ledger"] = []
            line["forecast"] = {}
        for key in ("clipped", "blocking"):
            line[key] = int(float(r.get(key) or 0))
        for key in ("lead_weeks", "review_weeks", "safety_weeks", "horizon_weeks", "decision_week",
                    "window_start", "window_end", "cases", "final_cases", "order_week"):
            line[key] = int(float(r.get(key) or 0))
        for key in ("forecast_total", "stock", "reserved", "available", "timely_inbound", "raw_indent",
                    "final_units", "exposure_total", "band_high_total", "group_value"):
            line[key] = to_float(r.get(key))
        return line

    def _latest_approval(self, run_id: str) -> dict[str, dict]:
        out = {}
        for r in self.store.read("approvals"):
            if r.get("run_id") == run_id:
                row = dict(r)
                for key in ("approved_cases", "ai_cases"):
                    if row.get(key) not in ("", None):
                        try:
                            row[key] = int(float(row[key]))
                        except (TypeError, ValueError):
                            row[key] = None
                out[r["sku"]] = row
        return out

    def list_skus(self, q: str = "", status: str = "") -> dict:
        master = self.store.read("sku_master")
        last = self.latest_run()
        run_id = last["run_id"] if last else None
        lines = self._lines(run_id, full=False) if run_id else {}
        approvals = self._latest_approval(run_id) if run_id else {}
        ql = (q or "").strip().lower()
        items = []
        counts = {s: 0 for s in APPROVAL_STATUSES}
        for m in master:
            sku = m["sku"]
            line = lines.get(sku)
            approval = approvals.get(sku)
            appr_status = approval["status"] if approval else "Pending"
            counts[appr_status] = counts.get(appr_status, 0) + 1
            hay = " ".join(str(m.get(k, "")) for k in ("sku", "supplier", "brand", "coo", "bu_name", "dept_name")).lower()
            if ql and ql not in hay:
                continue
            if status and appr_status != status:
                continue
            alerts = line["alerts"] if line else []
            items.append({
                "sku": sku, "supplier": m.get("supplier", ""), "coo": m.get("coo", ""), "brand": m.get("brand", ""),
                "run_id": run_id, "status": appr_status,
                "cases": line["cases"] if line else None,
                "approved_cases": approval.get("approved_cases") if approval else None,
                "forecast_total": line["forecast_total"] if line else None,
                "alerts": [a["code"] for a in alerts],
                "blocking": bool(line and line["blocking"]),
                "first_shortage_week": line["first_shortage_week"] if line else None,
            })
        return {"items": items, "counts": counts, "run_id": run_id, "total": len(master)}

    def sku_detail(self, sku: str, run_id: str | None = None) -> dict:
        master = {m["sku"]: m for m in self.store.read("sku_master")}
        if sku not in master:
            raise ContractError("SKU_NOT_FOUND", f"unknown SKU {sku}", "sku")
        run_id = self._run_id(run_id)
        line = self._lines(run_id).get(sku)
        approval = self._latest_approval(run_id).get(sku)
        settings = self.sku_state.get_settings(sku)
        rules = self.store.read("rules")
        m = master[sku]
        applicable = [r for r in rules if (
            r.get("sku") == sku or (r.get("brand") and r.get("brand") == m.get("brand") and r.get("scope_type") == "brand")
            or (r.get("scope_type") == "supplier" and r.get("supplier") == m.get("supplier"))
            or (r.get("scope_type") == "supplier_coo" and r.get("supplier") == m.get("supplier")
                and (not r.get("coo") or str(r.get("coo")).lower() == str(m.get("coo", "")).lower()))
        )]
        model = self.active_model()
        pol = self.active_policy()
        return {"sku": sku, "master": m, "settings": settings, "line": line, "approval": approval,
                "run_id": run_id, "rules": applicable, "events": self.sku_state.list_events(sku),
                "model": model, "policy": pol,
                "overrides": [r for r in self.store.read("overrides") if r.get("sku") == sku]}

    # ------------------------------------------------------------ settings
    def update_settings(self, sku: str, payload: dict, actor: str = "", reason: str = "") -> dict:
        if sku not in {m["sku"] for m in self.store.read("sku_master")}:
            raise ContractError("SKU_NOT_FOUND", f"unknown SKU {sku}", "sku")
        return self.sku_state.update_settings(sku, payload, actor, reason)

    def add_event(self, payload: dict) -> dict:
        return self.sku_state.add_event(payload)

    def save_override(self, payload: dict) -> dict:
        sku = str(payload.get("sku", "")).strip()
        if sku not in {m["sku"] for m in self.store.read("sku_master")}:
            raise ContractError("SKU_NOT_FOUND", f"unknown SKU {sku}", "sku")
        try:
            week = int(payload.get("week"))
            value = float(payload.get("value"))
        except (TypeError, ValueError):
            raise ContractError("OVERRIDE_INVALID", "week and value are required numbers", "week")
        if not 1 <= week <= 52:
            raise ContractError("OVERRIDE_INVALID", "week must be 1..52", "week")
        if value < 0:
            raise ContractError("OVERRIDE_INVALID", "forecast override must be non-negative", "value")
        reason = str(payload.get("reason") or "").strip()
        actor = str(payload.get("actor") or "").strip()
        if not reason or not actor:
            raise ContractError("REASON_REQUIRED", "override requires actor and reason", "reason")
        rows = self.store.read("overrides")
        for r in rows:
            if r.get("sku") == sku and str(r.get("week")) == str(week):
                r["active"] = "0"
        row = {"override_id": f"OV-{sku}-{week}-{len(rows) + 1}", "sku": sku, "week": week,
               "value": value, "reason": reason, "actor": actor, "created_at": now_iso(),
               "active": "1", "replaced_ai": payload.get("replaced_ai", "")}
        self.store.write("overrides", rows + [row])
        return row

    # ------------------------------------------------------------ what-if
    def what_if(self, run_id: str, sku: str, changes: dict) -> dict:
        run_id = self._run_id(run_id)
        master = {m["sku"]: m for m in self.store.read("sku_master")}
        if sku not in master:
            raise ContractError("SKU_NOT_FOUND", f"unknown SKU {sku}", "sku")
        lines = self._lines(run_id)
        if sku not in lines:
            raise ContractError("SKU_NOT_FOUND", f"SKU {sku} not in run {run_id}", "sku")
        line = lines[sku]
        settings = self.sku_state.get_settings(sku)
        base_forecast = {int(w): {"ai": v, "source": "run"} for w, v in line["forecast"].items()}
        pol = self.active_policy()
        group_members = [s for s, l in lines.items() if l["group_key"] == line["group_key"] and s != sku]
        changes = dict(changes or {})
        changes["_group_members"] = group_members
        res = policy_mod.what_if(line, master[sku], settings, base_forecast, self._rules(), pol["params"],
                                 self.store.read("inventory_events"), changes)
        res["run_id"] = run_id
        res["policy_version"] = pol["version"]
        return res

    # ------------------------------------------------------------ approval
    def approve(self, run_id: str, sku: str, payload: dict) -> dict:
        run_id = self._run_id(run_id)
        lines = self._lines(run_id)
        if sku not in lines:
            raise ContractError("SKU_NOT_FOUND", f"SKU {sku} not in run {run_id}", "sku")
        line = lines[sku]
        status = payload.get("status")
        if status not in APPROVAL_STATUSES:
            raise ContractError("APPROVAL_INVALID", f"status must be one of {APPROVAL_STATUSES}", "status")
        reason = (payload.get("reason") or "").strip()
        actor = (payload.get("actor") or "").strip()
        if not actor:
            raise ContractError("ACTOR_REQUIRED", "actor is required", "actor")
        ai_cases = int(line["cases"])
        approved_cases = payload.get("approved_cases")
        if approved_cases in ("", None):
            approved_cases = ai_cases
        else:
            try:
                approved_cases = int(approved_cases)
            except (TypeError, ValueError):
                raise ContractError("APPROVAL_INVALID", "approved_cases must be an integer", "approved_cases")
            if approved_cases < 0:
                raise ContractError("APPROVAL_INVALID", "approved_cases must be non-negative", "approved_cases")
        deviation = approved_cases != ai_cases
        if status == "Rejected" and not reason:
            raise ContractError("REASON_REQUIRED", "rejecting a SKU requires a reason", "reason")
        if deviation and not reason:
            raise ContractError("REASON_REQUIRED", "changing the quantity requires a reason", "reason")
        if status == "Approved" and line["blocking"]:
            blocking = [a for a in line["alerts"] if a.get("blocking")]
            raise ContractError("ALERT_BLOCKING",
                                "cannot approve with blocking alerts: " + "; ".join(a["code"] for a in blocking),
                                "status", {"alerts": blocking})
        run = next(r for r in self.store.read("runs") if r["run_id"] == run_id)
        approval = {
            "approval_id": f"AP-{run_id}-{sku}-{len(self.store.read('approvals')) + 1}",
            "run_id": run_id, "sku": sku, "status": status, "approved_cases": approved_cases,
            "reason": reason, "actor": actor, "created_at": now_iso(),
            "model_version": run["model_version"], "policy_version": run["policy_version"],
            "ai_cases": ai_cases,
        }
        # keep the latest event per (run, sku) in the table
        self.store.replace_where("approvals", lambda r: r.get("run_id") == run_id and r.get("sku") == sku,
                                 [approval])
        # shared container change: other approved SKUs in the same group need review
        affected = []
        if deviation and status == "Approved":
            affected = self._mark_group_affected(run_id, lines, sku, approved_cases, actor)
        result = dict(approval)
        result["affected"] = affected
        return result

    def _mark_group_affected(self, run_id, lines, sku, approved_cases, actor):
        line = lines[sku]
        approvals = self._latest_approval(run_id)
        # recompute group plan using approved quantities for approved members
        entries = []
        for s, l in lines.items():
            if l["group_key"] != line["group_key"] or l["cases"] <= 0:
                continue
            qty = l["cases"]
            a = approvals.get(s)
            if s == sku:
                qty = approved_cases
            elif a and a["status"] == "Approved":
                qty = int(float(a["approved_cases"] or l["cases"]))
            entries.append({"sku": s, "cases": qty, "supplier": l["supplier"], "coo": l["coo"],
                            "case_pack": to_float(l["case_pack"], 1),
                            "cbm_per_case": None, "weight_per_case": None, "cases_per_pallet": None,
                            "max_cases_per_container": None})
        rules = self._rules()
        for e in entries:
            l = lines[e["sku"]]
            cbm_rule = rules.get("cbm_per_case", sku=e["sku"], supplier=e["supplier"], coo=e["coo"], brand=l["brand"])
            wpc_rule = rules.get("weight_per_case", sku=e["sku"], supplier=e["supplier"], coo=e["coo"], brand=l["brand"])
            cpp_rule = rules.get("cases_per_pallet", sku=e["sku"], supplier=e["supplier"], coo=e["coo"], brand=l["brand"])
            mcc_rule = rules.get("max_cases_per_container", sku=e["sku"], supplier=e["supplier"], coo=e["coo"],
                                 brand=l["brand"], container=self.active_policy()["params"].get("container_type", "20ft"))
            e["cbm_per_case"] = cbm_rule.value if cbm_rule else None
            e["weight_per_case"] = wpc_rule.value if wpc_rule else None
            e["cases_per_pallet"] = cpp_rule.value if cpp_rule else None
            e["max_cases_per_container"] = mcc_rule.value if mcc_rule else None
        new_plan = replenish.plan_group(entries, rules, self.active_policy()["params"].get("container_type", "20ft"))
        old_plan = line["container_plan"] if isinstance(line["container_plan"], dict) else {}
        changed = (new_plan["containers"] != old_plan.get("containers")
                   or new_plan["total_cases"] != old_plan.get("total_cases")
                   or new_plan.get("fill_rate") != old_plan.get("fill_rate"))
        affected = []
        if changed:
            for s, l in lines.items():
                if s == sku or l["group_key"] != line["group_key"]:
                    continue
                a = approvals.get(s)
                if a and a["status"] == "Approved":
                    updated = dict(a)
                    updated["status"] = "Needs review"
                    updated["reason"] = (f"shared container plan changed after {sku} was approved "
                                         f"({old_plan.get('containers')} -> {new_plan['containers']} containers)")
                    updated["created_at"] = now_iso()
                    self.store.replace_where("approvals",
                                             lambda r, s=s: r.get("run_id") == run_id and r.get("sku") == s,
                                             [updated])
                    affected.append(s)
        return affected

    # ------------------------------------------------------------ export
    def export_csv(self, run_id: str, kind: str = "final") -> str:
        run_id = self._run_id(run_id)
        run = next(r for r in self.store.read("runs") if r["run_id"] == run_id)
        lines = self._lines(run_id)
        approvals = self._latest_approval(run_id)
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        if kind == "default":
            w.writerow(["run_id", "sku", "week", "ai_forecast", "band_low", "band_high", "model_version",
                        "policy_version", "watermark"])
            band = float(self.active_policy()["params"].get("band", 0.2))
            for sku, line in lines.items():
                for wk in range(1, 53):
                    v = line["forecast"].get(str(wk), "")
                    try:
                        fv = float(v)
                        lo, hi = round(fv * (1 - band), 2), round(fv * (1 + band), 2)
                    except (TypeError, ValueError):
                        lo = hi = ""
                    w.writerow([run_id, sku, f"{wk:02d}", v, lo, hi, run["model_version"],
                                run["policy_version"], run["watermark"]])
        elif kind == "final":
            w.writerow(["run_id", "sku", "supplier", "coo", "brand", "status", "ai_cases", "approved_cases",
                        "final_cases", "final_units", "order_week", "horizon_weeks", "lead_weeks",
                        "review_weeks", "safety_weeks", "first_shortage_week", "alerts", "blocking",
                        "reason", "actor", "approved_at", "model_version", "policy_version", "watermark"])
            for sku, line in lines.items():
                a = approvals.get(sku)
                status = a["status"] if a else "Pending"
                final_cases = int(float(a["approved_cases"])) if a and a.get("approved_cases") not in ("", None) \
                    and status == "Approved" else int(line["cases"])
                pack = to_float(line.get("case_pack"), 0)
                w.writerow([run_id, sku, line["supplier"], line["coo"], line["brand"], status, line["cases"],
                            a["approved_cases"] if a else "", final_cases, final_cases * pack,
                            line["order_week"], line["horizon_weeks"], line["lead_weeks"], line["review_weeks"],
                            line["safety_weeks"], line["first_shortage_week"],
                            ";".join(x["code"] for x in line["alerts"]), line["blocking"],
                            a["reason"] if a else "", a["actor"] if a else "", a["created_at"] if a else "",
                            run["model_version"], run["policy_version"], run["watermark"]])
        else:
            raise ContractError("EXPORT_KIND_INVALID", "kind must be 'default' or 'final'", "kind")
        return buf.getvalue()

    # ------------------------------------------------------------ evaluation
    def _sales_rows(self, dataset: str = "all", sku: str = "") -> list[dict]:
        rows = self.store.read("sales")
        ds = str(dataset or "all").strip()
        if ds and ds.lower() != "all":
            rows = [r for r in rows if r.get("batch_id") == ds]
        name = str(sku or "").strip().lower()
        if name:
            rows = [r for r in rows if str(r.get("sku", "")).lower() == name]
        return rows

    @staticmethod
    def _describe_rows(subset: list[dict], ds_id: str, label: str, batch_id: str = "") -> dict:
        skus, weeks = set(), set()
        for r in subset:
            skus.add(r.get("sku", ""))
            try:
                w = int(float(r.get("week")))
            except (TypeError, ValueError):
                continue
            if 1 <= w <= 52:
                weeks.add(w)
        return {"id": ds_id, "label": label, "batch_id": batch_id, "rows": len(subset), "skus": len(skus),
                "weeks": len(weeks), "week_min": min(weeks) if weeks else None,
                "week_max": max(weeks) if weeks else None}

    def list_datasets(self) -> list[dict]:
        """Datasets available for evaluation: all imported sales, or one imported source batch each."""
        rows = self.store.read("sales")
        out = []
        if rows:
            out.append(self._describe_rows(rows, "all", "All imported data"))
        by_batch: dict[str, list[dict]] = {}
        for r in rows:
            by_batch.setdefault(r.get("batch_id", ""), []).append(r)
        for s in self.store.read("sources"):
            bid = s.get("batch_id", "")
            label = f"{s.get('path') or '(unknown file)'} · {bid}"
            out.append(self._describe_rows(by_batch.get(bid, []), bid, label, bid))
        return out

    def preview_dataset(self, dataset: str = "all", sku: str = "") -> dict:
        """Summary, sample rows and a weekly totals series for the chosen evaluation dataset."""
        ds = str(dataset or "all").strip() or "all"
        sku_name = str(sku or "").strip()
        rows = self._sales_rows(ds, sku_name)
        if not rows:
            raise ContractError("EVAL_DATASET_EMPTY", "no sales rows match this dataset / SKU", "dataset",
                                {"dataset": ds, "sku": sku_name})
        skus, weeks, kinds = set(), set(), {}
        weekly: dict[int, dict] = {}
        parsed = []
        for r in rows:
            try:
                w = int(float(r.get("week")))
            except (TypeError, ValueError):
                continue
            if not 1 <= w <= 52:
                continue
            name = str(r.get("sku", "")).strip()
            skus.add(name)
            weeks.add(w)
            kind = (r.get("kind") or "Normal").strip() or "Normal"
            kinds[kind] = kinds.get(kind, 0) + 1
            wk = weekly.setdefault(w, {"week": w, "sales": 0.0, "forecast": 0.0, "rows": 0})
            wk["rows"] += 1
            sales_v = to_float(r.get("sales_qty"), 0.0)
            forecast_v = to_float(r.get("forecast_qty"), 0.0)
            if sales_v > 0:
                wk["sales"] += sales_v
            if forecast_v > 0:
                wk["forecast"] += forecast_v
            parsed.append((name, w, kind, r))
        parsed.sort(key=lambda x: (x[0], x[1]))
        sample = [{"sku": s, "week": w, "kind": k, "forecast_qty": to_float(r.get("forecast_qty"), None),
                   "sales_qty": to_float(r.get("sales_qty"), None), "asp": to_float(r.get("asp"), None),
                   "pog": to_float(r.get("pog"), None)} for s, w, k, r in parsed[:12]]
        return {"dataset": ds, "sku": sku_name, "rows": len(rows), "skus": len(skus), "weeks": len(weeks),
                "week_min": min(weeks) if weeks else None, "week_max": max(weeks) if weeks else None,
                "kinds": kinds, "sample": sample, "weekly": [weekly[w] for w in sorted(weekly)],
                "sku_list": sorted(skus)[:30], "sku_count": len(skus)}

    def evaluate_forecast(self, dataset: str = "all", sku: str = "") -> dict:
        self._require_data()
        ds = str(dataset or "all").strip() or "all"
        sku_name = str(sku or "").strip()
        if ds.lower() == "all" and not sku_name:
            panel = self._panel()
        else:
            rows = self._sales_rows(ds, sku_name)
            if not rows:
                raise ContractError("EVAL_DATASET_EMPTY", "no sales rows match this dataset / SKU", "dataset",
                                    {"dataset": ds, "sku": sku_name})
            panel = forecast_mod.build_panel(rows)
        wm = self.store.watermark()
        pol = self.active_policy()
        band = float(pol["params"].get("band", 0.2))
        cache_key = ("wf", wm, band, ds, sku_name.lower())
        if cache_key not in self._eval_cache:
            wf = forecast_mod.walk_forward(panel, band=band)
            cal = forecast_mod.calibrate_band(panel, band=band,
                                              target=float(pol["params"].get("service_target", 0.95)),
                                              min_samples=int(pol["params"].get("min_calibration_samples", 30)))
            self._eval_cache[cache_key] = {"walk_forward": wf, "calibration": cal, "band": band}
        result = dict(self._eval_cache[cache_key])
        result["models"] = self.list_models()
        result["policy"] = pol
        result["watermark"] = wm
        weeks = sorted({w for series in panel.values() for w in series})
        label = "All imported data" if ds.lower() == "all" else ds
        for d in self.list_datasets():
            if d["id"] == ds:
                label = d["label"]
                break
        result["dataset"] = {"id": ds, "label": label, "sku": sku_name, "skus": len(panel),
                             "weeks": len(weeks), "week_min": weeks[0] if weeks else None,
                             "week_max": weeks[-1] if weeks else None,
                             "rows": sum(len(series) for series in panel.values())}
        return result

    def create_policy(self, params: dict, actor: str = "", note: str = "") -> dict:
        base = self.active_policy()["params"]
        merged = {**base, **(params or {})}
        for group in ("weights", "rates"):
            if isinstance((params or {}).get(group), dict):
                merged[group] = {**base.get(group, {}), **params[group]}
        validate_policy_params(merged)
        rows = self.store.read("policy_versions")
        existing_ids = {r["version"] for r in rows}
        n = 1
        while f"P{n}" in existing_ids:
            n += 1
        pv = PolicyVersion(version=f"P{n}", name=(params or {}).get("name") or f"Candidate policy P{n}",
                           status="candidate", params=merged, created_by=actor, note=note)
        self.store.append("policy_versions", [pv.to_dict()], key="version")
        return pv.to_dict()

    def publish_policy(self, version: str, actor: str = "") -> dict:
        rows = self.store.read("policy_versions")
        target = next((r for r in rows if r["version"] == version), None)
        if not target:
            raise ContractError("POLICY_NOT_FOUND", f"unknown policy {version}", "version")
        params = validate_policy_params(_parse_json(target.get("params"), {}))
        for r in rows:
            r["status"] = "active" if r["version"] == version else "retired"
        self.store.write("policy_versions", rows)
        return {"version": version, "status": "active", "params": params, "actor": actor}

    def rollback_policy(self, version: str, actor: str = "") -> dict:
        return self.publish_policy(version, actor)

    # ------------------------------------------------------------ backups
    def create_backup(self, note: str = "") -> dict:
        return self.store.create_backup(note)

    def list_backups(self) -> list[dict]:
        return self.store.list_backups()

    def verify_backup(self, backup_id: str) -> dict:
        return self.store.verify_backup(backup_id)

    def restore_backup(self, backup_id: str) -> dict:
        return self.store.restore_backup(backup_id)
