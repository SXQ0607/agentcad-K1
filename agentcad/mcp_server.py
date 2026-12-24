"""A dependency-free MCP server over stdio.

MCP stdio transport is newline delimited JSON-RPC 2.0. Implementing it with the
standard library keeps the whole toolkit installable in one command and lets an
agent drive it without a shell, a browser, or a screenshot loop.

Tools exposed:
  agentcad_describe     - capability listing (kinds, types, fields, codes)
  agentcad_validate     - structured diagnostics for a document
  agentcad_build        - validate and write files, returns the manifest
  agentcad_info         - object inventory and warnings
  agentcad_step         - export STEP (AP214), exact surfaces where possible
  agentcad_import_step  - read a STEP b-rep, optionally triangulate to STL
  agentcad_views        - project a solid into front/top/side drawings
  agentcad_inspect      - print-readiness report for a solid
"""

from __future__ import annotations

import json
import os
import sys

from . import __version__
from .build import build as build_document, validate as validate_document
from .inspect import build as inspect_build
from .model import Document, describe as describe_api, load as load_document
from .step_import import load as load_step
from .steper import build as step_build
from .views import build as views_build

SERVER_NAME = "agentcad"

TOOLS = [
    {
        "name": "agentcad_describe",
        "description": "List supported kinds, object types, fields, units, output formats and "
                       "diagnostic codes. Call this first instead of guessing the schema.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "agentcad_validate",
        "description": "Validate an agentcad document and return structured diagnostics.",
        "inputSchema": {
            "type": "object",
            "properties": {"document": {"type": "object", "description": "the document JSON"}},
            "required": ["document"],
            "additionalProperties": False,
        },
    },
    {
        "name": "agentcad_build",
        "description": "Validate and export a document to STL/OBJ (solid), SVG/netlist/BOM (ecad) "
                       "or DXF/SVG (draft). Returns the written file list with sizes and hashes.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "document": {"type": "object", "description": "the document JSON"},
                "out_dir": {"type": "string", "description": "output directory, default out/<name>"},
                "formats": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "subset of the kind output formats, default all",
                },
            },
            "required": ["document"],
            "additionalProperties": False,
        },
    },
    {
        "name": "agentcad_info",
        "description": "Summarise a document: objects, types, layers, diagnostics.",
        "inputSchema": {
            "type": "object",
            "properties": {"document": {"type": "object", "description": "the document JSON"}},
            "required": ["document"],
            "additionalProperties": False,
        },
    },
    {
        "name": "agentcad_step",
        "description": "Export a solid as a STEP AP214 b-rep. Cylinder and cone "
                       "primitives become exact surfaces; everything else is written "
                       "as planar facets. Returns the per-part surface mode.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "document": {"type": "object", "description": "the document JSON"},
                "path": {"type": "string", "description": "document path, used when document is omitted"},
                "out_dir": {"type": "string", "description": "output directory"},
                "part": {"type": "string", "description": "root object id, default every root"},
                "surface": {"type": "string", "enum": ["auto", "analytic", "faceted"],
                            "description": "auto picks exact surfaces for cylinders and cones"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "agentcad_import_step",
        "description": "Read a STEP file and report counts, curves, surfaces and problems. "
                       "Optionally triangulate to an STL. Only this project's subset is read; "
                       "unsupported entities are reported, not guessed.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "STEP file path"},
                "mesh": {"type": "string", "description": "write a triangulated STL here"},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "agentcad_views",
        "description": "Project a solid into a first-angle three-view drawing (DXF + SVG).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "document": {"type": "object", "description": "the document JSON"},
                "path": {"type": "string", "description": "document path"},
                "out_dir": {"type": "string"},
                "part": {"type": "string"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "agentcad_inspect",
        "description": "Print-readiness report: wall thickness, smallest feature, "
                       "overhang share and part interference.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "document": {"type": "object", "description": "the document JSON"},
                "path": {"type": "string", "description": "document path"},
                "out_dir": {"type": "string"},
                "part": {"type": "string"},
            },
            "additionalProperties": False,
        },
    },
]


def _text(payload, is_error=False):
    return {
        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
        "isError": bool(is_error),
    }


