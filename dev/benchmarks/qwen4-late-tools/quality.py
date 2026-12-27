"""Paired synthetic decisions. No functions are executed."""

import json
import random
import uuid

groups = [
    "similar",
    "core",
    "nested",
    "two_loads",
    "delayed",
    "abstain",
    "multiple_fields",
    "range",
    "near_names",
    "enum",
]


def plan():
    order = random.Random(401)
    rows = []
    for group in groups:
        flips = [0, 1] * 5
        order.shuffle(flips)
        for j, flip in enumerate(flips):
            rows.append(dict(id=group + "-" + str(j), group=group, j=j, first=flip))
    order.shuffle(rows)
    return rows


def exchange(index, tools):
    data = json.dumps({"loaded": [d["function"]["name"] for d in tools]})
    return [
        dict(
            role="assistant",
            content="",
            tool_calls=[
                dict(
                    type="function",
                    id="cl" + str(index),
                    function=dict(
                        name="load_tools",
                        arguments=json.dumps({"group": "records" + str(index)}),
                    ),
                )
            ],
        ),
        dict(role="tool", tool_call_id="cl" + str(index), content=data),
    ]


def requests(t, tool):
    g, j = t["group"], t["j"]
    loc = [
        "Brno",
        "Lyon",
        "Porto",
        "Oslo",
        "Nara",
        "York",
        "Kyoto",
        "Bath",
        "Delhi",
        "Dalian",
    ][j]
    rid = "A" + str(410 + 17 * j)
    day = "2027-02-" + str(j + 10)
    bin_id = "L" + str(j + 3)
    code = 307 + 13 * j
    load = tool("load_tools", "Load a group of functions.", {"group": "string"})
    status = tool(
        "order_status",
        "Get the current shipping status of a single order.",
        {"order_id": "string"},
    )
    hist = tool(
        "order_status_history",
        "Return the full history of shipping statuses for one order.",
        {"order_id": "string"},
    )
    core = [
        load,
        status,
        tool(
            "catalog_price",
            "Read the unit price, not the stock level.",
            {"sku": "string"},
        ),
    ]
    stock = tool(
        "catalog_stock",
        "Read available stock quantity by warehouse and SKU.",
        {"warehouse": "string", "sku": "string"},
    )
    extra = [
        hist,
        stock,
        tool("order_notes", "Read comments for an order.", {"order_id": "string"}),
        tool(
            "shipment_cost",
            "Read actual shipping cost for one order.",
            {"order_id": "string"},
        ),
    ]
    if g in ["similar", "core", "two_loads", "delayed"]:
        history = g == "similar" or g in ["two_loads", "delayed"] and j % 2 == 0
        ask = (
            (
                "列出订单 " + rid + " 的全部物流状态变更记录。"
                if j % 2
                else "Get the complete shipment status history for order " + rid + "."
            )
            if history
            else (
                "只查询订单 " + rid + " 目前的物流状态。"
                if j % 2
                else "Look up the current shipping status for order " + rid + " only."
            )
        )
        name = "order_status_history" if history else "order_status"
        args = {"order_id": rid}
    if g == "nested":
        f = tool(
            "shipment_quote",
            "Estimate a shipping fee for a planned shipment.",
            {"destination": "object", "mass_kg": "integer"},
        )
        f["function"]["parameters"]["properties"]["destination"] = dict(
            type="object",
            properties=dict(city={"type": "string"}, zone={"type": "integer"}),
            required=["city", "zone"],
            additionalProperties=False,
        )
        extra.append(f)
        ask = f"Quote a new delivery to {loc}, zone {j + 1}, weighing {j + 3} kg."
        name = "shipment_quote"
        args = dict(destination=dict(city=loc, zone=j + 1), mass_kg=j + 3)
    if g == "abstain":
        ask = f"Do not look up the order. Echo the following identifier exactly with no punctuation or extra text: {rid}"
        name = None
        args = rid
    if g == "multiple_fields":
        ask = f"仓库 {bin_id} 中 SKU 为 {rid} 的可用库存是多少？"
        name = "catalog_stock"
        args = {"sku": rid, "warehouse": bin_id}
    if g == "range":
        end = "2027-02-" + str(18 + j)
        extra.extend(
            [
                tool(
                    "orders_by_period",
                    "List orders with inclusive start and end date in ISO format and a city.",
                    {"start": "string", "end": "string", "city": "string"},
                ),
                tool(
                    "orders_by_day",
                    "List orders on just one day.",
                    {"date": "string", "city": "string"},
                ),
            ]
        )
        ask = f"List orders for {loc} from {day} through {end} inclusive."
        name = "orders_by_period"
        args = dict(start=day, end=end, city=loc)
    if g == "near_names":
        extra.extend(
            [
                tool(
                    "ticket_comments",
                    "Read comments for a support ticket by numeric ID.",
                    {"id": "integer"},
                ),
                tool(
                    "ticket_comment_count",
                    "Get only the number of comments on a support ticket.",
                    {"id": "integer"},
                ),
            ]
        )
        ask = f"Get only the number of comments on support ticket {code}."
        name = "ticket_comment_count"
        args = dict(id=code)
    if g == "enum":
        f = tool(
            "export_preview",
            "Preview a report in the chosen file format without writing files.",
            {"report_id": "integer", "format": "string", "include_header": "boolean"},
        )
        f["function"]["parameters"]["properties"]["format"]["enum"] = [
            "csv",
            "tsv",
            "json",
        ]
        extra.append(f)
        fmt = ["csv", "tsv", "json"][j % 3]
        header = "with" if j % 2 else "without"
        ask = f"Preview report {code} as {fmt.upper()} {header} a header."
        name = "export_preview"
        args = dict(report_id=code, format=fmt, include_header=bool(j % 2))
    rng = random.Random(t["id"])
    if g != "two_loads":
        rng.shuffle(extra)
    batches = [extra[:2], extra[2:]] if g == "two_loads" else [extra]
    base = [
        dict(
            role="system",
            content="Use one available function for a data request. If no lookup is needed, reply directly. Loaded functions are available immediately. Never fabricate results.",
        ),
        dict(
            role="user",
            content=ask if g != "delayed" else "Prepare order lookup tools.",
        ),
    ]
    requests = {}
    for side in ["top", "inline"]:
        messages = base.copy()
        for i, batch in enumerate(batches):
            messages.extend(exchange(i, batch))
            if side == "inline":
                messages.append(dict(role="system", tools=batch))
        if g == "delayed":
            for q, a in [
                ("Ready.", "What is 6 plus 3?"),
                ("9", "Remember the label blue."),
                ("OK", ask),
            ]:
                messages.extend(
                    [dict(role="assistant", content=q), dict(role="user", content=a)]
                )
        requests[side] = dict(
            model="qwen4",
            messages=messages,
            tools=core + extra if side == "top" else core,
            tool_choice="auto",
            max_tokens=256,
            temperature=0,
            reasoning_effort="none",
            cache_salt=uuid.uuid4().hex,
        )
    return name, args, requests


def measure(t, api, invoke, tool, key, tokens):
    name, args, req = requests(t, tool)
    order = ["inline", "top"] if t["first"] else ["top", "inline"]
    out = dict(group=t["group"], expected=[name, args], order=order)
    for side in order:
        msg, m = invoke(req[side])
        calls = key(msg)
        content = (msg.get("content") or "").strip()
        picked = (len(calls) == 1 and calls[0][0] == name) if name else not calls
        exact = (
            (
                json.dumps(calls[0][1], sort_keys=True)
                == json.dumps(args, sort_keys=True)
            )
            if name and picked
            else (not name and content == args)
        )
        ok = picked and exact and m["finish"] == ("tool_calls" if name else "stop")
        out[side] = dict(**m, calls=calls, text=content, ok=ok, picked=picked)
    return out
