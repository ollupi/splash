"""Summarize completed synthetic pairs, including all regressions."""

import csv
import json
import statistics as st
from collections import defaultdict
from pathlib import Path


def rows(name):
    p = Path("trials", name + ".jsonl")
    ds = [json.loads(x) for x in p.read_text().splitlines() if x] if p.exists() else []
    assert len(ds) == len(set(d["id"] for d in ds))
    for d in ds:
        for side in ["top", "inline"]:
            t = d[side]
            assert t["prompt"] == t["cached"] + t["fresh"]
            assert 0 < t["ttft_ms"] <= t["wall_ms"] + 1
    return ds


def write(file, ds):
    if not ds:
        return
    with open(file, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(ds[0]))
        w.writeheader()
        w.writerows(ds)


def score(ds):
    s = dict(n=len(ds))
    for k in ["top", "inline"]:
        s[k + "_correct"] = sum(d[k]["ok"] for d in ds)
        s[k + "_selection"] = sum(d[k]["picked"] for d in ds)
        s[k + "_reload"] = sum(
            any(c[0] == "load_tools" for c in d[k]["calls"]) for d in ds
        )
        s[k + "_length_limit"] = sum(d[k]["finish"] == "length" for d in ds)
    s["both"] = sum(d["top"]["ok"] and d["inline"]["ok"] for d in ds)
    s["top_only"] = s["top_correct"] - s["both"]
    s["inline_only"] = s["inline_correct"] - s["both"]
    s["neither"] = len(ds) - s["both"] - s["top_only"] - s["inline_only"]
    return s


def perf(ds):
    r = dict(n=len(ds))
    for side in ["top", "inline"]:
        a = [d[side] for d in ds]

        def med(k):
            return round(st.median(m[k] for m in a), 3)

        def total(k):
            return sum(m[k] for m in a)

        r.update(
            {
                side + "_" + k: v
                for k, v in dict(
                    ttft_ms=med("ttft_ms"),
                    wall_ms=med("wall_ms"),
                    cached=total("cached"),
                    prompt=total("prompt"),
                    fresh=total("fresh"),
                    hit_pct=round(100 * total("cached") / total("prompt"), 2),
                ).items()
            }
        )
    r["faster"] = sum(d["top"]["ttft_ms"] > d["inline"]["ttft_ms"] for d in ds)
    r["median_saved_ms"] = round(
        st.median(d["top"]["ttft_ms"] - d["inline"]["ttft_ms"] for d in ds), 3
    )
    r["median_ratio"] = round(
        st.median(d["top"]["ttft_ms"] / d["inline"]["ttft_ms"] for d in ds), 3
    )
    r["net_fresh_reduction_pct"] = round(
        100 * (1 - r["inline_fresh"] / r["top_fresh"]), 2
    )
    return r


def summary():
    q = rows("quality")
    if q:
        groups = sorted(set(x["group"] for x in q))
        write(
            "quality.csv",
            [dict(group="all", **score(q))]
            + [
                dict(group=g, **score([d for d in q if d["group"] == g]))
                for g in groups
            ],
        )
        failed = []
        for d in q:
            if not all(d[k]["ok"] for k in ["top", "inline"]):
                row = dict(id=d["id"], expected=json.dumps(d["expected"]))
                for k in ["top", "inline"]:
                    row[k + "_ok"] = d[k]["ok"]
                    row[k + "_calls"] = json.dumps(d[k]["calls"])
                    row[k + "_text"] = json.dumps(d[k]["text"])
                failed.append(row)
        write("failures.csv", failed)
        print("quality", score(q))
    p = rows("perf")
    if p:
        groups = defaultdict(list)
        for d in p:
            assert d["prime"]["cached"] == 0
            groups[(d["k"], d["n"])].append(d)
        write(
            "by-tools.csv",
            [dict(k=k, tools=n, **perf(v)) for (k, n), v in sorted(groups.items())],
        )
        write(
            "by-length.csv",
            [
                dict(k=k, **perf([d for d in p if d["k"] == k]))
                for k in sorted(set(d["k"] for d in p))
            ],
        )
        print("perf", perf(p))
        for k in ["inline", "top"]:
            part = [d for d in p if d["order"][0] == k]
            if part:
                print(k + " first", len(part), perf(part)["faster"])


if __name__ == "__main__":
    summary()
