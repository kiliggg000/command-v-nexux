"""Per-SKU settings, stock state and inventory event ledger.

Stock is simulated unless imported/confirmed; approvals never create stock events.
"""

from __future__ import annotations

import math
import uuid

from 本地CSV儲存庫 import CsvStore
from 規劃共用工具 import now_iso, to_float, to_int
from 規劃資料契約 import ContractError, SkuSettings, validate_settings

SETTING_FIELDS = ("review_weeks", "safety_min_weeks", "decision_week", "stock", "reserved", "wac",
                  "stock_source", "stock_confirmed")


def _row_to_settings(row: dict) -> dict:
    def opt_int(key):
        v = row.get(key, "")
        return int(float(v)) if v not in ("", None) else None

    def opt_float(key):
        v = row.get(key, "")
        return float(v) if v not in ("", None) else None

    return {
        "sku": row.get("sku", ""),
        "review_weeks": opt_int("review_weeks"),
        "safety_min_weeks": opt_int("safety_min_weeks"),
        "decision_week": to_int(row.get("decision_week"), 1) or 1,
        "stock": opt_float("stock") or 0.0,
        "reserved": opt_float("reserved") or 0.0,
        "wac": opt_float("wac"),
        "stock_source": row.get("stock_source") or "simulated",
        "stock_confirmed": row.get("stock_confirmed", "1") not in ("0", "False", "false", 0),
        "updated_at": row.get("updated_at", ""),
        "updated_by": row.get("updated_by", ""),
        "reason": row.get("reason", ""),
    }


def _settings_to_row(s: dict) -> dict:
    return {
        "sku": s["sku"],
        "review_weeks": "" if s.get("review_weeks") is None else int(s["review_weeks"]),
        "safety_min_weeks": "" if s.get("safety_min_weeks") is None else int(s["safety_min_weeks"]),
        "decision_week": int(s.get("decision_week") or 1),
        "stock": s.get("stock", 0.0),
        "reserved": s.get("reserved", 0.0),
        "wac": "" if s.get("wac") is None else s["wac"],
        "stock_source": s.get("stock_source", "simulated"),
        "stock_confirmed": 1 if s.get("stock_confirmed", True) else 0,
        "updated_at": s.get("updated_at", ""),
        "updated_by": s.get("updated_by", ""),
        "reason": s.get("reason", ""),
    }