def _document(arguments):
    if arguments.get("document"):
        return Document(arguments["document"])
    path = arguments.get("path")
    if not path:
        raise ValueError("either document or path is required")
    return load_document(path)


def call_tool(name, arguments):
    if name == "agentcad_describe":
        return _text(describe_api())
    if name == "agentcad_step":
        doc = _document(arguments)
        report = step_build(doc, out_dir=arguments.get("out_dir"),
                            part=arguments.get("part"),
                            surface=arguments.get("surface") or "auto")
        return _text(report.to_dict(), is_error=not report.ok)
    if name == "agentcad_import_step":
        path = arguments.get("path")
        if not path:
            raise ValueError("path is required")
        model = load_step(path)
        payload = model.summary()
        payload["kind"] = "import-step"
        target = arguments.get("mesh")
        if target:
            from .exporters.mesh import write_stl_binary
            from .step_mesh import mesh_of as step_mesh_of
            mesh = step_mesh_of(model)
            folder = os.path.dirname(os.path.abspath(target))
            if folder and not os.path.isdir(folder):
                os.makedirs(folder, exist_ok=True)
            write_stl_binary(target, mesh, name=os.path.basename(target))
            payload["mesh"] = {"path": os.path.abspath(target),
                               "triangles": len(mesh.tris),
                               "volume": round(mesh.signed_volume(), 6),
                               "watertight": mesh.is_watertight()}
        return _text(payload, is_error=not payload["ok"])
    if name in ("agentcad_views", "agentcad_inspect"):
        doc = _document(arguments)
        builder = views_build if name == "agentcad_views" else inspect_build
        report = builder(doc, out_dir=arguments.get("out_dir") or
                         os.path.join("out", (doc.name or name) + "_" + name.split("_")[-1]),
                         part=arguments.get("part"))
        return _text(report.to_dict(), is_error=not report.ok)
    doc = Document(arguments.get("document") or {})
    if name == "agentcad_validate":
        report = validate_document(doc)
        return _text(report.to_dict(include_files=False), is_error=not report.ok)
    if name == "agentcad_info":
        report = validate_document(doc)
        return _text({
            "ok": report.ok,
            "name": doc.name,
            "kind": doc.kind,
            "units": doc.units,
            "objects": [{"id": o.get("id"), "type": o.get("type")} for o in doc.objects],
            "layers": [l.get("id") for l in doc.layers],
            "errors": report.errors,
            "warnings": report.warnings,
        }, is_error=not report.ok)
    if name == "agentcad_build":
        formats = arguments.get("formats")
        if formats:
            formats = tuple(str(f) for f in formats)
        report = build_document(doc, out_dir=arguments.get("out_dir"), formats=formats)
        return _text(report.to_dict(), is_error=not report.ok)
    raise KeyError(name)


def _result(msg_id, result):
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _error(msg_id, code, message):
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def handle(message):
    """Return a response dict, or None for notifications."""
    if not isinstance(message, dict):
        return _error(None, -32600, "invalid request")
    method = message.get("method")
    msg_id = message.get("id")
    params = message.get("params") or {}

    if method == "initialize":
        version = params.get("protocolVersion") or "2025-06-18"
        return _result(msg_id, {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": __version__},
        })
    if method in ("notifications/initialized", "initialized"):
        return None
    if method == "ping":
        return _result(msg_id, {})
    if method == "tools/list":
        return _result(msg_id, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            return _result(msg_id, call_tool(name, args))
        except KeyError:
            return _error(msg_id, -32602, "unknown tool: %s" % name)
        except Exception as exc:  # keep the server alive, report the failure
            return _result(msg_id, _text({"ok": False,
                                          "errors": [{"code": "MCP.TOOL_FAILED",
                                                      "message": str(exc)}]},
                                         is_error=True))
    if msg_id is None:
        return None
    return _error(msg_id, -32601, "method not found: %s" % method)


def serve(stdin=None, stdout=None):
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            stdout.write(json.dumps(_error(None, -32700, "parse error")) + "\n")
            stdout.flush()
            continue
        response = handle(message)
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            stdout.flush()
    return 0
