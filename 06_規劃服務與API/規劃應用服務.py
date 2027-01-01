"""Application service: import, plan runs, what-if, approvals, exports, evaluation, backups."""

from __future__ import annotations

import ast
import csv
import hashlib
import io
import json
import os
from datetime import datetime, timezone

import 補貨決策服務 as replenish
import 決策政策與評估服務 as policy_mod
import MOQ規則導入服務 as ingest
import 需求預測服務 as forecast_mod
from SKU狀態服務 import SkuStateService
from 本地CSV儲存庫 import CsvStore, StoreError, TABLES
from 規劃共用工具 import clean_path_text, now_iso, read_json, sha256_file, to_float, write_json
from 規劃資料契約 import (APPROVAL_STATUSES, ContractError, DEFAULT_POLICY_PARAMS, HARD_BLOCK_ALERTS,
                     ModelVersion, PolicyVersion, RuleRecord, validate_policy_params, validate_rule)
from 補貨決策服務 import RuleBook, _eff_week
from 規劃參數 import CONSTANT

ALLOWED_SUFFIXES = (".csv", ".xlsx", ".xlsm")
BLOCKING_ISSUE_CODES = ("COO_CONFLICT", "BLOCK_UNCLASSIFIED", "RULE_INVALID", "RULE_VALUE_MISSING",
                        "INVALID_PACK", "MISSING_LEAD_TIME", "MISSING_SUPPLIER", "MISSING_SKU",
                        "INVALID_WEEK", "UNKNOWN_FORECAST_TYPE")
INCOMPLETE_RUN_STATUSES = ("building", "incomplete", "failed")
MASTER_OVERRIDE_FIELDS = ("lead_days", "case_pack", "supplier", "coo", "brand", "delisted")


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


_SPEC_PALLET_KEYS = (("Length", True), ("Width", True), ("Height", True), ("Tare", False),
                     ("MaxWeight", True), ("MaxHeight", True))
_SPEC_CONTAINER_KEYS = (("InternalLength", True), ("InternalWidth", True), ("InternalHeight", True),
                        ("DoorWidth", True), ("DoorHeight", True), ("MaxPayload", True), ("MaxCBM", True),
                        ("Positions", True))
_SPEC_CARTON_KEYS = (("Length", True), ("Width", True), ("Height", True), ("GrossWeight", True),
                     ("MaxLayers", True), ("Rotate", False))


def _check_spec_object(obj, keys, label):
    if not isinstance(obj, dict):
        raise ContractError("SPECS_INVALID", f"{label} must be an object", "specs")
    for key, positive in keys:
        v = obj.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf")):
            raise ContractError("SPECS_INVALID", f"{label}.{key} must be a number", "specs")
        if positive and v <= 0:
            raise ContractError("SPECS_INVALID", f"{label}.{key} must be greater than 0", "specs")
        if not positive and v < 0:
            raise ContractError("SPECS_INVALID", f"{label}.{key} cannot be negative", "specs")
    if "Rotate" in obj and obj.get("Rotate") not in (0, 1):
        raise ContractError("SPECS_INVALID", f"{label}.Rotate must be 0 or 1", "specs")


def validate_container_specs(specs) -> dict:
    """Validate the pallet / container / carton geometry specs (keys and signs).

    An empty object is valid (geometry is then reported as unchecked). Extra descriptive keys
    (e.g. ``Pallet``, ``Container``) are allowed.
    """
    if not isinstance(specs, dict):
        raise ContractError("SPECS_INVALID", "container specs must be a JSON object", "specs")
    if specs.get("pallet") is not None:
        _check_spec_object(specs["pallet"], _SPEC_PALLET_KEYS, "pallet")
    if specs.get("container") is not None:
        _check_spec_object(specs["container"], _SPEC_CONTAINER_KEYS, "container")
    containers = specs.get("containers")
    if containers is not None:
        if not isinstance(containers, dict):
            raise ContractError("SPECS_INVALID", "containers must be an object keyed by container type", "specs")
        for name, c in containers.items():
            _check_spec_object(c, _SPEC_CONTAINER_KEYS, f"containers.{name}")
    cartons = specs.get("cartons")
    if cartons is not None:
        if not isinstance(cartons, dict):
            raise ContractError("SPECS_INVALID", "cartons must be an object keyed by SKU", "specs")
        for sku, c in cartons.items():
            _check_spec_object(c, _SPEC_CARTON_KEYS, f"cartons.{sku}")
    return specs