class SkuStateService:
    def __init__(self, store: CsvStore):
        self.store = store

    # ------------------------------------------------------------ settings
    def all_settings(self) -> dict[str, dict]:
        return {r["sku"]: _row_to_settings(r) for r in self.store.read("sku_settings") if r.get("sku")}

    def get_settings(self, sku: str) -> dict:
        row = self.all_settings().get(sku)
        if row is None:
            raise ContractError("SKU_NOT_FOUND", f"unknown SKU {sku}", "sku")
        return row

    def ensure_for_master(self, master: list[dict]) -> int:
        """Create default settings for newly seen SKUs. Existing rows are kept untouched."""
        existing = self.all_settings()
        new_rows = []
        for m in master:
            sku = m["sku"]
            if sku in existing:
                continue
            s = {"sku": sku, "review_weeks": None, "safety_min_weeks": None, "decision_week": 1,
                 "stock": 0.0, "reserved": 0.0, "wac": None, "stock_source": "simulated",
                 "stock_confirmed": False, "updated_at": now_iso(), "updated_by": "system",
                 "reason": "new SKU: opening stock not entered (unconfirmed)"}
            new_rows.append(_settings_to_row(s))
        if new_rows:
            self.store.append("sku_settings", new_rows, key="sku")
        return len(new_rows)

    def update_settings(self, sku: str, payload: dict, actor: str = "", reason: str = "") -> dict:
        current = self.get_settings(sku)
        if not actor or not reason:
            raise ContractError("REASON_REQUIRED", "actor and reason are required for setting changes", "reason")
        merged = dict(current)
        for key in SETTING_FIELDS:
            if key in payload:
                merged[key] = payload[key]
        # normalise numeric inputs
        for key in ("review_weeks", "safety_min_weeks"):
            if merged.get(key) in ("", None):
                merged[key] = None
            else:
                try:
                    merged[key] = int(merged[key])
                except (TypeError, ValueError):
                    raise ContractError("SETTINGS_INVALID", f"{key} must be an integer", key)
        for key in ("stock", "reserved"):
            try:
                merged[key] = float(merged.get(key) or 0)
            except (TypeError, ValueError):
                raise ContractError("SETTINGS_INVALID", f"{key} must be a number", key)
        if merged.get("wac") in ("", None):
            merged["wac"] = None
        else:
            try:
                merged["wac"] = float(merged["wac"])
            except (TypeError, ValueError):
                raise ContractError("SETTINGS_INVALID", "wac must be a number", "wac")
        try:
            merged["decision_week"] = int(merged.get("decision_week") or 1)
        except (TypeError, ValueError):
            raise ContractError("SETTINGS_INVALID", "decision_week must be an integer", "decision_week")
        if "stock_confirmed" in payload:
            v = payload["stock_confirmed"]
            merged["stock_confirmed"] = v if isinstance(v, bool) else \
                str(v).strip().lower() in ("1", "true", "yes", "on")
        elif "stock" in payload:
            # entering an opening stock figure is the confirmation itself
            merged["stock_confirmed"] = True
        merged["updated_at"] = now_iso()
        merged["updated_by"] = actor
        merged["reason"] = reason
        validate_settings(SkuSettings(
            sku=sku, review_weeks=merged["review_weeks"], safety_min_weeks=merged["safety_min_weeks"],
            decision_week=merged["decision_week"], stock=merged["stock"], reserved=merged["reserved"],
            wac=merged["wac"], stock_confirmed=merged["stock_confirmed"]))
        if merged["review_weeks"] is not None and merged["review_weeks"] < 1:
            raise ContractError("SETTINGS_INVALID", "review_weeks must be at least 1", "review_weeks")
        self.store.replace_where("sku_settings", lambda r: r.get("sku") == sku, [_settings_to_row(merged)])
        return merged

    # ------------------------------------------------------------ inventory events
    def list_events(self, sku: str | None = None) -> list[dict]:
        rows = self.store.read("inventory_events")
        if sku:
            rows = [r for r in rows if r.get("sku") == sku]
        return rows

    def bulk_update_stock(self, rows: list[dict], actor: str, reason: str) -> dict:
        """Set opening stock (and optionally reserved / WAC) for many SKUs in one table write.

        Entering a stock figure confirms it (`stock_confirmed=True`, `stock_source="imported"`).
        Rows with an unknown SKU or an invalid number are skipped and reported, never written.
        """
        if not str(actor or "").strip() or not str(reason or "").strip():
            raise ContractError("REASON_REQUIRED", "bulk stock update requires actor and reason", "reason")
        all_s = self.all_settings()
        updated, skipped = [], []
        for raw in rows or []:
            sku = str((raw or {}).get("sku") or "").strip()
            cur = all_s.get(sku)
            if cur is None:
                skipped.append({"sku": sku, "reason": "unknown SKU"})
                continue
            try:
                stock = float(raw.get("stock"))
            except (TypeError, ValueError):
                skipped.append({"sku": sku, "reason": "stock must be a number"})
                continue
            if not math.isfinite(stock) or stock < 0:
                skipped.append({"sku": sku, "reason": "stock must be a non-negative number"})
                continue
            merged = dict(cur)
            merged["stock"] = stock
            bad = None
            for key in ("reserved", "wac"):
                if raw.get(key) in (None, ""):
                    continue
                try:
                    v = float(raw[key])
                except (TypeError, ValueError):
                    bad = f"{key} must be a number"
                    break
                if not math.isfinite(v) or v < 0:
                    bad = f"{key} must be a non-negative number"
                    break
                if key == "reserved" and v > stock:
                    bad = "reserved cannot exceed stock"
                    break
                merged[key] = v
            if bad:
                skipped.append({"sku": sku, "reason": bad})
                continue
            merged["stock_confirmed"] = True
            merged["stock_source"] = str(raw.get("source") or "imported")
            merged["updated_at"] = now_iso()
            merged["updated_by"] = actor
            merged["reason"] = reason
            try:
                validate_settings(SkuSettings(
                    sku=sku, review_weeks=merged["review_weeks"], safety_min_weeks=merged["safety_min_weeks"],
                    decision_week=merged["decision_week"], stock=merged["stock"], reserved=merged["reserved"],
                    wac=merged["wac"], stock_confirmed=True))
            except ContractError as exc:
                skipped.append({"sku": sku, "reason": exc.message})
                continue
            all_s[sku] = merged
            updated.append(sku)
        if updated:
            self.store.write("sku_settings", [_settings_to_row(s) for s in all_s.values()])
        return {"updated": len(updated), "skus": updated[:100], "skipped": skipped}

    def add_event(self, payload: dict) -> dict:
        sku = str(payload.get("sku", "")).strip()
        if sku not in self.all_settings():
            raise ContractError("SKU_NOT_FOUND", f"unknown SKU {sku}", "sku")
        kind = str(payload.get("kind", "")).upper()
        if kind not in ("PO", "GIT", "RECEIPT", "ADJUST"):
            raise ContractError("EVENT_INVALID", "kind must be PO, GIT, RECEIPT or ADJUST", "kind")
        try:
            week = int(payload.get("week"))
            qty = float(payload.get("qty"))
        except (TypeError, ValueError):
            raise ContractError("EVENT_INVALID", "week and qty are required numbers", "week")
        if not 1 <= week <= 52:
            raise ContractError("EVENT_INVALID", "week must be 1..52", "week")
        if kind == "ADJUST":
            if qty == 0:
                raise ContractError("EVENT_INVALID", "ADJUST qty cannot be 0", "qty")
        elif qty <= 0:
            raise ContractError("EVENT_INVALID", "qty must be positive", "qty")
        event_id = str(payload.get("event_id") or f"EV-{uuid.uuid4().hex[:10]}")
        event = {"event_id": event_id, "sku": sku, "week": week, "kind": kind, "qty": qty,
                 "status": payload.get("status") or ("confirmed" if kind == "RECEIPT" else "planned"),
                 "source": payload.get("source") or "manual", "note": payload.get("note") or "",
                 "created_at": now_iso()}
        added = self.store.append("inventory_events", [event], key="event_id")
        if not added:
            raise ContractError("EVENT_DUPLICATE", f"event {event_id} already recorded", "event_id")
        return event
