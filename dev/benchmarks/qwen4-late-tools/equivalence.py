"""Check only synthetic inputs against the release Qwen4 tokenizer and template."""

import hashlib
import json
from pathlib import Path

from server.chat_templates import ChatTemplates, render_chat_template, template_options
from server.frontend import (
    _declarations,
    declared_tools,
    normalize_messages,
    normalize_tools,
)
from server.tokenization import load_tokenizer

import perf
import quality
from runner import args, tool

tok = load_tokenizer(args.model / "tokenizer")
templates = ChatTemplates(tok)
t = templates.select(True)
print("mode", t.later_tools)


def render(b):
    ms, head, later = _declarations(
        normalize_messages(
            b["messages"], vision=False, frames_text_parts=t.frames_text_parts
        )
    )
    assert not head
    lists, _ = normalize_tools(
        b.get("tools"), "auto", True, None, declarations=[m["tools"] for m in later]
    )
    for m, ls in zip(later, lists[1:]):
        m["tools"] = ls
    defs = declared_tools(lists)
    source = t.source
    if later:
        if t.declaring_source:
            defs = declared_tools(lists[:1])
            source = t.declaring_source
        else:
            ms = [m for m in ms if "tools" not in m]
    opts = template_options(
        reasoning_effort="none",
        preserve_thinking=None,
        tools=defs,
        add_generation_prompt=True,
    )
    text, _ = render_chat_template(
        tok, ms, dict(tokenize=False, return_dict=False, chat_template=source, **opts)
    )
    return tok(text, add_special_tokens=False)["input_ids"]


def digest(a):
    return hashlib.sha256(json.dumps(a).encode()).hexdigest()


def record(req):
    a = render(req["top"])
    b = render(req["inline"])
    assert (a == b) == (t.later_tools == "top_level")
    return [len(a), len(b), digest(a), digest(b)]


data = {}
for task in quality.plan():
    data[task["id"]] = record(quality.requests(task, tool)[2])
print("quality", len(data))


def noop(url):
    return dict(memory_pressure=None, thermal_state=None)


for task in perf.plan():
    req = []

    def invoke(b):
        req.append(b)
        return None, dict(prompt=len(render(b)), cached=0)

    perf.measure(task, noop, invoke, tool, None, render)
    p, q, w = req
    if task["first"]:
        q, w = w, q
    top = render(q)
    inline = render(w)
    assert (top == inline) == (t.later_tools == "top_level")
    data[task["id"]] = [len(top), len(inline), digest(top), digest(inline)]
print("all", len(data))
Path(t.later_tools + ".json").write_text(json.dumps(data))
