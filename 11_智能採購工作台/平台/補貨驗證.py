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


def plan(
    rate, stock, reserved, days, review, buffer, units, pack, receipts, override=None
):
    check(rate, integer=False)
    check(stock, reserved, days, review, buffer, units, pack)
    if reserved > stock or not pack or not review or (buffer and units):
        raise ValueError("检查预留、包装、复核周期，安全库存只能选周或件")
    lead = ceil(days / 7)
    h = lead + review + buffer
    incoming = {}
    seen = set()
    for ref, kind, status, w, q in receipts:
        check(w, q)
        if (
            not ref
            or ref in seen
            or not w
            or kind not in ("PO", "GIT")
            or status not in ("实际", "预计", "模拟")
        ):
            raise ValueError("到货编号重复或到货记录无效")
        seen.add(ref)
        incoming[w] = incoming.get(w, 0) + q
    timely = sum(q for w, q in incoming.items() if w <= h)
    available = stock - reserved
    rate = Decimal(str(rate))
    raw = rate * h + units - available - timely
    cases = ceil(max(raw, 0) / pack)
    final = cases if override is None else override
    check(final)
    net = available
    risk = None
    rows = []
    for w in range(1, max(13, h, max(incoming, default=0)) + 1):
        arrivals = incoming.get(w, 0)
        closing = net + arrivals - rate
        if closing < 0 and risk is None:
            risk = w
        rows.append(
            dict(
                周=w,
                期初=float(net),
                到货=arrivals,
                需求=rate,
                期末=closing,
                含新单=closing + (final * pack if w > lead else 0),
            )
        )
        net = closing
    return dict(
        交期周=lead,
        计划周=h,
        需求=float(rate * h),
        安全件=units,
        可用=available,
        及时到货=timely,
        原始件=float(raw),
        建议箱=cases,
        建议件=cases * pack,
        最终箱=final,
        最终件=final * pack,
        缺货周=risk,
        最迟下单周=risk - lead if risk else None,
        明细=rows,
    )
