"""Local CSV repository: atomic writes, manifests, watermarks and backups.

CSV files are the business record. Any SQLite index would be derived only.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import sys
from datetime import datetime, timezone

from 規劃共用工具 import atomic_write_bytes, now_iso, sha256_bytes, sha256_file, read_json, write_json

# Evaluation results are stored as one JSON cell and grow with every new reporting cut
# (horizon, deciles, regimes, calibration); the csv module's default 128 KiB field limit
# would otherwise make the evaluations table unreadable. Raise it once for the whole process.
csv.field_size_limit(min(sys.maxsize, 2**31 - 1))


TABLES = {
    "sources": ["batch_id", "kind", "path", "sha256", "imported_at", "status", "note", "rows"],
    "sku_master": ["sku", "bu", "bu_name", "dept", "dept_name", "cls", "brand", "split", "inner",
                   "case_pack", "supplier", "lead_days", "coo", "batch_id"],
    "sales": ["sku", "week", "kind", "forecast_qty", "sales_qty", "asp", "pog", "batch_id"],
    "sku_settings": ["sku", "review_weeks", "safety_min_weeks", "decision_week", "stock", "reserved",
                     "wac", "stock_source", "stock_confirmed", "updated_at", "updated_by", "reason"],
    "inventory_events": ["event_id", "sku", "week", "kind", "qty", "status", "source", "note", "created_at"],
    "rules": ["rule_id", "rule_type", "scope_type", "value", "unit", "supplier", "coo", "brand", "sku",
              "container", "mix_rule", "effective_from", "effective_to", "source_file", "source_sheet",
              "source_section", "source_row", "status", "confirmed_by", "note", "batch_id",
              "version", "supersedes"],
    "moq_blocks": ["block_id", "batch_id", "sheet", "section", "header_row", "start_row", "end_row",
                   "rows", "supplier", "headers", "suggested_kind", "assigned_kind", "scope_type",
                   "status", "confirmed_by", "note", "unit"],
    "overrides": ["override_id", "sku", "week", "value", "reason", "actor", "created_at", "active",
                  "replaced_ai", "clear_reason", "cleared_by", "cleared_at"],
    "runs": ["run_id", "created_at", "decision_week", "model_version", "policy_version", "watermark", "status",
             "note", "actor", "rules_hash", "completed_at", "engine_version"],
    "forecast_snapshots": ["run_id", "sku", "week", "ai_forecast", "ai_source", "override_value",
                           "override_reason", "final_forecast", "band_low", "band_high"],
    "plan_lines": ["run_id", "sku", "supplier", "coo", "brand", "lead_weeks", "review_weeks", "safety_weeks",
                   "safety_source", "horizon_weeks", "decision_week", "window_start", "window_end", "clipped",
                   "forecast_total", "stock", "reserved", "available", "timely_inbound", "raw_indent",
                   "case_pack", "cases", "final_cases", "final_units", "order_week", "first_empty_week",
                   "first_shortage_week", "woc", "stock_value", "alerts", "blocking", "moq_rule",
                   "group_key", "group_cases", "group_value", "cost_total", "cost_detail", "container_group",
                   "container_plan", "safety_ai", "band_high_total", "exposure_total", "created_at",
                   "ledger", "forecast", "mov_status", "mov_rule", "wac", "band", "review_source",
                   "safety_min", "safety_source_min", "forecast_ai", "forecast_ai_source", "override_meta",
                   "band_first_shortage_week", "first_need_week", "lead_source", "case_pack_source",
                   "rule_ids", "group_topup_cases"],
    "approvals": ["approval_id", "run_id", "sku", "status", "approved_cases", "reason", "actor",
                  "created_at", "model_version", "policy_version", "ai_cases", "approved_supplier",
                  "approved_order_week", "seq"],
    "model_versions": ["version", "name", "kind", "status", "created_at", "params", "metrics", "note"],
    "policy_versions": ["version", "name", "status", "params", "created_at", "created_by", "note"],
    "issues": ["batch_id", "sheet", "row", "code", "message", "value"],
    "sku_overrides": ["override_id", "sku", "lead_days", "case_pack", "supplier", "coo", "brand", "delisted",
                      "reason", "actor", "created_at", "active"],
    "evaluations": ["eval_id", "kind", "created_at", "actor", "dataset", "config", "watermark", "result_hash",
                    "result"],
    "backtest_folds": ["eval_id", "fold", "decision_week", "weeks", "metrics"],
    "backtest_results": ["eval_id", "fold", "sku", "cases", "ref_cases", "demand_units", "sold_units",
                         "lost_units", "stockout_weeks", "first_shortage_week", "closing_avg",
                         "purchase_cost", "freight_cost", "handling_cost", "holding_cost", "shortage_cost",
                         "waste_cost", "total_cost", "hard_alerts"],
    "backtest_ledger": ["eval_id", "fold", "sku", "week", "opening", "arrival", "demand", "closing", "lost"],
    "real_orders": ["batch_id", "sku", "week", "cases"],
    "scenarios": ["scenario_id", "name", "scope", "config", "created_at", "created_by", "updated_at"],
    "scenario_runs": ["run_id", "scenario_id", "eval_id", "created_at", "config_hash", "result"],
}


class StoreError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def _cell(value):
    """CSV cell text. Nested values are stored as JSON so they round-trip exactly."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False)
    return value


