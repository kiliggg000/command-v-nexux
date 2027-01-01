"""Single parameter registry for the planning workbench.

Every tunable business parameter and every technical constant lives here with its group, unit,
scope, default, bounds and help text. `規劃資料契約.DEFAULT_POLICY_PARAMS` is derived from this
registry; `GET /api/params` serves it; the UI renders its forms from it; `GET /api/params/export`
returns it as a CSV table.
"""

from __future__ import annotations


def _p(key, group, label, unit, scope, default, help_text, *, min=None, max=None, kind="float",
       options=None, editable=True, source="policy"):
    return {"key": key, "group": group, "label": label, "unit": unit, "scope": scope,
            "default": default, "min": min, "max": max, "kind": kind, "options": options,
            "help": help_text, "editable": editable, "source": source}


G_DEMAND = "Demand & safety"
G_COST = "Cost rates"
G_ORDER = "Ordering & containers"
G_ADV = "Simulation & advanced"

REGISTRY = [
    # ---------------------------------------------------------------- Demand & safety (policy)
    _p("band", G_DEMAND, "Acceptance band half-width b", "ratio", "policy", 0.20,
       "Upper band edge = forecast x (1 + b). Higher b is more conservative: more safety weeks, "
       "more cases, fewer stockouts, and a stricter OOS_RISK check.", min=0.0, max=0.99),
    _p("review_weeks_default", G_DEMAND, "Default review weeks R", "weeks", "policy", 2,
       "Review cycle used when a SKU has no planner-set value and its supplier x COO group has no "
       "estimable forecast.", min=1, max=52, kind="int"),
    _p("review_cycle_high_units", G_DEMAND, "Review cycle: high-volume threshold", "units / week", "policy", 2000,
       "Supplier x COO groups whose combined weekly forecast (sum of each SKU's mean AI forecast over "
       "weeks 1..52) is at or above this level get the high-volume review cycle.", min=0.0),
    _p("review_cycle_mid_units", G_DEMAND, "Review cycle: mid-volume threshold", "units / week", "policy", 500,
       "Groups at or above this level but below the high-volume threshold get the mid-volume review cycle.",
       min=0.0),
    _p("review_cycle_high_weeks", G_DEMAND, "Review cycle: high-volume weeks", "weeks", "policy", 2,
       "Recommended review weeks for high-volume supplier x COO groups (provisional AI advice; a planner-set "
       "Review weeks on the SKU always wins).", min=1, max=52, kind="int"),
    _p("review_cycle_mid_weeks", G_DEMAND, "Review cycle: mid-volume weeks", "weeks", "policy", 3,
       "Recommended review weeks for mid-volume supplier x COO groups (provisional AI advice).",
       min=1, max=52, kind="int"),
    _p("review_cycle_low_weeks", G_DEMAND, "Review cycle: low-volume weeks", "weeks", "policy", 4,
       "Recommended review weeks for low-volume supplier x COO groups (provisional AI advice).",
       min=1, max=52, kind="int"),
    _p("safety_min_weeks_default", G_DEMAND, "Default safety floor S_min", "weeks", "policy", 1,
       "Lowest safety weeks the AI recommendation may return when a SKU has no planner-set floor.",
       min=0, max=52, kind="int"),
    _p("service_target", G_DEMAND, "Service target for band calibration", "ratio", "policy", 0.95,
       "Quantile of |actual/forecast - 1| the band suggestion aims at. Label only, not a guarantee.",
       min=0.5, max=0.999),
    _p("min_calibration_samples", G_DEMAND, "Minimum samples for band calibration", "rows", "policy", 30,
       "Below this many held-out rows the band suggestion is reported as not estimable.",
       min=0, max=100000, kind="int"),
    # ---------------------------------------------------------------- Cost rates (policy.rates)
    _p("rates.purchase", G_COST, "Include purchase cost", "bool", "policy", True,
       "When true and WAC is known, purchase cost = WAC x units ordered is included in the line cost.",
       kind="bool", editable=False),
    _p("rates.freight_per_container", G_COST, "Freight per container", "HKD / container", "policy", None,
       "Charged per container in the supplier x COO container plan and split across its lines by cases. "
       "Leave blank to mark freight as not assessed.", min=0.0),
    _p("rates.handling_per_pallet", G_COST, "Handling per pallet", "HKD / pallet", "policy", None,
       "Charged per pallet in the group container plan and split across lines by cases. Blank = not assessed.",
       min=0.0),
    _p("rates.holding_per_unit_week", G_COST, "Holding cost", "HKD / unit / week", "policy", None,
       "Multiplied by the sum of weekly closing stock (unit-weeks) over the ledger. Blank = not assessed.",
       min=0.0),
    _p("rates.shortage_per_unit_week", G_COST, "Shortage cost", "HKD / lost unit", "policy", None,
       "Multiplied by lost units over the ledger. Blank = not assessed.", min=0.0),
    _p("rates.waste_per_unit", G_COST, "Waste cost", "HKD / unit ordered", "policy", None,
       "Multiplied by units ordered (spoilage / write-off allowance). Blank = not assessed.", min=0.0),
    # ---------------------------------------------------------------- Ordering & containers (policy)
    _p("container_type", G_ORDER, "Container type", "20ft / 40ft", "policy", "20ft",
       "Container used for every supplier x COO container plan. Rules scoped to the other container "
       "type are ignored.", kind="select", options=["20ft", "40ft"]),
    _p("allow_group_topup", G_ORDER, "Allow group MOQ/MOV top-up", "bool", "policy", False,
       "When a supplier x COO group misses its MOQ or MOV, top up the largest line to reach it instead of "
       "raising MOQ_MOV_UNMET. Off by default: the gap is flagged, never silently bought.",
       kind="bool"),
    # ---------------------------------------------------------------- Simulation & advanced
    _p("weights.demand", G_ADV, "Weight: demand coverage", "weight", "policy", 0.4,
       "Diagnostic only: feeds the J score (weighted squared error). Never changes orders or hard constraints.",
       min=0.0, max=1.0),
    _p("weights.minimum", G_ADV, "Weight: minimum-rule satisfaction", "weight", "policy", 0.3,
       "Diagnostic only: feeds the J score. Never changes orders or hard constraints.", min=0.0, max=1.0),
    _p("weights.fill", G_ADV, "Weight: container fill", "weight", "policy", 0.3,
       "Diagnostic only: feeds the J score. Never changes orders or hard constraints.", min=0.0, max=1.0),
    _p("scenario_count", G_ADV, "Scenario count N", "scenarios", "policy", 200,
       "Number of seeded demand scenarios used for the scenario OOS rate (0 = not estimable).",
       min=0, max=5000, kind="int"),
    _p("scenario_seed", G_ADV, "Scenario seed", "seed", "policy", 20261230,
       "Seed for the demand scenarios; same seed reproduces the same OOS rate.", min=0, max=2147483647,
       kind="int"),
    # ---------------------------------------------------------------- technical constants (not editable)
    _p("ma_window", G_ADV, "MA4 window", "weeks", "constant", 4,
       "Trailing weeks averaged by the MA4 baseline.", editable=False, source="constant", kind="int"),
    _p("week_min", G_ADV, "First planning week", "week", "constant", 1,
       "Planning weeks are indices 1..52; there is no calendar mapping.", editable=False, source="constant",
       kind="int"),
    _p("week_max", G_ADV, "Last planning week", "week", "constant", 52,
       "Horizons are clipped at this week and raise HORIZON_CLIPPED.", editable=False, source="constant",
       kind="int"),
    _p("horizon_cap", G_ADV, "Horizon cap", "weeks", "constant", 52,
       "Maximum horizon length; same as week_max.", editable=False, source="constant", kind="int"),
    _p("max_safety_weeks", G_ADV, "Maximum safety weeks searched", "weeks", "constant", 52,
       "Upper bound of the safety-week search in recommend_safety.", editable=False, source="constant",
       kind="int"),
    _p("fold_grid", G_ADV, "Walk-forward fold grid", "weeks", "constant", "26,30,34,38,42,46",
       "Training end weeks T for the forecast walk-forward; each fold validates T+1..T+4.",
       editable=False, source="constant", kind="text"),
    _p("validation_weeks", G_ADV, "Validation window per fold", "weeks", "constant", 4,
       "Held-out weeks after each training end week.", editable=False, source="constant", kind="int"),
    _p("tail_holdout_weeks", G_ADV, "Tail holdout weeks", "weeks", "constant", "51-52",
       "Weeks that can be scored as a separate tail holdout instead of inside the fold grid.",
       editable=False, source="constant", kind="text"),
    _p("lgbm_n_estimators", G_ADV, "LightGBM trees", "trees", "constant", 120,
       "Candidate model hyperparameter (read from the model version, default here).",
       editable=False, source="constant", kind="int"),
    _p("lgbm_learning_rate", G_ADV, "LightGBM learning rate", "ratio", "constant", 0.08,
       "Candidate model hyperparameter.", editable=False, source="constant"),
    _p("lgbm_num_leaves", G_ADV, "LightGBM leaves", "leaves", "constant", 31,
       "Candidate model hyperparameter.", editable=False, source="constant", kind="int"),
    _p("lgbm_min_child_samples", G_ADV, "LightGBM min child samples", "rows", "constant", 20,
       "Candidate model hyperparameter.", editable=False, source="constant", kind="int"),
    _p("lgbm_random_state", G_ADV, "LightGBM random state", "seed", "constant", 20261230,
       "Candidate model hyperparameter.", editable=False, source="constant", kind="int"),
    _p("lgbm_min_train_rows", G_ADV, "LightGBM minimum training rows", "rows", "constant", 8,
       "Below this many training rows the candidate is not fitted and falls back to MA4.",
       editable=False, source="constant", kind="int"),
    _p("lgbm_scope", G_ADV, "LightGBM training scope", "per_sku / pooled", "constant", "per_sku",
       "Whether the candidate is fitted per SKU or pooled across SKUs (recorded on the model version).",
       editable=False, source="constant", kind="text"),
    _p("lgbm_use_brand", G_ADV, "LightGBM: brand feature", "bool", "constant", False,
       "Adds the brand code as a feature (useful for a pooled candidate; default off keeps an existing "
       "per-SKU candidate unchanged).", kind="bool", editable=False, source="constant"),
    _p("lgbm_use_promo_age", G_ADV, "LightGBM: promotion-block age feature", "bool", "constant", False,
       "Adds the length of the promotion block ending at the previous week (lagged only; the target "
       "week's own promotion flag is never a feature).", kind="bool", editable=False, source="constant"),
    _p("lgbm_intervals", G_ADV, "LightGBM: quantile intervals", "bool", "constant", False,
       "Fits P10/P50/P90 quantile models; the point forecast is P50 and the evaluation reports the "
       "empirical coverage of the P10-P90 interval.", kind="bool", editable=False, source="constant"),
    _p("scenario_sigma", G_ADV, "Scenario spread source", "text", "constant", "band",
       "Demand scenario multiplier is Normal(1, band).", editable=False, source="constant", kind="text"),
    _p("lead_fallback_days", G_ADV, "Lead-time fallback", "days", "constant", 7,
       "Used only when a master row has no valid lead time; the line is tagged fallback and DATA_INVALID.",
       editable=False, source="constant", kind="int"),
    _p("case_pack_fallback", G_ADV, "Case-pack fallback", "units", "constant", 1,
       "Used only when Split x Inner is invalid; the line is tagged fallback and DATA_INVALID.",
       editable=False, source="constant", kind="int"),
    _p("decision_folds", G_ADV, "Decision backtest folds", "weeks", "constant", "26,30,34,38,42,46",
       "Decision weeks t_k of the stocking-behaviour backtest.", editable=False, source="constant",
       kind="text"),
    _p("decision_h_eval", G_ADV, "Decision backtest horizon", "weeks", "constant", 8,
       "Weeks simulated forward with actual sales after each decision week.", editable=False,
       source="constant", kind="int"),
    _p("model_gate_bias_tolerance_pct", G_ADV, "Model publish: bias tolerance", "%", "constant", 10.0,
       "A candidate model can be published only when |pooled bias| is within this many percent.",
       editable=False, source="constant"),
    _p("model_gate_tolerance_slack_pct", G_ADV, "Model publish: tolerance slack vs MA4", "%", "constant", 5.0,
       "A candidate can be published only when the coverage tolerance it needs to reach the service target "
       "is no wider than MA4's tolerance by more than this many percent. The coverage tolerance is an "
       "accuracy measure; it is never the policy band b (which sets the ordering buffer).",
       editable=False, source="constant"),
    _p("max_body_mb", G_ADV, "HTTP request size limit", "MB", "constant", 64,
       "Flask MAX_CONTENT_LENGTH for the local API.", editable=False, source="constant", kind="int"),
    _p("port", G_ADV, "Local port", "port", "constant", 8535,
       "Default port of the localhost workbench launcher.", editable=False, source="constant", kind="int"),
    _p("engine_version", G_ADV, "Planning engine version", "text", "constant", "2026.12.31",
       "Stamped on every plan run; a stored run without the current version is flagged stale and "
       "should be recalculated before approving or exporting.", editable=False, source="constant", kind="text"),
]

BY_KEY = {p["key"]: p for p in REGISTRY}
GROUPS = [G_DEMAND, G_COST, G_ORDER, G_ADV]
CONSTANT = {p["key"]: p["default"] for p in REGISTRY if p["source"] == "constant"}


def policy_defaults() -> dict:
    """Nested policy defaults (flat dotted keys -> nested dicts)."""
    out: dict = {}
    for p in REGISTRY:
        if p["source"] != "policy":
            continue
        key = p["key"]
        if "." in key:
            group, sub = key.split(".", 1)
            out.setdefault(group, {})[sub] = p["default"]
        else:
            out[key] = p["default"]
    return out


def spec(key: str) -> dict:
    return BY_KEY[key]


def values_from_policy(params: dict) -> dict:
    """Flatten a policy params dict into registry key -> value (for UI rendering)."""
    out = {}
    for p in REGISTRY:
        if p["source"] != "policy":
            continue
        key = p["key"]
        if "." in key:
            group, sub = key.split(".", 1)
            out[key] = (params.get(group) or {}).get(sub)
        else:
            out[key] = params.get(key)
    return out


def defaults_payload() -> list[dict]:
    return [dict(p) for p in REGISTRY]
