# Qwen4 late tool declarations on Splash

Synthetic tests for [incoai/splash#1542](https://github.com/incoai/splash/pull/1542). The scripts call a local server. No external tool runs. This directory contains synthetic inputs and outputs only.

The long-context test measured a large reduction in time to first token. The decision probes also found a failure mode with repeated tool loads. Both matter when deciding whether a client should opt in.

## Long-context results

| First prompt | Pairs | Median TTFT, top-level | Median TTFT, inline | Median paired saving | Inline cache fraction |
| --- | ---: | ---: | ---: | ---: | ---: |
| 64K | 15 | 33.57 s | 2.26 s | 30.72 s | 98.77% |
| 96K | 15 | 57.24 s | 2.45 s | 54.29 s | 99.18% |

![Time to first token for 64K and 96K histories](latency.svg)

Inline was faster in all 30 pairs. Each arm went first 15 times. All 24 pairs with normal memory pressure at both sampling points also favored inline. The slowest top-level follow-up at 64K took 81.81 s, including 7.56 s of memory-claim wait. It is included.

In this isolated workload, top-level reused zero tokens. Inline reused 2,456,640 of 2,481,136 follow-up tokens. Fresh follow-up input fell from 2,478,406 to 24,496 tokens after including the added declaration overhead. Ordinary servers can hit older cache entries. Do not extrapolate the zero baseline to production.

The first prompt was 65,536 or 65,537 tokens at 64K and 98,304 at 96K. Median paired savings are computed before pooling, so they can differ from subtracting the two median times. See [breakdown by tool count](by-tools.csv), [timing pairs](trials/perf.jsonl), [decision pairs](trials/quality.jsonl) and [all failures](failures.csv).

## Results from the decision probes

The top-level arm matched the expected decision in 81/100 cases. The inline arm matched in 73/100. Both passed 71, only top-level passed 10, only inline passed 2, and both missed 17. The direction held for both run orders (41/50 vs 36/50 with top-level first, 40/50 vs 37/50 with inline first).

| Fixture | Top-level correct | Inline correct | Observed behavior |
| --- | ---: | ---: | --- |
| Two successive loads | 5/10 | 0/10 | Inline produced a third loader call in all ten. |
| Existing tool with a new similar option | 5/10 | 1/10 | Inline selected the new history tool nine times when current status was requested. |
| Abstain | 1/10 | 2/10 | Both often used a tool despite an explicit request to echo a string. |
| Remaining seven groups | 70/70 | 70/70 | Includes nested parameters, an enum and a delayed invocation. |

The concrete issue is easy to isolate. In two_loads-6, the user needs the entire shipment history for A512. The first loader result already includes order_status_history. After the second group is available, top-level selects order_status_history and inline asks for a third group, records2. No third group was requested. In the existing-tool cases a similar recent declaration can also displace the initial one. The fixtures do not establish the cause.

These results justify testing the exact tool patterns used by a client before switching it to inline declarations. They do not imply an eight-point loss on arbitrary agent tasks.

## How to interpret the comparison

Both arms use a single PR server, the official 1.9.2 engine, and the same local Qwen4-35B-A3B-Uncensored AD-IQ4_XS weights and DFlash2 draft. The machine is an Apple M6 with 32 GB. The server uses NVFP4 KV, one request at a time, a 128 Ki token context limit, and a fresh 1 GiB disk cache on each startup. Generation uses automatic tool choice, temperature zero, reasoning effort none and the engine's automatic verify-rows setting. Greedy output can still vary. No learning patch is active.

The PR server uses commit f95d8246075e8a58ffdf303af111edd345826a48. The top-level arm includes all definitions in the initial tool list. The inline arm appends them in later system messages. We checked token IDs offline for every case. Splash 1.9.2 renders later tool definitions at the top. Its output matches the top-level arm in the PR server. The same-process comparison avoids restarting between arms. It measures tool placement only.

## Quality

The 100 decisions are ten variations of each of ten scenarios. Several scenarios reuse the same scaffolding. These are targeted failure probes, with correlated outcomes. The aggregate score depends on their mixture. Each pair uses two independent cache salts. Within each scenario, five start with each arm. The first 18 pairs used an 18 GiB cap and the rest used 16 GiB after yielding to other work. Both sides of each pair use the same cap.

The model receives a scripted call and result for a loader. It must pick the right function and supply all arguments exactly, or abstain and echo a specified ID. We require the matching finish reason. Output is capped at 256 tokens. See quality.csv for counts and failures.csv for each disagreement or shared failure. Calls are scored without running them. This does not measure task completion.

Two deliberately difficult situations deserve context. In two_loads, the transcript already contains two numbered loader calls. The pattern can encourage a third. In abstain, an earlier scripted loader call contradicts a request to avoid lookup. This probes recovery from an unnecessary load. The core cases also include an unnecessary loader call.

## Performance

This report covers 64K and 96K histories only. The first pass covered seven lengths. After that pass the benchmark scope was narrowed to long contexts. The 15 shorter first-pass pairs are excluded, and their remaining repeats were cancelled. Each retained length is crossed with 1, 5 and 20 new functions and five repetitions. A seeded schedule varies case order and alternates which arm goes first across repetitions. Each sequence has a fresh random salt and a shared cold first request. A scripted loader exchange precedes both follow-ups. An earlier branch can affect cache residency. Inspect the order field to separate the two directions. Three pilot cases with uniform padding are also excluded from the matrix. The measured matrix uses numbered log lines and padding. Incomplete pairs interrupted by other local workloads were discarded and restarted with fresh salts. All completed pairs at the two selected lengths are included. The 1 GiB disk cache reached its quota in some runs. Memory pressure varies and timing ratios are machine specific. All measured performance requests generate only one token to isolate time to first token. Separate quality cases measure complete output.

TTFT is server time to the first token. Wall time is a non-streaming client round trip. The cache fraction weights by prompt length. Fresh equals prompt tokens minus actual cached tokens. Paired savings use top minus inline for each case. A pooled median for a length includes all three tool counts. Full prompt retention and actual cache hits are different metrics. Inline declarations add 91 prompt tokens per batch on this tokenizer.

## Recompute the summaries

Use Python 3.11 or newer from this directory.

    python3 summarize.py
    python3 figure.py
    python3 check_templates.py

## Repeat locally

Use a fresh directory with just these Python scripts. Set STOCK to the extracted macOS Splash 1.9.2 release directory, MODEL to a resolved Qwen4 model directory including its tokenizer and draft, and REPO to a local Splash checkout containing the PR commit.

    mkdir patched
    git -C "$REPO" archive f95d8246075e8a58ffdf303af111edd345826a48 server install | tar -xf - -C patched
    for src in "$STOCK" "$PWD/patched"; do
        PYTHONPATH="$src:$PWD" HF_HUB_OFFLINE=1 "$STOCK/python/bin/python3" -P equivalence.py "$STOCK" "$PWD/patched" "$MODEL" quality
    done
    python3 runner.py "$STOCK" "$PWD/patched" "$MODEL" quality --port 20001
    python3 runner.py "$STOCK" "$PWD/patched" "$MODEL" perf --port 20002
    python3 check_templates.py
    python3 summarize.py
    python3 figure.py

The default cap is 16 GiB. Allow ample unified memory and more than 11 GiB free disk. The driver checks a local Splash service on port 9931 before each request and stops for an active or resident instance. Resume a partial run with a different free port. Completed pairs are skipped. Use a separate output directory for a fresh experiment.
