from math import ceil, isfinite
from fractions import Fraction
from decimal import Decimal


def check(*values, integer=True):
    for n in values:
        if (
            not isinstance(n, (int, float))
            or not isfinite(n)
            or n < 0
            or (integer and n != int(n))
        ):
            raise ValueError("数量必须为非负有限数，箱数、周次和件数参数必须为整数")


def _demand_fn(rate):
    """Accept a scalar rate, a list (index 0 = week 1) or a dict {week: qty}."""
    if isinstance(rate, dict):
        table = {}
        for w, v in rate.items():
            check(w, v, integer=False)
            if int(w) != w or not 1 <= int(w) <= 52:
                raise ValueError("周次必须为 1..52")
            table[int(w)] = Decimal(str(v))
        zero = Decimal(0)
        return lambda w: table.get(w, zero)
    if isinstance(rate, (list, tuple)):
        for v in rate:
            check(v, integer=False)
        table = [Decimal(str(v)) for v in rate]
        zero = Decimal(0)
        return lambda w: table[w - 1] if 1 <= w <= len(table) else zero
    check(rate, integer=False)
    value = Decimal(str(rate))
    return lambda w: value


def plan(
    rate, stock, reserved, days, review, buffer, units, pack, receipts, override=None,
    start_week=1, horizon_weeks=None, lost_sales=False,
):
    """Weekly demand core shared by the audited demo and the planning service.

    Backward compatible: scalar ``rate`` keeps the original backorder-style
    ledger. Vector ``rate`` plus ``lost_sales=True`` gives the lost-sales ledger
    used by 補貨決策服務 (closing never negative, ``流失`` per week).
    """
    demand = _demand_fn(rate)
    check(stock, reserved, days, review, buffer, units, pack)
    if reserved > stock or not pack or not review or (buffer and units):
        raise ValueError("检查预留、包装、复核周期，安全库存只能选周或件")
    check(start_week, horizon_weeks or 0)
    if not 1 <= start_week <= 52 or (horizon_weeks and not start_week <= horizon_weeks <= 52):
        raise ValueError("周次必须为 1..52")
    lead = ceil(days / 7)
    h = lead + review + buffer
    incoming = {}
    seen = set()
    for ref, kind, status, w, q in receipts:
        if kind == "ADJUST":
            # signed stock adjustment: qty may be negative; week and value must be finite
            if not isinstance(q, (int, float)) or not isfinite(q) or q == 0:
                raise ValueError("调整数量必须为非零有限数")
            check(w)
        else:
            check(w, q)
        if (
            not ref
            or ref in seen
            or not w
            or kind not in ("PO", "GIT", "RECEIPT", "ADJUST")
            or status not in ("实际", "预计", "模拟")
        ):
            raise ValueError("到货编号重复或到货记录无效")
        seen.add(ref)
        incoming[w] = incoming.get(w, 0) + q
    window_end = min(52, start_week + h - 1) if horizon_weeks else start_week + h - 1
    timely = sum(q for w, q in incoming.items() if start_week <= w <= window_end)
    available = Decimal(str(stock - reserved))
    demand_total = sum((demand(w) for w in range(start_week, window_end + 1)), Decimal(0))
    raw = demand_total + Decimal(str(units)) - available - Decimal(str(timely))
    cases = ceil(max(raw, Decimal(0)) / Decimal(str(pack)))
    final = cases if override is None else override
    check(final)
    net = available
    risk = None
    rows = []
    last = horizon_weeks or max(13, start_week + h - 1, max(incoming, default=0))
    for w in range(start_week, last + 1):
        arrivals = Decimal(str(incoming.get(w, 0)))
        d = demand(w)
        if lost_sales:
            available_w = net + arrivals
            closing = max(Decimal(0), available_w - d)
            lost = max(Decimal(0), d - available_w)
            if lost > 0 and risk is None:
                risk = w
        else:
            closing = net + arrivals - d
            lost = Decimal(0)
            if closing < 0 and risk is None:
                risk = w
        rows.append(
            dict(
                周=w,
                期初=float(net),
                到货=float(arrivals),
                需求=float(d),
                期末=float(closing),
                含新单=float(closing + (Decimal(str(final)) * Decimal(str(pack)) if w >= start_week + lead else 0)),
                流失=float(lost),
            )
        )
        net = closing
    return dict(
        交期周=lead,
        计划周=h,
        需求=float(demand_total),
        安全件=units,
        可用=float(available),
        及时到货=timely,
        原始件=float(raw),
        建议箱=cases,
        建议件=cases * pack,
        最终箱=final,
        最终件=final * pack,
        缺货周=risk,
        最迟下单周=risk - lead if risk else None,
        明细=rows,
        窗口末周=window_end,
    )
