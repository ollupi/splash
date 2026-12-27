import json
from pathlib import Path

top = json.load(open("top_level.json"))
inline = json.load(open("in_place.json"))
assert top.keys() == inline.keys() and len(top) == 130
assert all(v[2] == v[3] == inline[k][2] != inline[k][3] for k, v in top.items())
print("Template equivalence:", len(top))
for group in ["quality", "perf"]:
    p = Path("trials", group + ".jsonl")
    if not p.exists():
        continue
    r = [json.loads(l) for l in p.read_text().splitlines()]
    print(
        group,
        len(r),
        "matching lengths",
        sum(
            [x[k]["prompt"] for k in ["top", "inline"]] == inline[x["id"]][:2]
            for x in r
        ),
    )

    assert all([x[k]["prompt"] for k in ["top", "inline"]] == inline[x["id"]][:2] for x in r)
