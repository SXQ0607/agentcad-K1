#!/usr/bin/env python3
"""Measure the soft spots instead of guessing at them.

Six sections, each mechanical:

    hygiene     missing docstrings, oversized functions, bare excepts, TODOs
    contracts   CLI subcommands vs MCP tools vs the diagnostic dictionary
    robustness  malformed documents must come back as codes, not tracebacks
    geometry    every example builds, is closed, and has a positive volume
    docs        subcommands named in the READMEs exist in the CLI
    packaging   requires-python, CI matrix, no imports outside the stdlib

Usage:
    python tools/audit.py            # JSON
    python tools/audit.py --pretty   # indented JSON

Nothing here is a benchmark; docs/PERF.md owns speed.
"""

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PACKAGE = os.path.join(ROOT, "k1cad")
SKIP_DIRS = {"__pycache__", ".tmprep", "out"}


def _py_files():
    for base, dirs, files in os.walk(PACKAGE):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            if name.endswith(".py"):
                yield os.path.join(base, name)


def hygiene():
    issues = []
    for path in _py_files():
        source = open(path, encoding="utf-8").read()
        tree = ast.parse(source)
        rel = os.path.relpath(path, ROOT)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                span = (node.end_lineno or node.lineno) - node.lineno
                if span > 120:
                    issues.append({"kind": "long_function", "where": "%s:%s" % (rel, node.lineno),
                                   "name": node.name, "lines": span})
                if not node.name.startswith("_") and node.col_offset == 0 and ast.get_docstring(node) is None:
                    issues.append({"kind": "no_docstring", "where": "%s:%s" % (rel, node.lineno),
                                   "name": node.name})
            if isinstance(node, ast.ExceptHandler) and node.type is None:
                issues.append({"kind": "bare_except", "where": "%s:%s" % (rel, node.lineno), "name": ""})
        for word in ("TODO", "FIXME", "XXX"):
            if word in source:
                issues.append({"kind": "todo", "where": rel, "name": word,
                               "lines": source.count(word)})
    return {"count": len(issues), "items": issues}


def _cli_subcommands():
    proc = subprocess.run([sys.executable, "-m", "k1cad.cli", "--help"],
                          cwd=ROOT, capture_output=True, text=True, timeout=120)
    match = re.search(r"\{([a-z0-9,\-]+)\}", proc.stdout)
    if not match:
        return set()
    return {name.strip() for name in match.group(1).split(",") if name.strip()}


def _mcp_tools():
    """Ask the running MCP server, rather than reaching into its module state."""
    request = '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
    proc = subprocess.run([sys.executable, "-m", "k1cad.cli", "mcp"],
                          input=request, capture_output=True, text=True,
                          timeout=120, cwd=ROOT)
    for line in reversed(proc.stdout.strip().splitlines()):
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "result" in data:
            return {tool["name"] for tool in data["result"].get("tools", [])}
    return set()


def contracts():
    from k1cad.diagnostics import CODES

    subs = _cli_subcommands()
    tools = _mcp_tools()
    prefixes = sorted({t.split("_", 1)[0] for t in tools})
    missing = sorted(t for t in subs if ("k1cad_" + t.replace("-", "_")) not in tools)
    emitted = set()
    for path in _py_files():
        emitted.update(re.findall(r'"([A-Z]+\.[A-Z_]+)"', open(path, encoding="utf-8").read()))
    undocumented = sorted(c for c in emitted if c not in CODES)
    return {
        "cli_subcommands": sorted(subs),
        "mcp_tools": len(tools),
        "tool_prefixes": prefixes,
        "subcommands_without_tool": missing,
        "codes_in_dictionary": len(CODES),
        "emitted_codes_missing": undocumented,
    }


