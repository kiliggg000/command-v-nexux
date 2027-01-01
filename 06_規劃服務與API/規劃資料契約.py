"""Planning data contracts: statuses, error codes, rule/setting/record schemas."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any

from 規劃共用工具 import now_iso


class ContractError(ValueError):
    """A validation error carrying a stable code, field and optional context."""

    def __init__(self, code: str, message: str, field: str = "", details=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.details = details or {}

    def to_dict(self):
        return {"code": self.code, "message": self.message, "field": self.field, "details": self.details}


# ---------------------------------------------------------------- statuses
APPROVAL_STATUSES = ("Pending", "Approved", "Rejected", "Needs review")
APPROVAL_TRANSITIONS = {
    "Pending": {"Approved", "Rejected", "Needs review"},
    "Approved": {"Approved", "Rejected", "Needs review", "Pending"},
    "Rejected": {"Approved", "Pending", "Needs review"},
    "Needs review": {"Approved", "Rejected", "Pending"},
}

ALERT_CODES = (
    "EMPTY",
    "OOS_RISK",
    "BELOW_THRESHOLD",
    "LATE_ORDER",
    "MOQ_MOV_UNMET",
    "CONTAINER_INVALID",
    "DATA_INVALID",
    "DELISTED_WITH_STOCK",
    "MODEL_HEALTH",
    "PROVISIONAL_ESTIMATE",
    "HORIZON_CLIPPED",
)

# Blocks that block normal approval
HARD_BLOCK_ALERTS = ("OOS_RISK", "CONTAINER_INVALID", "MOQ_MOV_UNMET", "DATA_INVALID")

RULE_TYPES = (
    "moq",  # unit: cases
    "mov",  # unit: hkd
    "max_cases_per_container",  # unit: cases, container 20ft/40ft
    "cases_per_pallet",  # unit: cases
    "cases_per_layer",  # unit: cases
    "container_pallets",  # unit: pallets, container 20ft/40ft
    "weight_per_case",  # unit: kg
    "max_weight_per_container",  # unit: kg, container 20ft/40ft
    "cbm_per_case",  # unit: cbm
    "max_cbm_per_container",  # unit: cbm, container 20ft/40ft
    "wac",  # unit: hkd_per_unit
    "mix_allowed",  # unit: bool, supplier_coo
)

RULE_SCOPES = ("sku", "brand", "supplier", "supplier_coo", "global")

RULE_STATUSES = ("confirmed", "unconfirmed", "provisional", "superseded", "disabled")

CONTAINERS = ("20ft", "40ft")

# Block classifications the MOQ importer can assign to a detected sub-table.
BLOCK_KINDS = {
    "max_cases_per_container": "每櫃箱數上限（Max cases per container）",
    "pallet_layer": "每托／每層箱數（Cases per pallet / layer）",
    "pallet_container": "每托箱數＋每櫃托位（Pallets per container）",
    "weight_limit": "每箱重量＋每櫃重量上限",
    "cbm_limit": "每箱 CBM＋每櫃 CBM 上限＋MOQ",
    "brand_mix_moq": "品牌合併 MOQ／MOV／WAC",
    "unclassified": "未分類（不套用）",
}

import 規劃參數 as param_registry

# Policy defaults are derived from the single parameter registry (規劃參數.py).
DEFAULT_POLICY_PARAMS = param_registry.policy_defaults()

POLICY_PARAM_KEYS = tuple(DEFAULT_POLICY_PARAMS.keys())


def validate_policy_params(params: dict) -> dict:
    """Validate a candidate policy. Rates (unit-bearing) and weights (unitless) are separate.

    Unknown keys (e.g. removed legacy parameters) are dropped so old stored policies keep working.
    """
    if not isinstance(params, dict):
        raise ContractError("POLICY_INVALID", "policy params must be an object", "params")
    merged = {**DEFAULT_POLICY_PARAMS, **{k: v for k, v in params.items() if k in DEFAULT_POLICY_PARAMS}}
    # nested groups are merged key-by-key so an older/partial policy keeps default keys it did not mention
    for group in ("weights", "rates"):
        if isinstance(params.get(group), dict):
            base = DEFAULT_POLICY_PARAMS[group]
            merged[group] = {**base, **{k: v for k, v in params[group].items() if k in base}}
    b = merged.get("band")
    if not isinstance(b, (int, float)) or isinstance(b, bool) or not (0 <= b < 1):
        raise ContractError("POLICY_INVALID", "band must be in [0, 1)", "band")
    for key, lo in (("review_weeks_default", 1), ("safety_min_weeks_default", 0)):
        v = merged.get(key)
        if not isinstance(v, int) or isinstance(v, bool) or v < lo or v > 52:
            raise ContractError("POLICY_INVALID",
                                f"{key} must be an integer in {lo}..52 (review weeks 0 breaks the ledger)", key)
    for key in ("review_cycle_high_units", "review_cycle_mid_units"):
        v = merged.get(key)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0:
            raise ContractError("POLICY_INVALID", f"{key} must be a non-negative number", key)
    if merged["review_cycle_mid_units"] > merged["review_cycle_high_units"]:
        raise ContractError("POLICY_INVALID",
                            "review_cycle_mid_units must not exceed review_cycle_high_units",
                            "review_cycle_mid_units")
    for key in ("review_cycle_high_weeks", "review_cycle_mid_weeks", "review_cycle_low_weeks"):
        v = merged.get(key)
        if not isinstance(v, int) or isinstance(v, bool) or not (1 <= v <= 52):
            raise ContractError("POLICY_INVALID", f"{key} must be an integer in 1..52", key)
    if not (merged["review_cycle_high_weeks"] <= merged["review_cycle_mid_weeks"]
            <= merged["review_cycle_low_weeks"]):
        raise ContractError("POLICY_INVALID",
                            "recommended review weeks must not shorten as volume falls "
                            "(high <= mid <= low)", "review_cycle_high_weeks")
    st = merged.get("service_target")
    if not isinstance(st, (int, float)) or isinstance(st, bool) or not (0 < st < 1):
        raise ContractError("POLICY_INVALID", "service_target must be in (0, 1)", "service_target")
    mcs = merged.get("min_calibration_samples")
    if not isinstance(mcs, int) or isinstance(mcs, bool) or mcs < 0:
        raise ContractError("POLICY_INVALID", "min_calibration_samples must be a non-negative integer",
                            "min_calibration_samples")
    weights = merged.get("weights")
    if not isinstance(weights, dict):
        raise ContractError("POLICY_INVALID", "weights must be an object", "weights")
    total = 0.0
    for k in ("demand", "minimum", "fill"):
        v = weights.get(k)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0 or v > 1:
            raise ContractError("POLICY_INVALID", f"weight {k} must be in [0, 1]", f"weights.{k}")
        total += float(v)
    if abs(total - 1.0) > 1e-6:
        raise ContractError("POLICY_INVALID", "weights must sum to 1", "weights")
    rates = merged.get("rates")
    if not isinstance(rates, dict):
        raise ContractError("POLICY_INVALID", "rates must be an object", "rates")
    if not isinstance(rates.get("purchase"), bool):
        raise ContractError("POLICY_INVALID", "rates.purchase must be true or false", "rates.purchase")
    for k in ("freight_per_container", "handling_per_pallet", "holding_per_unit_week",
              "shortage_per_unit_week", "waste_per_unit"):
        v = rates.get(k)
        if v is not None and (not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0):
            raise ContractError("POLICY_INVALID", f"rate {k} must be a non-negative number or null", f"rates.{k}")
    ct = merged.get("container_type")
    if ct not in CONTAINERS:
        raise ContractError("POLICY_INVALID", f"container_type must be one of {CONTAINERS}", "container_type")
    if not isinstance(merged.get("allow_group_topup"), bool):
        raise ContractError("POLICY_INVALID", "allow_group_topup must be true or false", "allow_group_topup")
    sc = merged.get("scenario_count")
    if not isinstance(sc, int) or isinstance(sc, bool) or not (0 <= sc <= 5000):
        raise ContractError("POLICY_INVALID", "scenario_count must be an integer in 0..5000", "scenario_count")
    seed = merged.get("scenario_seed")
    if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
        raise ContractError("POLICY_INVALID", "scenario_seed must be a non-negative integer", "scenario_seed")
    return merged


# ---------------------------------------------------------------- records
@dataclass
class RuleRecord:
    rule_id: str
    rule_type: str
    scope_type: str
    value: float
    unit: str
    supplier: str = ""
    coo: str = ""
    brand: str = ""
    sku: str = ""
    container: str = ""
    mix_rule: str = ""
    effective_from: str = ""
    effective_to: str = ""
    source_file: str = ""
    source_sheet: str = ""
    source_section: str = ""
    source_row: int = 0
    status: str = "confirmed"
    confirmed_by: str = ""
    note: str = ""
    batch_id: str = ""

    def key(self) -> str:
        return f"{self.rule_type}|{self.scope_type}|{self.supplier}|{self.coo}|{self.brand}|{self.sku}|{self.container}"

    def to_dict(self):
        return asdict(self)


def validate_rule(rule: RuleRecord) -> None:
    if rule.rule_type not in RULE_TYPES:
        raise ContractError("RULE_INVALID", f"unknown rule_type {rule.rule_type!r}", "rule_type")
    if rule.scope_type not in RULE_SCOPES:
        raise ContractError("RULE_INVALID", f"unknown scope_type {rule.scope_type!r}", "scope_type")
    if rule.status not in RULE_STATUSES:
        raise ContractError("RULE_INVALID", f"unknown rule status {rule.status!r}", "status")
    if rule.rule_type not in ("mix_allowed",):
        if not isinstance(rule.value, (int, float)) or rule.value < 0 or rule.value != rule.value:
            raise ContractError("RULE_INVALID", "rule value must be a non-negative number", "value")
    if rule.scope_type == "sku" and not rule.sku:
        raise ContractError("RULE_INVALID", "sku-scoped rule needs a SKU", "sku")
    if rule.scope_type == "brand" and not rule.brand:
        raise ContractError("RULE_INVALID", "brand-scoped rule needs a brand", "brand")
    if rule.scope_type == "supplier" and not rule.supplier:
        raise ContractError("RULE_INVALID", "supplier-scoped rule needs a supplier", "supplier")
    if rule.scope_type == "supplier_coo" and (not rule.supplier or not rule.coo):
        raise ContractError("RULE_INVALID", "supplier_coo rule needs supplier and COO", "scope")
    if not rule.unit:
        raise ContractError("RULE_INVALID", "rule needs a unit", "unit")


@dataclass
class SkuSettings:
    sku: str
    review_weeks: int | None = None  # None -> policy default (provisional)
    safety_min_weeks: int | None = None
    decision_week: int = 1
    stock: float = 0.0
    reserved: float = 0.0
    wac: float | None = None
    stock_source: str = "simulated"  # real | imported | simulated | estimated
    stock_confirmed: bool = True  # False when an existing SKU has no stock state
    updated_at: str = ""
    updated_by: str = ""
    reason: str = ""

    def to_dict(self):
        return asdict(self)


def validate_settings(s: SkuSettings) -> None:
    if not s.sku:
        raise ContractError("SETTINGS_INVALID", "sku is required", "sku")
    for field_name in ("review_weeks", "safety_min_weeks"):
        v = getattr(s, field_name)
        if v is not None and (not isinstance(v, int) or isinstance(v, bool) or v < 0 or v > 52):
            raise ContractError("SETTINGS_INVALID", f"{field_name} must be 0..52", field_name)
    if not isinstance(s.decision_week, int) or not (1 <= s.decision_week <= 52):
        raise ContractError("SETTINGS_INVALID", "decision_week must be 1..52", "decision_week")
    if s.stock < 0 or s.reserved < 0:
        raise ContractError("SETTINGS_INVALID", "stock/reserved must be non-negative", "stock")
    if s.reserved > s.stock:
        raise ContractError("SETTINGS_INVALID", "reserved cannot exceed stock", "reserved")
    if s.wac is not None and s.wac < 0:
        raise ContractError("SETTINGS_INVALID", "wac must be non-negative", "wac")


@dataclass
class InventoryEvent:
    event_id: str
    sku: str
    week: int
    kind: str  # PO | GIT | RECEIPT | ADJUST
    qty: float
    status: str = "planned"  # planned | confirmed | simulated
    source: str = ""
    note: str = ""
    created_at: str = field(default_factory=now_iso)

    def to_dict(self):
        return asdict(self)


@dataclass
class ApprovalEvent:
    approval_id: str
    run_id: str
    sku: str
    status: str
    approved_cases: int | None = None
    reason: str = ""
    actor: str = ""
    created_at: str = field(default_factory=now_iso)
    model_version: str = ""
    policy_version: str = ""
    ai_cases: int | None = None
    approved_supplier: str = ""
    approved_order_week: int | None = None
    seq: int = 0

    def to_dict(self):
        return asdict(self)


@dataclass
class ModelVersion:
    version: str
    name: str
    kind: str
    status: str  # active | candidate | retired
    created_at: str = field(default_factory=now_iso)
    params: dict = field(default_factory=dict)
    metrics: dict = field(default_factory=dict)
    note: str = ""

    def to_dict(self):
        return asdict(self)


@dataclass
class PolicyVersion:
    version: str
    name: str
    status: str  # active | candidate | retired
    params: dict = field(default_factory=dict)
    created_at: str = field(default_factory=now_iso)
    created_by: str = ""
    note: str = ""

    def to_dict(self):
        return asdict(self)


def as_dict(obj: Any) -> dict:
    return asdict(obj) if hasattr(obj, "__dataclass_fields__") else dict(obj)
