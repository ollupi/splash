"""Run on a Mac with stock Splash 1.9.2 installed, passing the stock runtime, PR source and resolved model directory."""

import argparse
import http.client
import json
import os
import socket
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("stock", type=Path)
ap.add_argument("patch", type=Path)
ap.add_argument("model", type=Path)
ap.add_argument("--port", type=int, default=19976)
ap.add_argument("--out", type=Path, default=Path("trials"))
ap.add_argument("suite", choices=["perf", "quality"])
ap.add_argument("--limit", type=int)
args = ap.parse_args()
out = args.out
out.mkdir(exist_ok=True)


def api(path, body=None, port=None):
    c = http.client.HTTPConnection(
        "127.0.0.1", port or args.port, timeout=4 if port else 360
    )
    try:
        c.request(
            "GET" if body is None else "POST",
            path,
            None if body is None else json.dumps(body),
            {"Content-Type": "application/json"},
        )
        r = c.getresponse()
        v = json.load(r)
        if r.status != 200:
            raise ValueError(v)
        return v
    finally:
        c.close()


def guard():
    import shutil

    if shutil.disk_usage(out).free < 11 * 1024**3:
        raise RuntimeError("Pause for disk space")
    if (out / "STOP").exists():
        raise RuntimeError("Pause for STOP")
    try:
        s = api("/status", port=9931)
    except ConnectionRefusedError:
        return
    if s["active_requests"] or s["memory_actual"]["allocated_bytes"] > 4 * 1024**3:
        raise RuntimeError("Pause for production activity")


def tool(name, description, fields):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": {k: {"type": v} for k, v in fields.items()},
                "required": list(fields),
                "additionalProperties": False,
            },
        },
    }


loader = tool(
    "load_tools",
    'Load the available lookup tools. Pass group "lookup".',
    {"group": "string"},
)


def invoke(body):
    guard()
    start = time.monotonic()
    result = api("/v1/chat/completions", body)
    wall = (time.monotonic() - start) * 1000
    usage, t = result["usage"], result["timings"]
    p, c = usage["prompt_tokens"], usage["prompt_tokens_details"]["cached_tokens"]
    assert t["prompt_n"] + c == p and t["cache_n"] == c
    choice = result["choices"][0]
    lat = result.get("metrics", {}).get("request_latency", {})
    return choice["message"], dict(
        prompt=p,
        cached=c,
        fresh=p - c,
        generated=usage["completion_tokens"],
        wall_ms=round(wall, 3),
        ttft_ms=lat["ttft_ms"],
        prompt_ms=t["prompt_ms"],
        finish=choice["finish_reason"],
    )


def key(m):
    try:
        return [
            (t["function"]["name"], json.loads(t["function"]["arguments"]))
            for t in m.get("tool_calls") or []
        ]
    except (KeyError, TypeError, ValueError):
        return [("invalid", {})]


def tokens(b):
    prompt = api(
        "/apply-template",
        {
            k: v
            for k, v in b.items()
            if k in ("model", "messages", "tools", "reasoning_effort", "cache_salt")
        },
    )["prompt"]
    return api("/tokenize", dict(content=prompt, add_special=False))["tokens"]


def run():
    guard()
    mode = "in_place"
    source = args.patch
    block = args.suite + "-" + str(time.time_ns())
    filename = out / (args.suite + ".jsonl")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", args.port))
    env = dict(
        os.environ,
        PYTHONPATH=str(source.resolve()),
        PYTHONNOUSERSITE="1",
        HF_HUB_OFFLINE="1",
        PYTHONDONTWRITEBYTECODE="1",
    )
    env.pop("SPLASH_LEARNING_DIR", None)
    with (
        tempfile.TemporaryDirectory(dir=out) as cache,
        open(out / (block + ".log"), "w") as log,
    ):
        cmd = [
            str(args.stock / "python/bin/python3"),
            "-u",
            "-P",
            "-m",
            "server.server",
            str(args.model),
            "--model",
            "local/qwen4",
            "--binary",
            str(args.stock / "engine/splash"),
            "--port",
            str(args.port),
            "--max-memory=17179869184",
            "--max-context=131072",
            "--kv-format=nvfp4",
            "--idle-release=120",
            "--max-cache-disk=1073741824",
            "--persistent-cache",
            "--cache-dir=" + str(Path(cache).resolve()),
            "--served-model-name=qwen4",
            "--max-concurrent-requests=1",
        ]
        proc = subprocess.Popen(cmd, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            for _ in range(360):
                guard()
                if proc.poll() is not None:
                    raise RuntimeError(str(proc.returncode))
                try:
                    status = api("/status")
                    if status.get("ready"):
                        break
                except OSError:
                    pass
                time.sleep(0.5)
            else:
                raise TimeoutError()
            assert (
                status["instance"]["pid"] == proc.pid
                and status["chat_template"]["later_tools"] == mode
            ), status["chat_template"]
            print(block, mode, flush=True)
            invoke(
                dict(
                    model="qwen4",
                    cache_salt=uuid.uuid4().hex,
                    messages=[dict(role="user", content="Say ready.")],
                    reasoning_effort="none",
                    temperature=0,
                    max_tokens=12,
                )
            )
            import importlib

            suite = importlib.import_module(args.suite)
            done = (
                {json.loads(line)["id"] for line in filename.read_text().splitlines()}
                if filename.exists()
                else set()
            )
            with filename.open("a") as f:
                for task in suite.plan():
                    if task["id"] in done:
                        continue
                    guard()
                    if (out / "STOP").exists():
                        return
                    r = suite.measure(task, api, invoke, tool, key, tokens)
                    r.update(id=task["id"], run=block, completed=time.time())
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
                    f.flush()
                    done.add(task["id"])
                    print(
                        len(done),
                        task["id"],
                        [
                            (
                                k,
                                r[k].get("cached"),
                                round(r[k]["ttft_ms"]),
                                r[k].get("ok"),
                            )
                            for k in ["top", "inline"]
                            if k in r
                        ],
                        flush=True,
                    )
                    if args.limit and len(done) >= args.limit:
                        return
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=45)


if __name__ == "__main__":
    import fcntl

    lock = open(out / "running.lock", "a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    run()