# (label, document, expected outcome). "ok" means the input is legal and a
# build that accepts it is right: a 1e9 mm block is a legal block, and a closed
# outer ring that repeats its first point is what most writers emit.
BAD_INPUTS = [
    ("json array", "[]", "error"),
    ("no schema", '{"kind": "solid", "objects": []}', "error"),
    ("wrong schema", '{"schema": "other/1", "kind": "solid", "objects": []}', "error"),
    ("inf size", '{"schema": "agentcad/1", "kind": "solid", "units": "mm", "objects": [{"id": "a", "type": "box", "size": [1e309, 10, 10]}]}', "error"),
    ("negative size", '{"schema": "agentcad/1", "kind": "solid", "units": "mm", "objects": [{"id": "a", "type": "box", "size": [-10, 10, 10]}]}', "error"),
    ("zero size", '{"schema": "agentcad/1", "kind": "solid", "units": "mm", "objects": [{"id": "a", "type": "box", "size": [0, 0, 0]}]}', "error"),
    ("unknown type", '{"schema": "agentcad/1", "kind": "solid", "units": "mm", "objects": [{"id": "a", "type": "wormhole"}]}', "error"),
    ("missing ref", '{"schema": "agentcad/1", "kind": "solid", "units": "mm", "objects": [{"id": "a", "type": "transform", "target": "ghost"}]}', "error"),
    ("cycle", '{"schema": "agentcad/1", "kind": "solid", "units": "mm", "objects": [{"id": "a", "type": "transform", "target": "b"}, {"id": "b", "type": "transform", "target": "a"}]}', "error"),
    ("degenerate profile", '{"schema": "agentcad/1", "kind": "solid", "units": "mm", "objects": [{"id": "a", "type": "extrude", "profile": {"outer": [[0, 0], [1, 1]]}, "height": 5}]}', "error"),
    ("duplicate ids", '{"schema": "agentcad/1", "kind": "solid", "units": "mm", "objects": [{"id": "a", "type": "box", "size": [1, 1, 1]}, {"id": "a", "type": "box", "size": [2, 2, 2]}]}', "error"),
    ("nan literal", '{"schema": "agentcad/1", "kind": "solid", "units": "mm", "objects": [{"id": "a", "type": "box", "size": [NaN, 1, 1]}]}', "error"),
    ("truncated", '{"schema": "agentcad/1", "kind": "solid", "objects": [{"id": "a",', "error"),
    ("huge size", '{"schema": "agentcad/1", "kind": "solid", "units": "mm", "objects": [{"id": "a", "type": "box", "size": [1e9, 1e9, 1e9]}]}', "ok"),
    ("self profile", '{"schema": "agentcad/1", "kind": "solid", "units": "mm", "objects": [{"id": "a", "type": "extrude", "profile": {"outer": [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]}, "height": 5}]}', "ok"),
]


def robustness():
    from k1cad import model
    from k1cad.build import build

    rows = []
    for label, text, expect in BAD_INPUTS:
        try:
            doc = model.loads(text)
            with tempfile.TemporaryDirectory() as tmp:
                report = build(doc, out_dir=tmp, formats=("stl",))
            payload = report.to_dict()
            rows.append({"case": label, "expected": expect,
                         "outcome": "error" if not payload["ok"] else "ok",
                         "codes": sorted({e["code"] for e in payload["errors"]}),
                         "warnings": sorted({w["code"] for w in payload["warnings"]})})
        except Exception as exc:  # noqa: BLE001 - the audit counts crashes
            rows.append({"case": label, "expected": expect, "outcome": "crash",
                         "error": type(exc).__name__ + ": " + str(exc)[:120]})
    crashes = [r for r in rows if r["outcome"] == "crash"]
    accepted = [r for r in rows if r["expected"] == "error" and r["outcome"] == "ok"]
    return {"cases": len(rows), "crashes": crashes, "accepted_bad_input": accepted, "rows": rows}


def geometry():
    from k1cad import model
    from k1cad.build import build

    rows = []
    examples = os.path.join(ROOT, "examples")
    for name in sorted(os.listdir(examples)):
        if not name.endswith(".json"):
            continue
        try:
            doc = model.load(os.path.join(examples, name))
            with tempfile.TemporaryDirectory() as tmp:
                report = build(doc, out_dir=tmp)
            payload = report.to_dict()
            parts = report.stats.get("parts") or []
            mesh = parts[0].get("mesh") if parts else None
            rows.append({"example": name, "ok": payload["ok"],
                         "delivery_ready": payload["delivery_ready"],
                         "watertight": (mesh or {}).get("watertight"),
                         "volume": (mesh or {}).get("volume")})
        except Exception as exc:  # noqa: BLE001
            rows.append({"example": name, "ok": False, "crash": str(exc)[:120]})
    return {"examples": rows,
            "failures": [r for r in rows if not r.get("ok")],
            "open_meshes": [r for r in rows if r.get("watertight") is False]}


def docs():
    subs = _cli_subcommands()
    found = {}
    for name in ("README.md", "README.zh-CN.md"):
        text = open(os.path.join(ROOT, name), encoding="utf-8").read()
        named = set(re.findall(r"k1cad ([a-z][a-z0-9-]*)", text))
        found[name] = sorted(n for n in named if n not in subs)
    return {"subcommands_documented_but_missing": found}


def packaging():
    text = open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8").read()
    python = re.search(r'requires-python = "([^"]+)"', text)
    ci = ""
    ci_path = os.path.join(ROOT, ".github", "workflows", "ci.yml")
    if os.path.exists(ci_path):
        ci = open(ci_path, encoding="utf-8").read()
    stdlib = set(sys.stdlib_module_names)
    third_party = set()
    for path in _py_files():
        tree = ast.parse(open(path, encoding="utf-8").read())
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module.split(".")[0]]
            for name in names:
                if name not in stdlib and name != "k1cad":
                    third_party.add(name)
    return {"requires_python": python.group(1) if python else None,
            "ci_has_matrix": "matrix" in ci,
            "third_party_imports": sorted(third_party)}


def main():
    report = {
        "hygiene": hygiene(),
        "contracts": contracts(),
        "robustness": robustness(),
        "geometry": geometry(),
        "docs": docs(),
        "packaging": packaging(),
    }
    pretty = "--pretty" in sys.argv
    print(json.dumps(report, indent=2 if pretty else None, default=str))


if __name__ == "__main__":
    main()
