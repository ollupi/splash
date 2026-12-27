import json
import random
import uuid


def plan():
    rng = random.Random(1542)
    cells = [(k, n) for k in (1, 4, 8, 16, 32, 64, 96) for n in (1, 5, 20)]
    first = {c: rng.randrange(2) for c in cells}
    for rep in range(5):
        rng.shuffle(cells)
        if not rep:
            cells.sort(key=lambda c: c[0] > 8)
        # Preserve the preassigned order and seed for the long-context subset.
        for k, n in cells:
            if k not in (64, 96):
                continue
            yield dict(
                id=f"{k}k-{n}-{rep}", k=k, n=n, rep=rep, first=(first[k, n] + rep) % 2
            )


def measure(task, api, invoke, tool, key, tokens):
    k, n, rep = task["k"], task["n"], task["rep"]
    load = tool("load_tools", "Load lookup tools.", {"group": "string"})
    defs = [
        tool(
            "query_table_" + str(i),
            "Look up a record in table " + str(i) + ".",
            {"record_id": "string"},
        )
        for i in range(n)
    ]
    tail = "\nLook up item R124 in table 0."
    b = dict(
        model="qwen4",
        cache_salt=uuid.uuid4().hex,
        temperature=0,
        reasoning_effort="none",
        max_tokens=1,
        tool_choice="auto",
        tools=[load],
        messages=[
            dict(role="system", content="Use the lookup tools."),
            dict(
                role="user",
                content="Reference entries for run " + str(rep) + "." + tail,
            ),
        ],
    )
    size = 1024 * k - len(tokens(b))
    start = b["messages"][1]["content"][: -len(tail)]
    # Use varied, deterministic log lines. Fit precisely using a short tail.
    lines = "".join(
        f"Row {i}: batch {i % 97}, depot {i % 11}, count {(i * 17 + rep) % 1009}.\n"
        for i in range(size // 22)
    )
    b["messages"][1]["content"] = start + lines + tail
    gap = k * 1024 - len(tokens(b))
    if gap < 0:
        lines = lines[: int(len(lines) * size / (size - gap) * 0.996)]
        b["messages"][1]["content"] = start + lines + tail
        gap = k * 1024 - len(tokens(b))
    assert gap >= 0
    b["messages"][1]["content"] = start + lines + " data" * gap + tail
    a = dict(
        role="assistant",
        content="",
        tool_calls=[
            dict(
                id="load1",
                type="function",
                function=dict(name="load_tools", arguments='{"group":"lookup"}'),
            )
        ],
    )
    m = b["messages"] + [
        a,
        dict(
            role="tool",
            tool_call_id="load1",
            content=json.dumps(dict(loaded=[d["function"]["name"] for d in defs])),
        ),
    ]
    req = {
        "top": dict(b, tools=[load, *defs], messages=m),
        "inline": dict(b, messages=[*m, dict(role="system", tools=defs)]),
    }
    order = ["inline", "top"] if task["first"] else ["top", "inline"]
    _, p = invoke(b)
    assert p["cached"] == 0 and abs(p["prompt"] - 1024 * k) < 10, p
    r = dict(**task, prime=p, order=order)
    for side in order:
        _, q = invoke(req[side])
        state = api("/status")
        r[side] = dict(
            **q, pressure=state["memory_pressure"], thermal=state["thermal_state"]
        )
    return r