def _encode_rows(columns, rows) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([_cell(row.get(c)) for c in columns])
    return buf.getvalue().encode("utf-8")


class CsvStore:
    def __init__(self, root: str):
        self.root = os.path.abspath(root)
        os.makedirs(self.root, exist_ok=True)
        os.makedirs(os.path.join(self.root, "backups"), exist_ok=True)

    # ------------------------------------------------------------ paths
    def path(self, table: str) -> str:
        if table not in TABLES:
            raise StoreError("UNKNOWN_TABLE", f"unknown table {table}")
        return os.path.join(self.root, f"{table}.csv")

    def _ensure_root(self, target: str) -> None:
        real_root = os.path.realpath(self.root)
        real_target = os.path.realpath(target)
        try:
            inside = os.path.commonpath([real_root, real_target]) == real_root
        except ValueError:  # different drives on Windows
            inside = False
        if not inside:
            raise StoreError("PATH_OUT_OF_BOUNDS", "path escapes the data directory")

    # ------------------------------------------------------------ read/write
    def exists(self, table: str) -> bool:
        return os.path.exists(self.path(table))

    def read(self, table: str) -> list[dict]:
        p = self.path(table)
        if not os.path.exists(p):
            return []
        with open(p, "r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            rows = []
            for row in reader:
                rows.append({k: ("" if v is None else v) for k, v in row.items() if k is not None})
            return rows

    def write(self, table: str, rows: list[dict]) -> None:
        p = self.path(table)
        self._ensure_root(p)
        try:
            atomic_write_bytes(p, _encode_rows(TABLES[table], rows))
        except OSError as exc:
            raise StoreError("WRITE_FAILED", f"cannot write {table}: {exc}") from exc
        self._touch_manifest(table, len(rows))

    def append(self, table: str, rows: list[dict], key: str | None = None) -> int:
        """Append rows, skipping rows whose key already exists. Returns added count."""
        existing = self.read(table)
        if key:
            seen = {r.get(key) for r in existing}
            new = []
            for r in rows:
                k = str(r.get(key, ""))
                if k in seen:
                    continue
                seen.add(k)
                new.append(r)
        else:
            new = list(rows)
        if not new:
            return 0
        self.write(table, existing + new)
        return len(new)

    def replace_where(self, table: str, predicate, rows: list[dict]) -> None:
        existing = [r for r in self.read(table) if not predicate(r)]
        self.write(table, existing + rows)

    # ------------------------------------------------------------ manifest / watermark
    def table_hashes(self) -> dict:
        hashes = {}
        for table in TABLES:
            p = self.path(table)
            if os.path.exists(p):
                hashes[table] = sha256_file(p)
        return hashes

    def watermark(self) -> str:
        return sha256_bytes(json.dumps(self.table_hashes(), sort_keys=True).encode("utf-8"))[:16]

    def _touch_manifest(self, table: str, row_count: int | None = None) -> None:
        manifest = self.manifest()
        tables = dict(manifest.get("tables", {}))
        if row_count is None:
            row_count = tables.get(table, {}).get("rows", 0)
        tables[table] = {"rows": row_count, "sha256": sha256_file(self.path(table))}
        manifest["tables"] = tables
        manifest["watermark"] = self.watermark()
        manifest["updated_at"] = now_iso()
        write_json(os.path.join(self.root, "manifest.json"), manifest)

    def row_count(self, table: str) -> int:
        entry = self.manifest().get("tables", {}).get(table)
        if entry is not None:
            return int(entry.get("rows", 0))
        return 0 if not os.path.exists(self.path(table)) else sum(1 for _ in open(self.path(table), encoding="utf-8")) - 1

    def manifest(self) -> dict:
        return read_json(os.path.join(self.root, "manifest.json"), {"tables": {}, "watermark": ""}) or {
            "tables": {}, "watermark": ""}

    # ------------------------------------------------------------ backups
    def backups_dir(self) -> str:
        return os.path.join(self.root, "backups")

    def create_backup(self, note: str = "") -> dict:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup_id = f"backup_{stamp}"
        dest = os.path.join(self.backups_dir(), backup_id)
        if os.path.exists(dest):
            raise StoreError("BACKUP_EXISTS", "backup id collision")
        os.makedirs(dest, exist_ok=False)
        files = {}
        for table in TABLES:
            p = self.path(table)
            if os.path.exists(p):
                shutil.copy2(p, os.path.join(dest, f"{table}.csv"))
                files[f"{table}.csv"] = sha256_file(os.path.join(dest, f"{table}.csv"))
        manifest = {"backup_id": backup_id, "created_at": now_iso(), "note": note, "files": files,
                    "watermark": self.watermark()}
        write_json(os.path.join(dest, "backup.json"), manifest)
        return manifest

    def list_backups(self) -> list[dict]:
        out = []
        base = self.backups_dir()
        if not os.path.isdir(base):
            return out
        for name in sorted(os.listdir(base)):
            m = read_json(os.path.join(base, name, "backup.json"))
            if m:
                out.append(m)
        return out

    def backup_dir(self, backup_id: str) -> str:
        """Validated backup folder: ids are `backup_<UTC timestamp>Z`; anything else is rejected."""
        if not isinstance(backup_id, str) or not re.fullmatch(r"backup_\d{8}T\d{6}\d+Z", backup_id):
            raise StoreError("BACKUP_NOT_FOUND", f"backup {backup_id} not found")
        return os.path.join(self.backups_dir(), backup_id)

    def verify_backup(self, backup_id: str) -> dict:
        dest = self.backup_dir(backup_id)
        manifest = read_json(os.path.join(dest, "backup.json"))
        if not manifest:
            raise StoreError("BACKUP_NOT_FOUND", f"backup {backup_id} not found")
        problems = []
        for fname, digest in manifest.get("files", {}).items():
            p = os.path.join(dest, fname)
            if not os.path.exists(p):
                problems.append({"file": fname, "problem": "missing"})
            elif sha256_file(p) != digest:
                problems.append({"file": fname, "problem": "hash_mismatch"})
        return {"backup_id": backup_id, "ok": not problems, "problems": problems,
                "files": len(manifest.get("files", {})), "watermark": manifest.get("watermark", "")}

    def restore_backup(self, backup_id: str) -> dict:
        dest = self.backup_dir(backup_id)
        manifest = read_json(os.path.join(dest, "backup.json"))
        if not manifest:
            raise StoreError("BACKUP_NOT_FOUND", f"backup {backup_id} not found")
        check = self.verify_backup(backup_id)
        if not check["ok"]:
            raise StoreError("BACKUP_CORRUPT", "backup failed verification")
        # safety snapshot of the current state before restoring
        self.create_backup(note=f"auto before restore of {backup_id}")
        # remove current tables not present in the backup, then copy files back
        backup_files = set(manifest.get("files", {}).keys())
        for table in TABLES:
            fname = f"{table}.csv"
            target = self.path(table)
            if fname in backup_files:
                with open(os.path.join(dest, fname), "rb") as fh:
                    atomic_write_bytes(target, fh.read())
            elif os.path.exists(target):
                os.unlink(target)
        self._rebuild_manifest()
        return {"restored": backup_id, "watermark": self.watermark(), "tables": len(backup_files)}

    def _rebuild_manifest(self) -> None:
        manifest = {"tables": {}, "updated_at": now_iso()}
        for t in TABLES:
            p = self.path(t)
            if os.path.exists(p):
                manifest["tables"][t] = {"rows": len(self.read(t)), "sha256": sha256_file(p)}
        manifest["watermark"] = self.watermark()
        write_json(os.path.join(self.root, "manifest.json"), manifest)
