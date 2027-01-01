"""Optional upstream bridge. Reuse 03 rules and 05 loads on the same opening stock."""

import math
from copy import deepcopy
from 集運 import seed, compare
from 成本 import account


def upstream(raw, data, rows, c, caps, a, version, separate):
    from 供應方案 import assemble

    master = assemble(data, {k: v for k, v in c.items() if k != "source"}, {})[0]
    ids = [x["sku"] for x in raw["lines"]]
    if any(
        not master[k].get("boxes")
        or not master[k].get("pack")
        or master[k]["pack"] != rows[k]["pack"]
        for k in ids
    ):
        raise ValueError("master")
    # A confirmed second source must already be bound to this SKU by 04.
    reference = deepcopy(raw)
    defaults = seed(master, ids, c, caps)["lines"]
    for line, orig in zip(reference["lines"], defaults):
        for k in (
            "price",
            "pack",
            "supplier",
            "coo",
            "cap",
            "moq",
            "mov",
            "order",
            "boxes",
            "ready",
            "travel",
        ):
            line[k] = orig[k]

    def separate_cost(params, current):
        output = compare(params, current, data[1], c, caps)
        p = next((p for p in output["plans"] if p["id"] == "separate-20ft"), None)
        if not p:
            raise ValueError("no 20ft")
        return account(p, params, current, data[1], c, a, version)

    baseline = separate_cost(reference, master)
    switch = deepcopy(raw)
    for line, orig in zip(switch["lines"], defaults):
        line.update(
            order=orig["order"],
            boxes=orig["boxes"],
            travel=1,
            ready=orig["order"] + rows[line["sku"]]["lead"] - 1,
        )
    source_cost = separate_cost(switch, rows)
    dates = deepcopy(raw)
    for line, orig in zip(dates["lines"], defaults):
        line["boxes"] = orig["boxes"]
    date_cost = separate_cost(dates, rows)
    minimum = deepcopy(dates)
    for line in minimum["lines"]:
        k = line["sku"]
        # Isolate only the change in the item minimum applied to the original rounded need.
        rounded = master[k]["rounded"]
        line["boxes"] = max(
            rounded,
            c["itemQ"],
            math.ceil(c["itemV"] / (line["price"] * line["pack"]) - 1e-9),
        )
    min_cost = separate_cost(minimum, rows)
    return baseline, [
        ("supplier", source_cost),
        ("orderDate", date_cost),
        ("minimum", min_cost),
        ("adjust", separate),
    ]