def forecast_mod_result_hash(result: dict) -> str:
    """Deterministic hash of a forecast-evaluation result (excludes ids, timestamps and display metadata)."""
    def strip(o):
        if isinstance(o, dict):
            return {k: strip(v) for k, v in o.items()
                    if k not in ("eval_id", "models", "policy", "dataset", "split", "active_model",
                                 "result_hash", "watermark")}
        if isinstance(o, list):
            return [strip(x) for x in o]
        return o
    payload = {"walk_forward": strip(result.get("walk_forward")), "calibration": result.get("calibration"),
               "band": result.get("band")}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]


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
        self._recover_runs()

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

    def browse_sources(self, path: str = "") -> dict:
        """Server-side folder browser restricted to the allowed source folders."""
        raw = clean_path_text(path)
        if not raw:
            dirs = [{"name": os.path.basename(d.rstrip("\\/")) or d, "path": d, "type": "dir"}
                    for d in self.source_dirs if os.path.isdir(d)]
            return {"path": "", "parent": "", "dirs": dirs, "files": []}
        p = os.path.abspath(raw)
        real = os.path.realpath(p)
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
            raise ContractError("SOURCE_NOT_ALLOWED", "path is outside the allowed source folders", "path",
                                {"source_dirs": self.source_dirs})
        if not os.path.isdir(p):
            raise ContractError("SOURCE_DIR_INVALID", f"folder not found: {p}", "path")
        dirs, files = [], []
        try:
            for name in sorted(os.listdir(p)):
                fp = os.path.join(p, name)
                if os.path.isdir(fp):
                    dirs.append({"name": name, "path": fp, "type": "dir"})
                elif name.lower().endswith(ALLOWED_SUFFIXES):
                    files.append({"name": name, "path": fp, "type": "file"})
        except OSError as exc:
            raise ContractError("SOURCE_DIR_INVALID", f"cannot list folder: {exc}", "path")
        parent = os.path.dirname(p)
        parent_ok = False
        for d in allowed:
            try:
                if os.path.commonpath([d, os.path.realpath(parent)]) == d:
                    parent_ok = True
                    break
            except ValueError:
                continue
        return {"path": p, "parent": parent if parent_ok and parent != p else "", "dirs": dirs, "files": files}

    # ------------------------------------------------------------ defaults
    def _ensure_defaults(self):
        if not self.store.read("model_versions"):
            self.store.write("model_versions", [
                ModelVersion(version="M1", name="MA4 (4-week trailing mean)", kind="ma4", status="active",
                             params={"window": 4}, note="baseline champion").to_dict(),
                ModelVersion(version="M2", name="LightGBM (candidate)", kind="lightgbm",
                             status="candidate",
                             params={"n_estimators": 120, "learning_rate": 0.08, "num_leaves": 31,
                                     "min_child_samples": 20, "random_state": 20261230, "scope": "per_sku"},
                             note="available" if forecast_mod._candidate_available()
                             else "dependency lightgbm not installed: candidate unavailable").to_dict(),
            ])
        if not self.store.read("policy_versions"):
            self.store.write("policy_versions", [
                PolicyVersion(version="P1", name="Default provisional policy", status="active",
                              params=dict(DEFAULT_POLICY_PARAMS), created_by="system",
                              note="provisional defaults; confirm with business owner").to_dict()])

    def _recover_runs(self):
        """Runs left in 'building' by an interrupted process are marked incomplete (never treated as complete)."""
        rows = self.store.read("runs")
        changed = False
        for r in rows:
            if r.get("status") == "building":
                r["status"] = "incomplete"
                r["note"] = ((r.get("note") or "") + " | marked incomplete at startup").strip(" |")
                changed = True
        if changed:
            self.store.write("runs", rows)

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

    # ------------------------------------------------------------ parameter registry
    def params_payload(self) -> dict:
        import 規劃參數 as param_registry
        pol = self.active_policy()
        return {"params": param_registry.defaults_payload(), "groups": param_registry.GROUPS,
                "policy": {"version": pol["version"], "name": pol["name"], "params": pol["params"]},
                "values": param_registry.values_from_policy(pol["params"]),
                "constants": dict(param_registry.CONSTANT)}

    def params_export_csv(self) -> str:
        import 規劃參數 as param_registry
        pol = self.active_policy()
        vals = param_registry.values_from_policy(pol["params"])
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(["key", "group", "label", "unit", "scope", "default", "current", "min", "max",
                    "editable", "source", "help"])
        for p in param_registry.REGISTRY:
            cur = vals.get(p["key"], p["default"]) if p["source"] == "policy" else p["default"]
            w.writerow([p["key"], p["group"], p["label"], p["unit"], p["scope"],
                        "" if p["default"] is None else p["default"],
                        "" if cur is None else cur,
                        "" if p["min"] is None else p["min"],
                        "" if p["max"] is None else p["max"],
                        "yes" if p["editable"] else "no", p["source"], p["help"]])
        return buf.getvalue()

    # ------------------------------------------------------------ status
    def status(self) -> dict:
        model = self.active_model()
        pol = self.active_policy()
        sources = self.store.read("sources")
        runs = self.store.read("runs")
        blocks = self.store.read("moq_blocks")
        last_run = self.latest_run()
        counts = {"skus": len(self.store.read("sku_master")), "sales_rows": len(self.store.read("sales")),
                  "rules": len(self.store.read("rules")), "blocks": len(blocks),
                  "unclassified_blocks": sum(1 for b in blocks if b.get("status") == "unclassified"),
                  "issues": len(self.store.read("issues")),
                  "master_overrides": sum(1 for r in self.store.read("sku_overrides")
                                          if str(r.get("active")) == "1")}
        return {
            "watermark": self.store.watermark(),
            "data_source": sources[-1] if sources else None,
            "sources": sources,
            "model": model, "policy": pol, "counts": counts,
            "last_run": last_run, "source_dirs": self.source_dirs,
            "single_user_local": True,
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

    def commit_source(self, path: str, assignments: dict | None = None, actor: str = "",
                      sheets: list[str] | None = None) -> dict:
        path = self._check_source_path(path)
        d = self._discover(path)
        assignments = assignments or {}
        sha = d["sha256"]
        batch_id = f"B-{sha[:10]}"
        existing_sources = {r["batch_id"]: r for r in self.store.read("sources")}
        is_repeat = batch_id in existing_sources
        selected = set(sheets) if sheets else None

        def keep(row):
            return selected is None or row.get("sheet", "") in selected

        # master
        master_rows = [dict(r, batch_id=batch_id) for r in d["master"] if keep(r)]
        existing_skus = {r["sku"] for r in self.store.read("sku_master")}
        new_master = [r for r in master_rows if r["sku"] not in existing_skus]
        master_added = self.store.append("sku_master", new_master, key="sku") if new_master else 0

        # sales
        sales_rows = [dict(r, batch_id=batch_id) for r in d["sales"] if keep(r)]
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
            if not keep(b):
                continue
            assign = assignments.get(b["block_id"]) or {}
            kind = assign.get("kind") or b.get("assigned_kind") or ""
            scope = assign.get("scope_type") or b.get("scope_type") or "supplier"
            unit = assign.get("unit") or ""
            status = "classified" if kind and kind != "unclassified" else "unclassified"
            block_rows.append({
                "block_id": f"{batch_id}-{b['block_id']}", "batch_id": batch_id, "sheet": b["sheet"],
                "section": b["section"], "header_row": b["header_row"], "start_row": b["start_row"],
                "end_row": b["end_row"], "rows": b["rows"], "supplier": b["supplier"],
                "headers": json.dumps(b["headers"], ensure_ascii=False),
                "suggested_kind": b["suggested_kind"], "assigned_kind": kind, "scope_type": scope,
                "unit": unit,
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
        # blocks: replace this batch's blocks for the re-imported sheets only (a subset re-import
        # must not delete the other sheets' blocks)
        existing_blocks = self.store.read("moq_blocks")
        if selected is None:
            keep_blocks = [r for r in existing_blocks if r.get("batch_id") != batch_id]
        else:
            keep_blocks = [r for r in existing_blocks
                           if not (r.get("batch_id") == batch_id and r.get("sheet") in selected)]
        self.store.write("moq_blocks", keep_blocks + block_rows)

        # rules: every rule stores the batch that produced it and its rule_id carries that batch, so
        # a re-import replaces this batch's rules (selected sheets only) instead of silently keeping
        # the old rows. A revised workbook (same file name, new content -> new batch) supersedes the
        # rules an earlier import of the same file left behind.
        all_rules = self.store.read("rules")
        if selected is None:
            same_batch = [r for r in all_rules if r.get("batch_id") == batch_id]
        else:
            same_batch = [r for r in all_rules
                          if r.get("batch_id") == batch_id and r.get("source_sheet") in selected]
        same_ids = {id(r) for r in same_batch}
        other = [r for r in all_rules if id(r) not in same_ids]
        source_name = os.path.basename(path)
        revised = [r for r in other
                   if r.get("batch_id") != batch_id and r.get("source_file") == source_name
                   and r.get("status") not in ("superseded", "disabled")]
        for r in revised:
            r["status"] = "superseded"
            note = r.get("note") or ""
            if "superseded by re-import" not in note:
                r["note"] = (note + f" | superseded by re-import {batch_id}").strip(" |")[:500]
        revised_ids = {id(r) for r in revised}
        kept_other = [r for r in other if id(r) not in revised_ids]
        prior_ids = {r["rule_id"] for r in kept_other}
        previous_batch_ids = {r["rule_id"] for r in same_batch}
        rule_dicts = [r.to_dict() for r in new_rules if r.rule_id not in prior_ids]
        # de-duplicate within the batch by rule_id
        dedup = {}
        for r in rule_dicts:
            dedup[r["rule_id"]] = r
        rule_dicts = list(dedup.values())
        self.store.write("rules", kept_other + revised + rule_dicts)
        # rules_added = rule ids that did not exist for this batch before (re-import replaces its own rules)
        if is_repeat and not assignments:
            rules_added = 0
        else:
            rules_added = len([r for r in rule_dicts if r["rule_id"] not in previous_batch_ids])

        # issues
        issues = [i for i in d["issues"] if selected is None or i.get("sheet", "") in selected] + rule_issues
        issue_rows = [{"batch_id": batch_id, "sheet": i.get("sheet", ""), "row": i.get("row", 0),
                       "code": i.get("code", ""), "message": i.get("message", ""), "value": i.get("value", "")}
                      for i in issues]
        if selected is None:
            self.store.replace_where("issues", lambda r: r.get("batch_id") == batch_id, issue_rows)
        else:
            self.store.replace_where(
                "issues", lambda r: not (r.get("batch_id") == batch_id and r.get("sheet", "") in selected),
                issue_rows)

        # settings for new SKUs
        self.sku_state.ensure_for_master(self.store.read("sku_master"))

        if not is_repeat:
            self.store.append("sources", [{
                "batch_id": batch_id, "kind": os.path.splitext(path)[1].lstrip(".").lower(),
                "path": os.path.abspath(path), "sha256": sha, "imported_at": now_iso(),
                "status": "committed", "note": f"actor={actor or 'unknown'}",
                "rows": len(sales_rows) + len(master_rows)}], key="batch_id")
        else:
            # re-import of the same file: refresh the stored location (rows imported before the full-path
            # fix kept only the file name, which made the source check report 'missing')
            abs_path = os.path.abspath(path)
            src_rows = self.store.read("sources")
            for s in src_rows:
                if s.get("batch_id") == batch_id and s.get("path") != abs_path:
                    s["path"] = abs_path
                    s["kind"] = os.path.splitext(path)[1].lstrip(".").lower()
                    self.store.write("sources", src_rows)
                    break
        return {"batch_id": batch_id, "sha256": sha, "sales_added": sales_added, "master_added": master_added,
                "rules_added": rules_added, "rules_total": len(self.store.read("rules")),
                "blocks": [{"block_id": r["block_id"], "status": r["status"], "assigned_kind": r["assigned_kind"],
                            "rows": r["rows"]} for r in block_rows],
                "issues": issues[:200], "issue_count": len(issues), "idempotent_repeat": is_repeat}

    def check_sources(self) -> list[dict]:
        out = []
        for s in self.store.read("sources"):
            p = s.get("path", "")
            current = ""
            if not p or not os.path.exists(p):
                status = "missing"
            else:
                current = sha256_file(p)
                status = "unchanged" if current == s.get("sha256", "") else "changed"
            out.append({"batch_id": s.get("batch_id", ""), "path": p, "status": status,
                        "stored_sha256": s.get("sha256", ""), "current_sha256": current,
                        "imported_at": s.get("imported_at", "")})
        return out

    def list_issues(self, code: str = "", blocking_only: bool = False) -> dict:
        rows = self.store.read("issues")
        codes = sorted({r.get("code", "") for r in rows})
        out = []
        for r in rows:
            row = dict(r, blocking=r.get("code") in BLOCKING_ISSUE_CODES)
            if code and row.get("code") != code:
                continue
            if blocking_only and not row["blocking"]:
                continue
            out.append(row)
        return {"issues": out, "codes": codes, "total": len(out)}

    # ------------------------------------------------------------ rules
    def list_rules(self, rule_type: str = "", scope: str = "", status: str = "") -> dict:
        rows = self.store.read("rules")
        types = sorted({r.get("rule_type", "") for r in rows})
        statuses = sorted({r.get("status", "") for r in rows})
        out = []
        for r in rows:
            if rule_type and r.get("rule_type") != rule_type:
                continue
            if scope and r.get("scope_type") != scope:
                continue
            if status and r.get("status") != status:
                continue
            out.append(r)
        return {"rules": out, "types": types, "statuses": statuses, "total": len(out)}

    def _rule_row(self, rows, rule_id):
        target = next((r for r in rows if r.get("rule_id") == rule_id), None)
        if not target:
            raise ContractError("RULE_NOT_FOUND", f"unknown rule {rule_id}", "rule_id")
        return target

    def confirm_rule(self, rule_id: str, actor: str = "") -> dict:
        rows = self.store.read("rules")
        target = self._rule_row(rows, rule_id)
        if target.get("status") == "superseded":
            raise ContractError("RULE_INVALID", f"rule {rule_id} is superseded; edit creates a new version",
                                "status")
        target["status"] = "confirmed"
        target["confirmed_by"] = actor
        self.store.write("rules", rows)
        return target

    def disable_rule(self, rule_id: str, actor: str = "") -> dict:
        rows = self.store.read("rules")
        target = self._rule_row(rows, rule_id)
        target["status"] = "disabled"
        target["confirmed_by"] = actor or target.get("confirmed_by", "")
        self.store.write("rules", rows)
        return target

    def edit_rule(self, rule_id: str, changes: dict, actor: str = "", reason: str = "") -> dict:
        if not actor or not reason:
            raise ContractError("REASON_REQUIRED", "editing a rule requires actor and reason", "reason")
        rows = self.store.read("rules")
        old = self._rule_row(rows, rule_id)
        if old.get("status") in ("superseded", "disabled"):
            raise ContractError("RULE_INVALID", f"rule {rule_id} is {old['status']}; edit the current version",
                                "status")
        new = dict(old)
        for k in ("value", "unit", "scope_type", "supplier", "coo", "brand", "sku", "container", "mix_rule",
                  "effective_from", "effective_to"):
            if k in changes and changes[k] is not None:
                new[k] = str(changes[k]).strip() if k in ("supplier", "coo", "brand", "sku", "container",
                                                          "mix_rule", "unit", "scope_type") else changes[k]
        try:
            new["value"] = float(new["value"])
        except (TypeError, ValueError):
            raise ContractError("RULE_INVALID", "rule value must be a number", "value")
        for k in ("effective_from", "effective_to"):
            if str(new.get(k) or "").strip() and _eff_week(new.get(k)) is None:
                raise ContractError("RULE_INVALID", f"{k} must be a week 1..52 or an ISO date", k)
        try:
            rec = RuleRecord(
                rule_id=new["rule_id"], rule_type=new["rule_type"], scope_type=new["scope_type"],
                value=new["value"], unit=new.get("unit") or "", supplier=new.get("supplier") or "",
                coo=new.get("coo") or "", brand=new.get("brand") or "", sku=new.get("sku") or "",
                container=new.get("container") or "", mix_rule=new.get("mix_rule") or "",
                effective_from=str(new.get("effective_from") or ""), effective_to=str(new.get("effective_to") or ""),
                status="confirmed")
            validate_rule(rec)
        except ContractError:
            raise
        except (TypeError, ValueError) as exc:
            raise ContractError("RULE_INVALID", f"rule is invalid: {exc}", "value")
        ids = {r["rule_id"] for r in rows}
        base = old["rule_id"].split("-v")[0]
        n = 2
        while f"{base}-v{n}" in ids:
            n += 1
        new["rule_id"] = f"{base}-v{n}"
        new["version"] = str(n)
        new["supersedes"] = old["rule_id"]
        new["status"] = "confirmed"
        new["confirmed_by"] = actor
        new["note"] = f"edited from {old['rule_id']}: {reason}"[:500]
        old["status"] = "superseded"
        old["note"] = ((old.get("note") or "") + f" | superseded by {new['rule_id']}").strip(" |")[:500]
        self.store.write("rules", rows + [new])
        return new

    # ------------------------------------------------------------ master overrides
    def active_master_overrides(self) -> dict:
        out = {}
        for r in self.store.read("sku_overrides"):
            if str(r.get("active", "0")) == "1":
                out[r.get("sku", "")] = r
        return out

    def list_master_overrides(self) -> list[dict]:
        return [r for r in self.store.read("sku_overrides") if str(r.get("active", "0")) == "1"]

    def save_master_override(self, sku: str, payload: dict, actor: str = "", reason: str = "") -> dict:
        if sku not in {m["sku"] for m in self.store.read("sku_master")}:
            raise ContractError("SKU_NOT_FOUND", f"unknown SKU {sku}", "sku")
        if not actor or not reason:
            raise ContractError("REASON_REQUIRED", "master override requires actor and reason", "reason")
        row = {"override_id": "", "sku": sku, "lead_days": "", "case_pack": "", "supplier": "", "coo": "",
               "brand": "", "delisted": "", "reason": reason, "actor": actor, "created_at": now_iso(),
               "active": "1"}
        for field in ("lead_days", "case_pack"):
            v = payload.get(field)
            if v in ("", None):
                continue
            try:
                fv = float(v)
            except (TypeError, ValueError):
                raise ContractError("MASTER_OVERRIDE_INVALID", f"{field} must be a number", field)
            if fv <= 0:
                raise ContractError("MASTER_OVERRIDE_INVALID", f"{field} must be positive", field)
            row[field] = fv
        for field in ("supplier", "coo", "brand"):
            v = str(payload.get(field) or "").strip()
            if v:
                row[field] = v
        if "delisted" in payload:
            row["delisted"] = "1" if str(payload.get("delisted")).strip().lower() in ("1", "true", "yes", "on") else ""
        if not any(row[f] not in ("", None) for f in MASTER_OVERRIDE_FIELDS):
            raise ContractError("MASTER_OVERRIDE_INVALID", "at least one field must be set", "payload")
        rows = self.store.read("sku_overrides")
        for r in rows:
            if r.get("sku") == sku and str(r.get("active")) == "1":
                r["active"] = "0"
        row["override_id"] = f"MO-{sku}-{len(rows) + 1}"
        self.store.write("sku_overrides", rows + [row])
        return row

    def remove_master_override(self, sku: str, actor: str = "", reason: str = "") -> dict:
        if not actor or not reason:
            raise ContractError("REASON_REQUIRED", "removing a master override requires actor and reason", "reason")
        rows = self.store.read("sku_overrides")
        removed = 0
        for r in rows:
            if r.get("sku") == sku and str(r.get("active")) == "1":
                r["active"] = "0"
                removed += 1
        if removed:
            self.store.write("sku_overrides", rows)
        return {"sku": sku, "removed": removed, "actor": actor, "reason": reason}

    def _effective_master(self) -> list[dict]:
        master = [dict(m) for m in self.store.read("sku_master")]
        overrides = self.active_master_overrides()
        for m in master:
            o = overrides.get(m["sku"])
            if not o:
                continue
            for field in ("lead_days", "case_pack", "supplier", "coo", "brand"):
                if o.get(field) not in ("", None):
                    m[field] = o[field]
            if str(o.get("delisted", "")) == "1":
                m["delisted"] = "1"
            m["master_override"] = "1"
        return master

    # ------------------------------------------------------------ container specs
    def container_specs(self) -> dict:
        return read_json(os.path.join(self.data_dir, "container_specs.json"), {}) or {}

    def set_container_specs(self, specs: dict) -> dict:
        validate_container_specs(specs)
        write_json(os.path.join(self.data_dir, "container_specs.json"), specs)
        return specs

    def import_container_specs(self, path: str) -> dict:
        """Load pallet / container / carton specs from a JSON file inside an allowed source folder."""
        raw = clean_path_text(path)
        if not raw:
            raise ContractError("PATH_REQUIRED", "a JSON spec file path is required", "path")
        p = os.path.abspath(raw)
        real = os.path.realpath(p)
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
            raise ContractError("SOURCE_NOT_ALLOWED", "path is outside the allowed source folders", "path",
                                {"source_dirs": self.source_dirs, "suggested_dir": os.path.dirname(p)})
        if not p.lower().endswith(".json"):
            raise ContractError("UNSUPPORTED_FILE", "container specs must be a .json file", "path")
        if not os.path.exists(p):
            raise ContractError("FILE_NOT_FOUND", f"source not found: {p}", "path")
        data = read_json(p, None)
        if not isinstance(data, dict):
            raise ContractError("SPECS_INVALID", "container specs file must contain a JSON object", "specs")
        return self.set_container_specs(data)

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
                    out.setdefault(r["sku"], {})[int(r["week"])] = {
                        "value": float(r["value"]), "reason": r.get("reason", ""),
                        "override_id": r.get("override_id", "")}
                except (TypeError, ValueError, KeyError):
                    continue
        return out

    def _review_recs(self, master=None) -> dict:
        """Recommended review cycle per supplier x COO group, from the same forecast a plan would use."""
        master = master if master is not None else self._effective_master()
        model = self.active_model()
        pol = self.active_policy()
        forecasts = forecast_mod.planning_forecast(self._panel(), model["kind"], model.get("params") or {},
                                                  brand_of=self._brand_of())
        return replenish.recommend_review_cycles(master, forecasts, pol["params"])

    def review_cycles(self) -> dict:
        self._require_data()
        pol = self.active_policy()
        return {"recommendations": list(self._review_recs().values()), "policy_version": pol["version"],
                "basis": "supplier x COO group weekly demand level: sum over the group's SKUs of the mean "
                         "AI forecast over weeks 1..52; thresholds and cycles are policy parameters"}

    def create_plan(self, actor: str = "") -> dict:
        self._require_data()
        master = self._effective_master()
        settings = self.sku_state.all_settings()
        model = self.active_model()
        pol = self.active_policy()
        panel = self._panel()
        forecasts = forecast_mod.planning_forecast(panel, model["kind"], model.get("params") or {},
                                                  brand_of=self._brand_of())
        overrides = self._overrides()
        rules = self._rules()
        events = self.store.read("inventory_events")
        specs = self.container_specs()
        lines = replenish.compute_plan(master, settings, forecasts, overrides, rules, pol["params"], events,
                                       specs=specs)
        run_id = "RUN-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        wm = self.store.watermark()
        run_row = {"run_id": run_id, "created_at": now_iso(), "decision_week": 1,
                   "model_version": model["version"], "policy_version": pol["version"], "watermark": wm,
                   "status": "building", "note": f"lines={len(lines)}", "actor": actor or "",
                   "rules_hash": self.store.table_hashes().get("rules", ""), "completed_at": "",
                   "engine_version": CONSTANT.get("engine_version", "")}
        self.store.append("runs", [run_row], key="run_id")
        try:
            flat_rows, snap_rows = [], []
            band = float(pol["params"].get("band", 0.2))
            for line in lines:
                line["run_id"] = run_id
                row = {}
                for col in TABLES["plan_lines"]:
                    v = line.get(col)
                    if isinstance(v, (dict, list)):
                        v = json.dumps(v, ensure_ascii=False)
                    row[col] = "" if v is None else v
                flat_rows.append(row)
                meta = line.get("override_meta") or {}
                ai_map = line.get("forecast_ai") or {}
                src_map = line.get("forecast_ai_source") or {}
                for wk in range(1, 53):
                    ai_v = ai_map.get(str(wk))
                    final_v = line["forecast"].get(str(wk))
                    m = meta.get(str(wk)) or {}
                    snap_rows.append({
                        "run_id": run_id, "sku": line["sku"], "week": wk,
                        "ai_forecast": "" if ai_v is None else ai_v,
                        "ai_source": src_map.get(str(wk), ""),
                        "override_value": "" if m.get("value") is None else m.get("value"),
                        "override_reason": m.get("reason", ""),
                        "final_forecast": "" if final_v is None else final_v,
                        "band_low": "" if ai_v is None else round(float(ai_v) * (1 - band), 2),
                        "band_high": "" if ai_v is None else round(float(ai_v) * (1 + band), 2),
                    })
            self.store.replace_where("plan_lines", lambda r: r.get("run_id") == run_id, flat_rows)
            self.store.replace_where("forecast_snapshots", lambda r: r.get("run_id") == run_id, snap_rows)
            run_row["status"] = "complete"
            run_row["completed_at"] = now_iso()
            self.store.replace_where("runs", lambda r: r.get("run_id") == run_id, [run_row])
        except Exception:
            run_row["status"] = "failed"
            self.store.replace_where("runs", lambda r: r.get("run_id") == run_id, [run_row])
            raise
        return {"run_id": run_id, "lines": len(lines), "model_version": model["version"],
                "policy_version": pol["version"], "watermark": wm,
                "blocking": sum(1 for l in lines if l["blocking"])}

    def _run_view(self, row: dict) -> dict:
        """Annotate a run row with whether it was produced by the current engine version."""
        out = dict(row)
        out["stale"] = str(row.get("engine_version") or "") != str(CONSTANT.get("engine_version", ""))
        return out

    def latest_run(self) -> dict | None:
        runs = [r for r in self.store.read("runs")
                if r.get("status") not in INCOMPLETE_RUN_STATUSES and r.get("run_id")]
        return self._run_view(runs[-1]) if runs else None

    def list_runs(self) -> list[dict]:
        return [self._run_view(r) for r in reversed(self.store.read("runs"))]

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
        line["rule_ids"] = _parse_json(r.get("rule_ids"), [])
        if full:
            line["ledger"] = _parse_json(r.get("ledger"), [])
            line["forecast"] = _parse_json(r.get("forecast"), {})
            line["forecast_ai"] = _parse_json(r.get("forecast_ai"), {})
            line["forecast_ai_source"] = _parse_json(r.get("forecast_ai_source"), {})
            line["override_meta"] = _parse_json(r.get("override_meta"), {})
        else:
            line["ledger"] = []
            line["forecast"] = {}
            line["forecast_ai"] = {}
            line["forecast_ai_source"] = {}
            line["override_meta"] = {}
        for key in ("clipped", "blocking", "group_topup_cases"):
            line[key] = int(float(r.get(key) or 0))
        for key in ("lead_weeks", "review_weeks", "safety_weeks", "horizon_weeks", "decision_week",
                    "window_start", "window_end", "cases", "final_cases", "order_week"):
            line[key] = int(float(r.get(key) or 0))
        for key in ("first_empty_week", "first_shortage_week", "first_need_week", "band_first_shortage_week"):
            v = r.get(key)
            line[key] = None if v in ("", None) else int(float(v))
        for key in ("forecast_total", "stock", "reserved", "available", "timely_inbound", "raw_indent",
                    "final_units", "exposure_total", "band_high_total", "group_value", "safety_ai",
                    "cost_total", "wac"):
            line[key] = to_float(r.get(key))
        return line

    def _latest_approval(self, run_id: str) -> dict[str, dict]:
        out = {}
        for r in self.store.read("approvals"):
            if r.get("run_id") != run_id:
                continue
            row = dict(r)
            for key in ("approved_cases", "ai_cases", "approved_order_week"):
                if row.get(key) not in ("", None):
                    try:
                        row[key] = int(float(row[key]))
                    except (TypeError, ValueError):
                        row[key] = None
                else:
                    row[key] = None
            try:
                seq = int(float(row.get("seq") or 0))
            except (TypeError, ValueError):
                seq = 0
            cur = out.get(r["sku"])
            if cur is None or seq >= cur.get("_seq", -1):
                row["_seq"] = seq
                out[r["sku"]] = row
        for row in out.values():
            row.pop("_seq", None)
        return out

    def list_skus(self, q: str = "", status: str = "", run_id: str | None = None) -> dict:
        master = self.store.read("sku_master")
        if run_id:
            run_id = self._run_id(run_id)
        else:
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
                "alerts": list(dict.fromkeys(a["code"] for a in alerts)),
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
        effective = next((x for x in self._effective_master() if x["sku"] == sku), m)
        # rules that currently apply to this SKU: active only, matched against the override-applied
        # master (so a supplier/COO override is reflected), including global-scope rules
        applicable = [r for r in rules if r.get("status") not in ("superseded", "disabled") and (
            (r.get("scope_type") == "sku" and r.get("sku") == sku)
            or (r.get("scope_type") == "brand" and r.get("brand") and r.get("brand") == effective.get("brand"))
            or (r.get("scope_type") == "supplier" and r.get("supplier") == effective.get("supplier"))
            or (r.get("scope_type") == "supplier_coo" and r.get("supplier") == effective.get("supplier")
                and (not r.get("coo") or str(r.get("coo")).lower() == str(effective.get("coo", "")).lower()))
            or r.get("scope_type") == "global"
        )]
        model = self.active_model()
        pol = self.active_policy()
        approval_history = [r for r in self.store.read("approvals")
                            if r.get("run_id") == run_id and r.get("sku") == sku]
        return {"sku": sku, "master": m, "master_effective": effective,
                "master_override": self.active_master_overrides().get(sku),
                "settings": settings, "line": line, "approval": approval,
                "approval_history": approval_history,
                "run_id": run_id, "rules": applicable, "events": self.sku_state.list_events(sku),
                "history": {str(w): rec for w, rec in (self._panel().get(sku) or {}).items()},
                "model": model, "policy": pol,
                "review_cycle": self._review_recs().get(f"{effective.get('supplier', '')}|{effective.get('coo', '')}"),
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
        # the AI value being replaced is resolved server-side from the latest run (never trusted from the client)
        replaced_ai = ""
        last = self.latest_run()
        if last:
            line = self._lines(last["run_id"], full=True).get(sku)
            if line and line.get("forecast_ai"):
                replaced_ai = line["forecast_ai"].get(str(week), "")
        for r in rows:
            if r.get("sku") == sku and str(r.get("week")) == str(week) and str(r.get("active", "1")) in ("1", "True", "true"):
                r["active"] = "0"
        row = {"override_id": f"OV-{sku}-{week}-{len(rows) + 1}", "sku": sku, "week": week,
               "value": value, "reason": reason, "actor": actor, "created_at": now_iso(),
               "active": "1", "replaced_ai": replaced_ai, "clear_reason": "", "cleared_by": "", "cleared_at": ""}
        self.store.write("overrides", rows + [row])
        return row

    def clear_override(self, override_id: str, actor: str = "", reason: str = "") -> dict:
        if not str(reason or "").strip() or not str(actor or "").strip():
            raise ContractError("REASON_REQUIRED", "clearing an override requires actor and reason", "reason")
        rows = self.store.read("overrides")
        target = next((r for r in rows if r.get("override_id") == override_id), None)
        if not target:
            raise ContractError("OVERRIDE_NOT_FOUND", f"unknown override {override_id}", "override_id")
        if str(target.get("active", "1")) not in ("1", "True", "true"):
            raise ContractError("OVERRIDE_INVALID", "override is already inactive", "override_id")
        target["active"] = "0"
        target["clear_reason"] = reason
        target["cleared_by"] = actor
        target["cleared_at"] = now_iso()
        self.store.write("overrides", rows)
        return target

    # ------------------------------------------------------------ what-if
    def _run_policy(self, run_id: str) -> tuple[str, dict]:
        """Policy version + params the run was calculated with (falls back to the active policy)."""
        row = next((r for r in self.store.read("runs") if r.get("run_id") == run_id), None)
        version = (row or {}).get("policy_version") or ""
        if version:
            try:
                return self._policy_params(version)
            except ContractError:
                pass
        pol = self.active_policy()
        return pol["version"], pol["params"]

    def what_if(self, run_id: str, sku: str, changes: dict) -> dict:
        run_id = self._run_id(run_id)
        master = {m["sku"]: m for m in self._effective_master()}
        if sku not in master:
            raise ContractError("SKU_NOT_FOUND", f"unknown SKU {sku}", "sku")
        lines = self._lines(run_id)
        if sku not in lines:
            raise ContractError("SKU_NOT_FOUND", f"SKU {sku} not in run {run_id}", "sku")
        line = lines[sku]
        settings = self.sku_state.get_settings(sku)
        # baseline = the run's final (override-applied) forecast, so an unchanged what-if gives delta 0
        base_forecast = {int(w): {"ai": v, "source": "run"} for w, v in (line.get("forecast") or {}).items()}
        if not base_forecast:
            base_forecast = {int(w): {"ai": v, "source": "run"} for w, v in (line.get("forecast_ai") or {}).items()}
        pol_version, pol_params = self._run_policy(run_id)
        group_members = [s for s, l in lines.items() if l["group_key"] == line["group_key"] and s != sku]
        changes = dict(changes or {})
        changes["_group_members"] = group_members
        res = policy_mod.what_if(line, master[sku], settings, base_forecast, self._rules(), pol_params,
                                 self.store.read("inventory_events"), changes, specs=self.container_specs())
        res["run_id"] = run_id
        res["policy_version"] = pol_version
        return res

    def bulk_stock(self, rows, actor: str = "", reason: str = "") -> dict:
        """Set opening stock for many SKUs in one write.

        ``rows`` is a list of {sku, stock, reserved?, wac?, source?} or CSV/TSV text with one row per
        line (``sku,stock[,reserved[,wac]]``, optional header). Entering stock confirms it.
        """
        if isinstance(rows, str):
            parsed = []
            for i, line in enumerate(rows.splitlines()):
                if not line.strip():
                    continue
                parts = [p.strip() for p in line.replace("\t", ",").replace(";", ",").split(",")]
                if i == 0 and parts and parts[0].lower() == "sku":
                    continue
                if not parts or not parts[0]:
                    continue
                rec = {"sku": parts[0], "stock": parts[1] if len(parts) > 1 else ""}
                if len(parts) > 2:
                    rec["reserved"] = parts[2]
                if len(parts) > 3:
                    rec["wac"] = parts[3]
                parsed.append(rec)
            rows = parsed
        if not isinstance(rows, list) or not rows:
            raise ContractError("STOCK_INVALID", "rows must be a non-empty list of {sku, stock}", "rows")
        return self.sku_state.bulk_update_stock(rows, actor, reason)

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
        approved_supplier = str(payload.get("approved_supplier") or "").strip() or line.get("supplier", "")
        approved_order_week = payload.get("approved_order_week")
        if approved_order_week in ("", None):
            approved_order_week = int(line["order_week"])
        else:
            try:
                approved_order_week = int(approved_order_week)
            except (TypeError, ValueError):
                raise ContractError("APPROVAL_INVALID", "approved_order_week must be an integer", "approved_order_week")
            if not 1 <= approved_order_week <= 52:
                raise ContractError("APPROVAL_INVALID", "approved_order_week must be 1..52", "approved_order_week")
        deviation = (approved_cases != ai_cases or approved_supplier != line.get("supplier", "")
                     or approved_order_week != int(line["order_week"]))
        if status == "Rejected" and not reason:
            raise ContractError("REASON_REQUIRED", "rejecting a SKU requires a reason", "reason")
        if deviation and not reason:
            raise ContractError("REASON_REQUIRED",
                                "changing quantity, supplier or order week requires a reason", "reason")
        if status == "Approved" and line["blocking"]:
            blocking = [a for a in line["alerts"] if a.get("blocking")]
            raise ContractError("ALERT_BLOCKING",
                                "cannot approve with blocking alerts: " + "; ".join(a["code"] for a in blocking),
                                "status", {"alerts": blocking})
        run = next(r for r in self.store.read("runs") if r["run_id"] == run_id)
        existing = self.store.read("approvals")
        seq = max([int(float(r.get("seq") or 0)) for r in existing] + [0]) + 1
        approval = {
            "approval_id": f"AP-{run_id}-{sku}-{seq}",
            "run_id": run_id, "sku": sku, "status": status, "approved_cases": approved_cases,
            "reason": reason, "actor": actor, "created_at": now_iso(),
            "model_version": run["model_version"], "policy_version": run["policy_version"],
            "ai_cases": ai_cases, "approved_supplier": approved_supplier,
            "approved_order_week": approved_order_week, "seq": seq,
        }
        # append-only: every decision is kept, the highest seq wins when reading
        self.store.append("approvals", [approval], key="approval_id")
        affected = []
        if deviation and status == "Approved":
            affected = self._mark_group_affected(run_id, lines, sku, approved_cases, actor)
        result = dict(approval)
        result["affected"] = affected
        return result

    def _mark_group_affected(self, run_id, lines, sku, approved_cases, actor):
        line = lines[sku]
        approvals = self._latest_approval(run_id)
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
        container_type = self.active_policy()["params"].get("container_type", "20ft")
        week = int(line["decision_week"])
        for e in entries:
            l = lines[e["sku"]]
            cbm_rule = rules.get("cbm_per_case", sku=e["sku"], supplier=e["supplier"], coo=e["coo"],
                                 brand=l["brand"], week=week)
            wpc_rule = rules.get("weight_per_case", sku=e["sku"], supplier=e["supplier"], coo=e["coo"],
                                 brand=l["brand"], week=week)
            cpp_rule = rules.get("cases_per_pallet", sku=e["sku"], supplier=e["supplier"], coo=e["coo"],
                                 brand=l["brand"], week=week)
            mcc_rule = rules.get("max_cases_per_container", sku=e["sku"], supplier=e["supplier"], coo=e["coo"],
                                 brand=l["brand"], container=container_type, week=week)
            e["cbm_per_case"] = cbm_rule.value if cbm_rule else None
            e["weight_per_case"] = wpc_rule.value if wpc_rule else None
            e["cases_per_pallet"] = cpp_rule.value if cpp_rule else None
            e["max_cases_per_container"] = mcc_rule.value if mcc_rule else None
        new_plan = replenish.plan_group(entries, rules, container_type, self.container_specs(), week=week)
        old_plan = line["container_plan"] if isinstance(line["container_plan"], dict) else {}
        changed = (new_plan["containers"] != old_plan.get("containers")
                   or new_plan["total_cases"] != old_plan.get("total_cases")
                   or new_plan.get("fill_rate") != old_plan.get("fill_rate"))
        affected = []
        if changed:
            existing = self.store.read("approvals")
            seq = max([int(float(r.get("seq") or 0)) for r in existing] + [0])
            for s, l in lines.items():
                if s == sku or l["group_key"] != line["group_key"]:
                    continue
                a = approvals.get(s)
                if a and a["status"] == "Approved":
                    seq += 1
                    updated = dict(a)
                    updated.pop("_seq", None)
                    updated["approval_id"] = f"AP-{run_id}-{s}-{seq}"
                    updated["status"] = "Needs review"
                    updated["reason"] = (f"shared container plan changed after {sku} was approved "
                                         f"({old_plan.get('containers')} -> {new_plan['containers']} containers)")
                    updated["actor"] = actor
                    updated["created_at"] = now_iso()
                    updated["seq"] = seq
                    existing.append(updated)
                    affected.append(s)
            if affected:
                self.store.write("approvals", existing)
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
            w.writerow(["run_id", "sku", "week", "ai_forecast", "override_value", "override_reason",
                        "final_forecast", "band_low", "band_high", "model_version", "policy_version", "watermark"])
            snaps = [r for r in self.store.read("forecast_snapshots") if r.get("run_id") == run_id]
            if snaps:
                for r in sorted(snaps, key=lambda x: (x["sku"], int(float(x["week"])))):
                    w.writerow([run_id, r["sku"], f"{int(float(r['week'])):02d}", r.get("ai_forecast", ""),
                                r.get("override_value", ""), r.get("override_reason", ""),
                                r.get("final_forecast", ""), r.get("band_low", ""), r.get("band_high", ""),
                                run["model_version"], run["policy_version"], run["watermark"]])
            else:
                band = float(self.active_policy()["params"].get("band", 0.2))
                for sku, line in lines.items():
                    meta = line.get("override_meta") or {}
                    for wk in range(1, 53):
                        ai_v = (line.get("forecast_ai") or {}).get(str(wk), "")
                        final_v = line["forecast"].get(str(wk), "")
                        m = meta.get(str(wk)) or {}
                        try:
                            fv = float(ai_v)
                            lo, hi = round(fv * (1 - band), 2), round(fv * (1 + band), 2)
                        except (TypeError, ValueError):
                            lo = hi = ""
                        w.writerow([run_id, sku, f"{wk:02d}", ai_v, m.get("value", ""), m.get("reason", ""),
                                    final_v, lo, hi, run["model_version"], run["policy_version"], run["watermark"]])
        elif kind == "final":
            w.writerow(["run_id", "sku", "supplier", "coo", "brand", "status", "ai_cases", "approved_cases",
                        "final_cases", "final_units", "order_week", "approved_order_week", "approved_supplier",
                        "horizon_weeks", "lead_weeks", "review_weeks", "safety_weeks", "first_shortage_week",
                        "alerts", "blocking", "reason", "actor", "approved_at", "model_version",
                        "policy_version", "watermark", "group_key", "containers", "container_plan",
                        "cost_total", "wac", "band", "rule_ids", "computed_at"])
            for sku, line in lines.items():
                a = approvals.get(sku)
                if not a or a.get("status") != "Approved":
                    continue  # final order set = approved SKUs only
                final_cases = int(float(a["approved_cases"])) if a.get("approved_cases") not in ("", None) \
                    else int(line["cases"])
                pack = to_float(line.get("case_pack"), 0)
                plan = line["container_plan"] if isinstance(line["container_plan"], dict) else {}
                w.writerow([run_id, sku, line["supplier"], line["coo"], line["brand"], "Approved", line["cases"],
                            a["approved_cases"], final_cases, final_cases * pack,
                            line["order_week"], a.get("approved_order_week", ""), a.get("approved_supplier", ""),
                            line["horizon_weeks"], line["lead_weeks"], line["review_weeks"],
                            line["safety_weeks"], line["first_shortage_week"],
                            ";".join(x["code"] for x in line["alerts"]), line["blocking"],
                            a["reason"], a["actor"], a["created_at"],
                            run["model_version"], run["policy_version"], run["watermark"],
                            line["group_key"], plan.get("containers", ""),
                            json.dumps(plan, ensure_ascii=False), line.get("cost_total", ""),
                            line.get("wac", ""), line.get("band", ""),
                            ";".join(line.get("rule_ids") or []), line.get("created_at", "")])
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

    def _panel_for(self, dataset: str = "all", sku: str = "") -> dict:
        ds = str(dataset or "all").strip() or "all"
        name = str(sku or "").strip()
        if ds.lower() == "all" and not name:
            return self._panel()
        rows = self._sales_rows(ds, name)
        if not rows:
            raise ContractError("EVAL_DATASET_EMPTY", "no sales rows match this dataset / SKU", "dataset",
                                {"dataset": ds, "sku": name})
        return forecast_mod.build_panel(rows)

    def _brand_of(self) -> dict:
        return {m["sku"]: str(m.get("brand", "")) for m in self.store.read("sku_master")}

    def _next_eval_id(self) -> str:
        rows = self.store.read("evaluations")
        n = len(rows) + 1
        ids = {r.get("eval_id") for r in rows}
        while f"EV-{n:04d}" in ids:
            n += 1
        return f"EV-{n:04d}"

    def _store_evaluation(self, kind: str, dataset: str, config: dict, result: dict, actor: str = "") -> dict:
        eval_id = self._next_eval_id()
        row = {"eval_id": eval_id, "kind": kind, "created_at": now_iso(), "actor": actor or "",
               "dataset": dataset or "all", "config": json.dumps(config, ensure_ascii=False, default=str),
               "watermark": self.store.watermark(), "result_hash": str(result.get("result_hash", "")),
               "result": json.dumps(result, ensure_ascii=False, default=str)}
        self.store.append("evaluations", [row], key="eval_id")
        return row

    def list_evaluations(self, kind: str = "") -> list[dict]:
        out = []
        for r in self.store.read("evaluations"):
            if kind and r.get("kind") != kind:
                continue
            res = _parse_json(r.get("result"), {})
            summary = {}
            if isinstance(res, dict):
                if "leaderboard" in res:
                    summary = {"leaderboard": res["leaderboard"], "reference": res.get("reference"),
                               "reference_label": res.get("reference_label")}
                elif "candidate" in res and "active" in res:
                    summary = {"candidate": res["candidate"].get("leaderboard", [{}])[0] if res["candidate"].get("leaderboard") else {},
                               "active": res["active"].get("leaderboard", [{}])[0] if res["active"].get("leaderboard") else {}}
                elif "walk_forward" in res:
                    wf = res["walk_forward"]
                    summary = {"models": {k: v.get("pooled") for k, v in wf.get("models", {}).items()}}
            out.append({"eval_id": r.get("eval_id"), "kind": r.get("kind"), "created_at": r.get("created_at"),
                        "actor": r.get("actor"), "dataset": r.get("dataset"), "watermark": r.get("watermark"),
                        "result_hash": r.get("result_hash"), "config": _parse_json(r.get("config"), {}),
                        "summary": summary})
        return list(reversed(out))

    def get_evaluation(self, eval_id: str) -> dict:
        row = next((r for r in self.store.read("evaluations") if r.get("eval_id") == eval_id), None)
        if not row:
            raise ContractError("EVALUATION_NOT_FOUND", f"unknown evaluation {eval_id}", "eval_id")
        out = dict(row)
        out["config"] = _parse_json(row.get("config"), {})
        out["result"] = _parse_json(row.get("result"), {})
        return out

    def evaluate_forecast(self, dataset: str = "all", sku: str = "", split: dict | None = None,
                          actor: str = "") -> dict:
        self._require_data()
        ds = str(dataset or "all").strip() or "all"
        sku_name = str(sku or "").strip()
        panel = self._panel_for(ds, sku_name)
        wm = self.store.watermark()
        pol = self.active_policy()
        model = self.active_model()
        band = float(pol["params"].get("band", 0.2))
        target = float(pol["params"].get("service_target", 0.95))
        min_samples = int(pol["params"].get("min_calibration_samples", 30))
        cache_key = ("wf", wm, band, target, min_samples, ds, sku_name.lower(),
                     json.dumps(split or {}, sort_keys=True), model["version"], model["kind"])
        if cache_key not in self._eval_cache:
            brand_of = self._brand_of()
            wf = forecast_mod.walk_forward(panel, band=band, folds=split, model_params=model["params"],
                                           brand_of=brand_of, target=target, min_samples=min_samples)
            if not wf.get("folds"):
                raise ContractError("EVALUATION_INVALID",
                                    "no valid walk-forward folds for this split (need at least one validation "
                                    "window inside weeks 1..52)", "split")
            kind = model["kind"]
            if kind in wf["models"]:
                cal = dict(wf["models"][kind]["calibration"], model=kind)
            else:  # candidate unavailable: the calibration falls back to MA4 residuals, reported as such
                cal = dict(wf["models"]["ma4"]["calibration"], model="ma4")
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
        result["split"] = split or {}
        result["active_model"] = {"version": model["version"], "kind": model["kind"]}
        result["result_hash"] = forecast_mod_result_hash(result)
        config = {"dataset": ds, "sku": sku_name, "split": split or {}, "band": band,
                  "model_version": model["version"], "policy_version": pol["version"]}
        ev = self._store_evaluation("forecast_accuracy", ds, config, result, actor)
        result["eval_id"] = ev["eval_id"]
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

    def _policy_params(self, version: str = "") -> tuple[str, dict]:
        if version:
            target = next((r for r in self.store.read("policy_versions") if r["version"] == version), None)
            if not target:
                raise ContractError("POLICY_NOT_FOUND", f"unknown policy {version}", "version")
            return version, validate_policy_params(_parse_json(target.get("params"), {}))
        pol = self.active_policy()
        return pol["version"], pol["params"]

    def _activate_policy(self, version: str) -> dict:
        rows = self.store.read("policy_versions")
        target = next((r for r in rows if r["version"] == version), None)
        if not target:
            raise ContractError("POLICY_NOT_FOUND", f"unknown policy {version}", "version")
        params = validate_policy_params(_parse_json(target.get("params"), {}))
        for r in rows:
            r["status"] = "active" if r["version"] == version else "retired"
        self.store.write("policy_versions", rows)
        return {"version": version, "status": "active", "params": params}

    def policy_gates(self, version: str) -> dict:
        """Publish gate for a policy: a comparison record with zero hard violations."""
        rows = [r for r in self.store.read("evaluations") if r.get("kind") == "policy_compare"]
        match = None
        for r in reversed(rows):
            res = _parse_json(r.get("result"), {})
            if isinstance(res, dict) and res.get("candidate_version") == version:
                match = res
                break
        gates = []
        if match is None:
            gates.append({"id": "comparison_record", "label": "Comparison record with the active policy exists",
                          "ok": False, "detail": "run Compare to active first"})
            gates.append({"id": "no_hard_violation", "label": "No hard violation in any fold", "ok": False,
                          "detail": "no comparison record"})
        else:
            cand = match.get("candidate", {}).get("leaderboard", [{}])
            cand_row = cand[0] if cand else {}
            hv = int(cand_row.get("service", {}).get("hard_violations") or 0)
            gates.append({"id": "comparison_record", "label": "Comparison record with the active policy exists",
                          "ok": True, "detail": f"evaluation {match.get('eval_id', '')}"})
            gates.append({"id": "no_hard_violation", "label": "No hard violation in any fold", "ok": hv == 0,
                          "detail": f"{hv} hard-violating SKU-folds"})
        return {"version": version, "gates": gates, "ok": all(g["ok"] for g in gates)}

    def publish_policy(self, version: str, actor: str = "") -> dict:
        gates = self.policy_gates(version)
        if not gates["ok"]:
            raise ContractError("PUBLISH_BLOCKED",
                                "publish blocked: " + "; ".join(g["label"] for g in gates["gates"] if not g["ok"]),
                                "version", {"gates": gates["gates"]})
        out = self._activate_policy(version)
        out["actor"] = actor
        out["gates"] = gates["gates"]
        return out

    def rollback_policy(self, version: str, actor: str = "") -> dict:
        out = self._activate_policy(version)
        out["actor"] = actor
        return out

    # ------------------------------------------------------------ models
    def _model_row(self, version: str) -> dict:
        row = next((r for r in self.store.read("model_versions") if r["version"] == version), None)
        if not row:
            raise ContractError("MODEL_NOT_FOUND", f"unknown model {version}", "version")
        return row

    def register_model(self, payload: dict) -> dict:
        kind = str(payload.get("kind") or "").strip().lower()
        if kind not in ("ma4", "lightgbm"):
            raise ContractError("EVALUATION_INVALID", "model kind must be ma4 or lightgbm", "kind")
        name = str(payload.get("name") or "").strip() or f"{kind} candidate"
        rows = self.store.read("model_versions")
        ids = {r["version"] for r in rows}
        n = 1
        while f"M{n}" in ids:
            n += 1
        params = payload.get("params") or {}
        if kind == "lightgbm":
            merged = dict(forecast_mod.LGBM_DEFAULTS)
            merged.update({k: v for k, v in params.items() if k in merged or k == "scope"})
            params = merged
        elif kind == "ma4":
            params = {"window": int(params.get("window", forecast_mod.MA_WINDOW))}
        row = ModelVersion(version=f"M{n}", name=name, kind=kind, status="candidate", params=params,
                           metrics={}, note=str(payload.get("note") or "")).to_dict()
        self.store.append("model_versions", [row], key="version")
        return dict(row, params=params)

    def evaluate_model(self, version: str, dataset: str = "all", actor: str = "", folds=None,
                       h_eval=None) -> dict:
        row = self._model_row(version)
        kind = row.get("kind")
        params = _parse_json(row.get("params"), {})
        if kind == "lightgbm" and not forecast_mod._candidate_available():
            raise ContractError("MODEL_UNAVAILABLE", "lightgbm is not installed; the candidate cannot be evaluated",
                                "version")
        self._require_data()
        panel = self._panel_for(dataset, "")
        pol = self.active_policy()
        band = float(pol["params"].get("band", 0.2))
        target = float(pol["params"].get("service_target", 0.95))
        min_samples = int(pol["params"].get("min_calibration_samples", 30))
        if isinstance(folds, list) and folds and not isinstance(folds[0], (list, tuple)):
            # a plain list of training-end weeks (as sent by the workbench): score the next validation window
            v = int(forecast_mod.VALIDATION_WEEKS)
            folds = [[int(t), int(t) + 1, int(t) + v] for t in folds]
        wf = forecast_mod.walk_forward(panel, band=band, include_candidate=True, folds=folds,
                                       model_params=params, brand_of=self._brand_of(),
                                       target=target, min_samples=min_samples)
        cand = wf["models"].get(kind) or {}
        ma4 = wf["models"].get("ma4") or {}
        pns = wf["models"].get("pns") or {}
        metrics = {
            "evaluated_at": now_iso(), "evaluated_by": actor or "", "dataset": dataset or "all",
            "watermark": self.store.watermark(), "band": band, "kind": kind,
            "pooled": cand.get("pooled"), "folds": cand.get("folds"),
            "top_errors": cand.get("top_errors"),
            "horizon": cand.get("horizon"), "sku_distribution": cand.get("sku_distribution"),
            "by_regime": cand.get("by_regime"), "by_volume_decile": cand.get("by_volume_decile"),
            "calibration": cand.get("calibration"), "baseline_calibration": ma4.get("calibration"),
            "baselines": {"ma4": ma4.get("pooled"), "pns": pns.get("pooled"),
                          "pns_like_for_like": pns.get("like_for_like"),
                          "ma4_horizon": ma4.get("horizon"), "pns_horizon": pns.get("horizon")},
        }
        if cand.get("intervals"):
            metrics["intervals"] = cand["intervals"]
        rows = self.store.read("model_versions")
        for r in rows:
            if r["version"] == version:
                r["metrics"] = json.dumps(metrics, ensure_ascii=False)
        self.store.write("model_versions", rows)
        self._store_evaluation("model_evaluation", dataset or "all",
                               {"model_version": version, "kind": kind, "folds": folds}, metrics, actor)
        return {"version": version, "kind": kind, "metrics": metrics}

    def model_gates(self, version: str) -> dict:
        row = self._model_row(version)
        metrics = _parse_json(row.get("metrics"), {})
        cand = metrics.get("pooled") or {}
        ma4 = (metrics.get("baselines") or {}).get("ma4") or {}
        pns = (metrics.get("baselines") or {}).get("pns") or {}
        bias_tol = float(CONSTANT.get("model_gate_bias_tolerance_pct", 10.0))
        slack = float(CONSTANT.get("model_gate_tolerance_slack_pct", 5.0))
        cand_cal = metrics.get("calibration") or {}
        base_cal = metrics.get("baseline_calibration") or {}

        def _ok(cond):
            return bool(cond)

        gates = []
        evaluated = bool(cand.get("n"))
        gates.append({"id": "evaluated", "label": "Walk-forward evaluation recorded", "ok": evaluated,
                      "detail": f"n={cand.get('n')}" if evaluated else "run Evaluate first"})
        wape = cand.get("wape")
        gates.append({"id": "wape_below_ma4", "label": "Pooled WAPE lower than MA4",
                      "ok": _ok(evaluated and wape is not None and ma4.get("wape") is not None and wape < ma4["wape"]),
                      "detail": f"candidate {wape} vs MA4 {ma4.get('wape')}"})
        gates.append({"id": "improves_pns", "label": "Pooled WAPE lower than PnS benchmark",
                      "ok": _ok(evaluated and wape is not None and pns.get("wape") is not None and wape < pns["wape"]),
                      "detail": f"candidate {wape} vs PnS {pns.get('wape')}"})
        bias = cand.get("bias")
        gates.append({"id": "bias_within_tolerance", "label": f"|Bias| <= {bias_tol:g}%",
                      "ok": _ok(evaluated and bias is not None and abs(bias) <= bias_tol),
                      "detail": f"bias {bias}"})
        # The weekly pooled WAPE is not the quantity the planner orders: the order covers L+R+S weeks,
        # so a candidate must also not be worse than MA4 on the 8-week block-aggregated WAPE.
        cand_h = ((metrics.get("horizon") or {}).get("8") or {}).get("wape")
        base_h = (((metrics.get("baselines") or {}).get("ma4_horizon") or {}).get("8") or {}).get("wape")
        gates.append({"id": "horizon_wape_below_ma4", "label": "8-week horizon WAPE <= MA4",
                      "ok": _ok(evaluated and cand_h is not None and base_h is not None and cand_h <= base_h),
                      "detail": f"candidate {cand_h} vs MA4 {base_h} (WAPE of 8-week forecast sums)"})
        # Coverage is judged against the coverage tolerance (the accuracy tolerance that reaches the
        # service target), never against the policy band b: b is the ordering buffer (safety weeks),
        # not an accuracy measure. The candidate's tolerance must be no wider than MA4's (+ slack).
        # Stored metrics written before the rename carry the old key "suggested_band".
        tol_cand = cand_cal.get("coverage_tolerance", cand_cal.get("suggested_band"))
        tol_base = base_cal.get("coverage_tolerance", base_cal.get("suggested_band"))
        target = cand_cal.get("target") or base_cal.get("target")
        target_txt = f"{float(target):.0%}" if target else "service"
        gates.append({
            "id": "coverage_ok",
            "label": f"Coverage tolerance for the {target_txt} target no wider than MA4's (+{slack:g}%)",
            "ok": _ok(evaluated and tol_cand is not None and tol_base is not None
                      and tol_cand <= tol_base * (1.0 + slack / 100.0) + 1e-9),
            "detail": (f"candidate tolerance={tol_cand} vs MA4 tolerance={tol_base}; coverage at the policy band "
                       f"b={metrics.get('band')} is {cand.get('coverage')}% (descriptive only)")})
        return {"version": version, "gates": gates, "ok": all(g["ok"] for g in gates)}

    def _activate_model(self, version: str) -> dict:
        rows = self.store.read("model_versions")
        target = next((r for r in rows if r["version"] == version), None)
        if not target:
            raise ContractError("MODEL_NOT_FOUND", f"unknown model {version}", "version")
        for r in rows:
            if r["version"] == version:
                r["status"] = "active"
            elif r.get("status") == "active":
                r["status"] = "retired"
        self.store.write("model_versions", rows)
        return {"version": version, "status": "active"}

    def publish_model(self, version: str, actor: str = "") -> dict:
        gates = self.model_gates(version)
        if not gates["ok"]:
            raise ContractError("PUBLISH_BLOCKED",
                                "publish blocked: " + "; ".join(g["label"] for g in gates["gates"] if not g["ok"]),
                                "version", {"gates": gates["gates"]})
        out = self._activate_model(version)
        out["actor"] = actor
        out["gates"] = gates["gates"]
        return out

    def rollback_model(self, version: str, actor: str = "") -> dict:
        out = self._activate_model(version)
        out["actor"] = actor
        return out

    # ------------------------------------------------------------ decision backtest
    def _real_orders_rows(self, batch_id: str = "") -> list[dict]:
        rows = self.store.read("real_orders")
        if batch_id:
            rows = [r for r in rows if r.get("batch_id") == batch_id]
        elif rows:
            last = rows[-1].get("batch_id", "")
            rows = [r for r in rows if r.get("batch_id") == last]
        return rows

    def import_real_orders(self, path: str, actor: str = "") -> dict:
        """Import a historical orders file (sku, week, cases) for the real_orders backtest reference."""
        from 規劃共用工具 import read_workbook
        p = self._check_source_path(path)
        sheets = read_workbook(p)
        parsed, header = [], None
        for _name, rows in sheets:
            for i, row in enumerate(rows):
                cells = [str(c).strip().lower() if c is not None else "" for c in row]
                if any(c in ("sku", "item", "item code") for c in cells) and any("week" in c for c in cells) \
                        and any("case" in c for c in cells):
                    header = (i, cells)
                    break
            if header:
                hi, cells = header
                def find(*names):
                    for idx, c in enumerate(cells):
                        if c in names:
                            return idx
                    return None
                ci = find("sku", "item", "item code")
                wi = find("week")
                qi = find("cases", "case", "order cases", "cases (order)")
                if qi is None:
                    qi = next((idx for idx, c in enumerate(cells) if "case" in c), None)
                if ci is None or wi is None or qi is None:
                    break
                for row in rows[hi + 1:]:
                    if not any(str(c).strip() for c in row if c is not None):
                        continue
                    sku = str(row[ci]).strip() if ci < len(row) and row[ci] is not None else ""
                    if not sku:
                        continue
                    try:
                        week = int(float(row[wi]))
                        cases = float(row[qi])
                    except (TypeError, ValueError, IndexError):
                        continue
                    if not 1 <= week <= 52 or cases < 0:
                        continue
                    parsed.append({"sku": sku, "week": week, "cases": int(round(cases))})
                break
        if not parsed:
            raise ContractError("ORDERS_EMPTY", "no rows with sku / week / cases found in this file", "path")
        sha = sha256_file(p)
        batch_id = f"O-{sha[:8]}"
        rows = [dict(r, batch_id=batch_id) for r in parsed]
        self.store.replace_where("real_orders", lambda r: r.get("batch_id") == batch_id, rows)
        return {"batch_id": batch_id, "path": os.path.abspath(p), "rows": len(rows),
                "skus": len({r["sku"] for r in rows}), "weeks": len({r["week"] for r in rows}),
                "cases": sum(r["cases"] for r in rows), "actor": actor}

    def list_real_orders(self) -> list[dict]:
        rows = self.store.read("real_orders")
        by: dict[str, list[dict]] = {}
        for r in rows:
            by.setdefault(r.get("batch_id", ""), []).append(r)
        return [{"batch_id": b, "rows": len(v), "skus": len({r["sku"] for r in v}),
                 "weeks": len({r["week"] for r in v}), "cases": sum(int(float(r["cases"] or 0)) for r in v)}
                for b, v in by.items()]

    def _real_orders_map(self, batch_id: str = "") -> dict:
        out: dict[tuple[str, int], int] = {}
        for r in self._real_orders_rows(batch_id):
            try:
                key = (r["sku"], int(float(r["week"])))
                out[key] = out.get(key, 0) + int(float(r["cases"] or 0))
            except (TypeError, ValueError, KeyError):
                continue
        return out

    def run_decision_backtest(self, payload: dict) -> dict:
        """Walk-forward stocking backtest (cost -> accuracy -> similarity); stores evaluation + result tables."""
        import 決策回測服務 as backtest_mod
        self._require_data()
        payload = payload or {}
        dataset = payload.get("dataset", "all") or "all"
        sku_filter = str(payload.get("sku") or "").strip()
        panel = self._panel_for(dataset, sku_filter)
        master = self._effective_master()
        if sku_filter:
            master = [m for m in master if m["sku"].lower() == sku_filter.lower()]
            if not master:
                raise ContractError("SKU_NOT_FOUND", f"unknown SKU {sku_filter}", "sku")
        settings = self.sku_state.all_settings()
        rules = self._rules()
        pol_version, params = self._policy_params(payload.get("policy_version") or "")
        model_version = payload.get("model_version") or ""
        if model_version:
            mrow = self._model_row(model_version)
            kind, mparams = mrow.get("kind"), _parse_json(mrow.get("params"), {})
        else:
            am = self.active_model()
            model_version, kind, mparams = am["version"], am["kind"], am["params"]
        reference = payload.get("reference") or "pns_proxy"
        real_orders = None
        if reference == "real_orders":
            real_orders = self._real_orders_map(payload.get("orders_batch") or "")
            if not real_orders:
                raise ContractError("EVALUATION_INVALID", "no imported orders file; import one first", "reference")
        res = backtest_mod.run_backtest(
            panel, master, settings, rules, params, model_kind=kind, model_params=mparams,
            folds=payload.get("folds"), h_eval=payload.get("h_eval"), reference=reference,
            real_orders=real_orders, brand_of=self._brand_of(), specs=self.container_specs())
        for row in res["leaderboard"]:
            row["model_version"] = model_version
            row["policy_version"] = pol_version
        config = dict(res["config"], dataset=dataset, sku=sku_filter, model_version=model_version,
                      policy_version=pol_version)
        result = {"config": config, "config_hash": res["config_hash"], "result_hash": res["result_hash"],
                  "reference": res["reference"], "reference_label": res["reference_label"],
                  "leaderboard": res["leaderboard"], "folds": res["folds"]}
        ev = self._store_evaluation("decision_backtest", dataset, config, result, payload.get("actor", ""))
        eval_id = ev["eval_id"]
        self.store.replace_where("backtest_folds", lambda r: r.get("eval_id") == eval_id,
                                 [{"eval_id": eval_id, "fold": f["fold"], "decision_week": f["decision_week"],
                                   "weeks": json.dumps(f["weeks"]), "metrics": json.dumps(f, ensure_ascii=False)}
                                  for f in res["folds"]])
        self.store.replace_where("backtest_results", lambda r: r.get("eval_id") == eval_id,
                                 [dict(r, eval_id=eval_id) for r in res["results"]])
        self.store.replace_where("backtest_ledger", lambda r: r.get("eval_id") == eval_id,
                                 [dict(r, eval_id=eval_id) for r in res["ledger"]])
        return {"eval_id": eval_id, **result}

    def backtest_ledger(self, eval_id: str, fold: str = "", sku: str = "") -> dict:
        row = next((r for r in self.store.read("evaluations") if r.get("eval_id") == eval_id), None)
        if not row:
            raise ContractError("EVALUATION_NOT_FOUND", f"unknown evaluation {eval_id}", "eval_id")
        rows = [r for r in self.store.read("backtest_ledger") if r.get("eval_id") == eval_id]
        if fold not in ("", None):
            rows = [r for r in rows if str(r.get("fold")) == str(fold)]
        if sku:
            rows = [r for r in rows if str(r.get("sku", "")).lower() == sku.lower()]
        out = []
        for r in rows:
            out.append({"fold": int(float(r["fold"])), "sku": r["sku"], "week": int(float(r["week"])),
                        "opening": to_float(r["opening"]), "arrival": to_float(r["arrival"]),
                        "demand": to_float(r["demand"]), "closing": to_float(r["closing"]),
                        "lost": to_float(r["lost"])})
        return {"eval_id": eval_id, "fold": fold, "sku": sku, "rows": out}

    def compare_policy(self, version: str, dataset: str = "all", actor: str = "", folds=None,
                       h_eval=None) -> dict:
        """Run the decision backtest for a candidate policy and the active policy; store the comparison."""
        active_version = self.active_policy()["version"]
        cand = self.run_decision_backtest({"dataset": dataset, "policy_version": version, "actor": actor,
                                           "folds": folds, "h_eval": h_eval})
        act = self.run_decision_backtest({"dataset": dataset, "policy_version": active_version, "actor": actor,
                                          "folds": folds, "h_eval": h_eval})
        result = {"candidate_version": version, "active_version": active_version,
                  "candidate": {"eval_id": cand["eval_id"], "leaderboard": cand["leaderboard"],
                                "config_hash": cand["config_hash"]},
                  "active": {"eval_id": act["eval_id"], "leaderboard": act["leaderboard"],
                             "config_hash": act["config_hash"]},
                  "result_hash": cand["result_hash"]}
        ev = self._store_evaluation("policy_compare", dataset,
                                    {"policy_version": version, "active_version": active_version},
                                    result, actor)
        return {"eval_id": ev["eval_id"], **result}

    # ------------------------------------------------------------ demand simulations (scenarios)
    def list_scenarios(self) -> list[dict]:
        out = []
        for r in self.store.read("scenarios"):
            out.append(dict(r, config=_parse_json(r.get("config"), {}), scope=_parse_json(r.get("scope"), {})))
        return out

    def save_scenario(self, payload: dict) -> dict:
        payload = payload or {}
        name = str(payload.get("name") or "").strip()
        if not name:
            raise ContractError("SCENARIO_INVALID", "scenario name is required", "name")
        scope = payload.get("scope") or {"type": "sku"}
        if isinstance(scope, str):
            scope = _parse_json(scope, {"type": scope})
        if scope.get("type") not in ("sku", "group", "all"):
            raise ContractError("SCENARIO_INVALID", "scope.type must be sku, group or all", "scope")
        config = payload.get("config") or {}
        if not isinstance(config, dict):
            raise ContractError("SCENARIO_INVALID", "config must be an object", "config")
        rows = self.store.read("scenarios")
        sid = str(payload.get("scenario_id") or "").strip()
        if sid:
            target = next((r for r in rows if r["scenario_id"] == sid), None)
            if not target:
                raise ContractError("SCENARIO_NOT_FOUND", f"unknown scenario {sid}", "scenario_id")
            target.update({"name": name, "scope": json.dumps(scope, ensure_ascii=False),
                           "config": json.dumps(config, ensure_ascii=False), "updated_at": now_iso()})
            row = target
        else:
            ids = {r["scenario_id"] for r in rows}
            n = len(rows) + 1
            while f"SC-{n:03d}" in ids:
                n += 1
            sid = f"SC-{n:03d}"
            row = {"scenario_id": sid, "name": name, "scope": json.dumps(scope, ensure_ascii=False),
                   "config": json.dumps(config, ensure_ascii=False), "created_at": now_iso(),
                   "created_by": payload.get("actor") or "", "updated_at": now_iso()}
            rows.append(row)
        self.store.write("scenarios", rows)
        return dict(row, scope=scope, config=config)

    def delete_scenario(self, scenario_id: str) -> dict:
        rows = self.store.read("scenarios")
        keep = [r for r in rows if r["scenario_id"] != scenario_id]
        if len(keep) == len(rows):
            raise ContractError("SCENARIO_NOT_FOUND", f"unknown scenario {scenario_id}", "scenario_id")
        self.store.write("scenarios", keep)
        return {"deleted": scenario_id}

    def run_scenario(self, scenario_id: str, actor: str = "") -> dict:
        """Run one saved scenario against the baseline run; never changes plan lines, approvals or policy."""
        row = next((r for r in self.store.read("scenarios") if r["scenario_id"] == scenario_id), None)
        if not row:
            raise ContractError("SCENARIO_NOT_FOUND", f"unknown scenario {scenario_id}", "scenario_id")
        scope = _parse_json(row.get("scope"), {"type": "sku"})
        config = _parse_json(row.get("config"), {})
        run_id = self._run_id(config.get("baseline_run") or None)
        lines = self._lines(run_id)
        master = {m["sku"]: m for m in self._effective_master()}
        settings_all = self.sku_state.all_settings()
        rules = self._rules()
        pol_version, run_params = self._run_policy(run_id)
        params = json.loads(json.dumps(run_params))
        for key, val in (config.get("costs") or {}).items():
            if key in params["rates"] and val not in (None, ""):
                params["rates"][key] = float(val)
        events = self.store.read("inventory_events")
        specs = self.container_specs()
        changes = {k: config.get(k) for k in ("demand_multiplier", "week_overrides", "stock", "reserved",
                                              "review_weeks", "safety_min_weeks", "decision_week", "lead_weeks",
                                              "exact_cases") if config.get(k) not in (None, "")}
        if scope.get("type") == "sku":
            targets = [str(scope.get("sku") or "").strip()]
        elif scope.get("type") == "group":
            gk = f"{scope.get('supplier', '')}|{scope.get('coo', '')}"
            targets = [s for s, l in lines.items() if l["group_key"] == gk]
        else:
            targets = sorted(lines.keys())
        total_targets = len(targets)
        truncated = False
        if len(targets) > 300:
            targets = targets[:300]
            truncated = True
        rows, totals = [], {"baseline_cases": 0, "scenario_cases": 0, "delta_cases": 0,
                            "baseline_value": 0.0, "scenario_value": 0.0}
        chart = None
        for sku in targets:
            line = lines.get(sku)
            if not line or sku not in master:
                continue
            base_fc = {int(w): {"ai": v, "source": "run"} for w, v in (line.get("forecast") or {}).items()}
            if not base_fc:
                base_fc = {int(w): {"ai": v, "source": "run"} for w, v in (line.get("forecast_ai") or {}).items()}
            ch = dict(changes)
            if scope.get("type") == "sku":
                ch["_group_members"] = [s for s, l in lines.items()
                                        if l["group_key"] == line["group_key"] and s != sku]
            res = policy_mod.what_if(line, master[sku], settings_all.get(sku, {}), base_fc, rules, params,
                                     events, ch, specs=specs)
            sc = res["scenario"]
            base = res["baseline"]
            plan = sc.get("container_plan") or {}
            rows.append({
                "sku": sku, "supplier": line["supplier"], "coo": line["coo"],
                "baseline_cases": base["cases"], "scenario_cases": sc["cases"],
                "delta_cases": res["delta_cases"],
                "baseline_forecast_total": base["forecast_total"], "scenario_forecast_total": sc["forecast_total"],
                "baseline_safety_weeks": base["safety_weeks"], "scenario_safety_weeks": sc["safety_weeks"],
                "first_shortage_week": sc["first_shortage_week"], "first_empty_week": sc["first_empty_week"],
                "risk_baseline": (res["risk_baseline"] or {}).get("rate"),
                "risk_scenario": (res["risk_scenario"] or {}).get("rate"),
                "containers": plan.get("containers"), "utilisation": plan.get("utilisation"),
                "cost_total": sc.get("cost_total"), "baseline_cost_total": base.get("cost_total"),
                "alerts": [a["code"] for a in (sc.get("alerts") or [])],
            })
            totals["baseline_cases"] += int(base["cases"])
            totals["scenario_cases"] += int(sc["cases"])
            totals["delta_cases"] += int(res["delta_cases"])
            base_cost = to_float(base.get("cost_total"))
            scen_cost = to_float(sc.get("cost_total"))
            if base_cost is not None:
                totals["baseline_value"] += base_cost
            if scen_cost is not None:
                totals["scenario_value"] += scen_cost
            if chart is None or abs(res["delta_cases"]) > chart.get("_delta", -1):
                chart = {"sku": sku, "_delta": abs(res["delta_cases"]), "delta": abs(res["delta_cases"]),
                         "weeks": [r["week"] for r in sc["ledger"]],
                         "demand": [r["demand"] for r in sc["ledger"]],
                         "closing": [r["closing"] for r in sc["ledger"]],
                         "baseline_closing": [r["closing"] for r in (line.get("ledger") or [])][:len(sc["ledger"])]}
        if chart:
            chart.pop("_delta", None)
        result = {"scenario_id": scenario_id, "name": row["name"], "run_id": run_id,
                  "scope": scope, "config": config, "policy_version": pol_version,
                  "targets": total_targets, "truncated": truncated, "rows": rows, "totals": totals,
                  "chart": chart,
                  "note": "scenario results are decision support only; they never change plan lines, approvals, "
                          "model or policy, and are never used as training labels"}
        config_hash = hashlib.sha256(json.dumps({"scope": scope, "config": config, "run_id": run_id},
                                                sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]
        result["config_hash"] = config_hash
        runs = self.store.read("scenario_runs")
        srid = f"SR-{len(runs) + 1:04d}"
        self.store.append("scenario_runs", [{
            "run_id": srid, "scenario_id": scenario_id, "eval_id": "", "created_at": now_iso(),
            "config_hash": config_hash, "result": json.dumps(result, ensure_ascii=False, default=str)}],
            key="run_id")
        result["scenario_run_id"] = srid
        result["actor"] = actor
        return result

    # ------------------------------------------------------------ backups
    def create_backup(self, note: str = "") -> dict:
        return self.store.create_backup(note)

    def list_backups(self) -> list[dict]:
        return self.store.list_backups()

    def verify_backup(self, backup_id: str) -> dict:
        return self.store.verify_backup(backup_id)

    def preview_restore(self, backup_id: str) -> dict:
        dest = self.store.backup_dir(backup_id)
        manifest = read_json(os.path.join(dest, "backup.json"))
        if not manifest:
            raise StoreError("BACKUP_NOT_FOUND", f"backup {backup_id} not found")
        backup_files = set(manifest.get("files", {}).keys())
        tables = []
        for t in TABLES:
            fname = f"{t}.csv"
            cur = self.store.row_count(t) if self.store.exists(t) else 0
            if fname in backup_files:
                with open(os.path.join(dest, fname), encoding="utf-8") as fh:
                    b_rows = max(0, sum(1 for _ in fh) - 1)
                tables.append({"table": t, "action": "replace", "backup_rows": b_rows, "current_rows": cur})
            elif self.store.exists(t):
                tables.append({"table": t, "action": "remove", "backup_rows": 0, "current_rows": cur})
        return {"backup_id": backup_id, "created_at": manifest.get("created_at", ""),
                "note": manifest.get("note", ""), "watermark": manifest.get("watermark", ""),
                "tables": tables}

    def restore_backup(self, backup_id: str) -> dict:
        return self.store.restore_backup(backup_id)
