"""Dependency-free MCP server over stdio.

Exposes every non-transport CLI job and uses one CLI_TO_MCP mapping so surface
tests can detect drift. Errors are returned as JSON-RPC errors or structured
tool results, never by crashing the stdio loop.
"""

from __future__ import annotations

import json
import os
import sys

from . import __version__
from .batch import run as batch_run
from .build import build as build_document, validate as validate_document
from .build_util import safe_name
from .dxf_import import run as dxf_import_run
from .inspect import build as inspect_build
from .model import Document, describe as describe_api, document_schema, load as load_document
from .step_import import load as load_step, to_document
from .steper import build as step_build
from .views import build as views_build

SERVER_NAME = "k1cad"
MCP_PROTOCOL_VERSION = "2025-06-18"

CLI_TO_MCP = {
    "describe": "k1cad_describe",
    "schema": "k1cad_schema",
    "validate": "k1cad_validate",
    "build": "k1cad_build",
    "info": "k1cad_info",
    "views": "k1cad_views",
    "batch": "k1cad_batch",
    "inspect": "k1cad_inspect",
    "import-dxf": "k1cad_import_dxf",
    "import-step": "k1cad_import_step",
    "step": "k1cad_step",
}


def _object_schema(properties, required=()):
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }


def _doc_props(extra=None, strict=True):
    props = {
        "document": {"type": "object", "description": "inline document JSON"},
        "path": {"type": "string", "description": "document file path, when document is omitted"},
    }
    if strict:
        props["strict"] = {"type": "boolean", "description": "reject unknown object fields"}
    props.update(extra or {})
    return props


TOOLS = [
    {
        "name": "k1cad_describe",
        "description": "List kinds, object types, fields, units, outputs and error codes.",
        "inputSchema": _object_schema({}),
    },
    {
        "name": "k1cad_schema",
        "description": "Return JSON Schema 2020-12 for the document format.",
        "inputSchema": _object_schema({
            "strict": {"type": "boolean", "description": "disallow unknown fields"},
        }),
    },
    {
        "name": "k1cad_validate",
        "description": "Validate a K1CAD document without writing files.",
        "inputSchema": _object_schema(_doc_props()),
    },
    {
        "name": "k1cad_build",
        "description": "Validate and export a document; returns files and delivery_ready.",
        "inputSchema": _object_schema(_doc_props({
            "out_dir": {"type": "string"},
            "formats": {"type": "array", "items": {"type": "string"}},
        })),
    },
    {
        "name": "k1cad_info",
        "description": "Summarise objects, types, layers, errors and warnings.",
        "inputSchema": _object_schema(_doc_props()),
    },
    {
        "name": "k1cad_views",
        "description": "Project a solid into a first-angle three-view DXF and SVG.",
        "inputSchema": _object_schema(_doc_props({"part": {"type": "string"}, "out_dir": {"type": "string"}})),
    },
    {
        "name": "k1cad_batch",
        "description": "Build parameter-table variants from a JSON template and CSV file.",
        "inputSchema": _object_schema({
            "template": {"type": "string", "description": "template JSON path"},
            "table": {"type": "string", "description": "CSV parameter table path"},
            "out_dir": {"type": "string"},
            "limit": {"type": "integer", "minimum": 1},
            "jobs": {"type": "integer", "minimum": 0},
        }, ["template", "table"]),
    },
    {
        "name": "k1cad_inspect",
        "description": "Report mesh indicators and bounding-box interference for a solid.",
        "inputSchema": _object_schema(_doc_props({"part": {"type": "string"}, "out_dir": {"type": "string"}})),
    },
    {
        "name": "k1cad_import_dxf",
        "description": "Import the supported DXF subset to a draft JSON, optionally building it.",
        "inputSchema": _object_schema({
            "path": {"type": "string", "description": "input DXF path"},
            "out": {"type": "string", "description": "output draft JSON path"},
            "out_dir": {"type": "string", "description": "output directory when build is true"},
            "build": {"type": "boolean"},
            "strict": {"type": "boolean"},
        }, ["path"]),
    },
    {
        "name": "k1cad_import_step",
        "description": "Read the supported STEP subset; optionally write primitive JSON or STL.",
        "inputSchema": _object_schema({
            "path": {"type": "string"},
            "out": {"type": "string"},
            "mesh": {"type": "string"},
        }, ["path"]),
    },
    {
        "name": "k1cad_step",
        "description": "Export solids as STEP AP214; analytic surfaces are used where supported.",
        "inputSchema": _object_schema(_doc_props({
            "part": {"type": "string"},
            "out_dir": {"type": "string"},
            "surface": {"type": "string", "enum": ["auto", "analytic", "faceted"]},
            "assembly": {"type": "boolean"},
        })),
    },
]

TOOL_NAMES = {tool["name"] for tool in TOOLS}


def _text(payload, is_error=False):
    return {
        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
        "isError": bool(is_error),
    }


def _document(arguments, strict=False):
    raw = arguments.get("document")
    if raw is not None:
        if not isinstance(raw, dict):
            raise ValueError("document must be a JSON object")
        return Document(raw, strict=strict)
    path = arguments.get("path")
    if not path or not isinstance(path, str):
        raise ValueError("either document or path is required")
    return load_document(path, strict=strict)


def _out_dir(arguments, doc, label):
    value = arguments.get("out_dir")
    if value is not None and not isinstance(value, str):
        raise ValueError("out_dir must be a string")
    return value or os.path.join("out", safe_name(doc.name or label) + label)


def _report_payload(report, **extra):
    payload = report.to_dict()
    payload.update(extra)
    return payload


def call_tool(name, arguments):
    if not isinstance(arguments, dict):
        raise ValueError("arguments must be an object")
    if name == "k1cad_describe":
        return _text(describe_api())
    if name == "k1cad_schema":
        return _text(document_schema(strict=bool(arguments.get("strict"))))
    if name in ("k1cad_validate", "k1cad_build", "k1cad_info"):
        strict = bool(arguments.get("strict"))
        doc = _document(arguments, strict=strict)
        if name == "k1cad_info":
            report = validate_document(doc)
            payload = _report_payload(
                report, name=doc.name, kind=doc.kind, units=doc.units,
                objects=[{"id": o.get("id"), "type": o.get("type")} for o in doc.objects],
                layers=[l.get("id") for l in doc.layers],
            )
            return _text(payload, is_error=not report.ok)
        if name == "k1cad_validate":
            report = validate_document(doc)
            return _text(_report_payload(report, kind=doc.kind, units=doc.units),
                         is_error=not report.ok)
        formats = arguments.get("formats")
        if formats is not None:
            if not isinstance(formats, list):
                raise ValueError("formats must be an array")
            formats = tuple(str(f) for f in formats)
        report = build_document(doc, out_dir=arguments.get("out_dir"), formats=formats)
        return _text(_report_payload(report, kind=doc.kind, name=doc.name),
                     is_error=not report.ok)
    if name == "k1cad_step":
        doc = _document(arguments, strict=bool(arguments.get("strict")))
        report = step_build(doc, out_dir=arguments.get("out_dir"),
                            part=arguments.get("part"),
                            surface=arguments.get("surface") or "auto",
                            assembly=bool(arguments.get("assembly")))
        return _text(_report_payload(report), is_error=not report.ok)
    if name == "k1cad_views":
        doc = _document(arguments, strict=bool(arguments.get("strict")))
        report = views_build(doc, out_dir=_out_dir(arguments, doc, "_views"),
                             part=arguments.get("part"))
        return _text(_report_payload(report, kind="views"), is_error=not report.ok)
    if name == "k1cad_inspect":
        doc = _document(arguments, strict=bool(arguments.get("strict")))
        report = inspect_build(doc, out_dir=_out_dir(arguments, doc, "_inspect"),
                               part=arguments.get("part"))
        return _text(_report_payload(report), is_error=not report.ok)
    if name == "k1cad_batch":
        template = arguments.get("template")
        table = arguments.get("table")
        if not template or not table:
            raise ValueError("template and table are required")
        out_dir = arguments.get("out_dir") or os.path.join("out", "batch")
        report = batch_run(template, table, out_dir, limit=arguments.get("limit"),
                           jobs=arguments.get("jobs", 1))
        return _text(_report_payload(report, kind="batch", out_dir=os.path.abspath(out_dir)),
                     is_error=not report.ok)
    if name == "k1cad_import_dxf":
        path = arguments.get("path")
        if not path:
            raise ValueError("path is required")
        out_json = arguments.get("out") or (os.path.splitext(os.path.basename(path))[0] + ".draft.json")
        report, imported = dxf_import_run(path, out_json)
        payload = _report_payload(report, kind="import-dxf", out=os.path.abspath(out_json))
        ok = report.ok
        if imported is not None and arguments.get("build"):
            doc = Document(imported, strict=bool(arguments.get("strict")))
            out_dir = arguments.get("out_dir") or os.path.join("out", safe_name(doc.name))
            built = build_document(doc, out_dir=out_dir)
            payload["build"] = built.to_dict()
            ok = ok and built.ok
        payload["ok"] = ok
        return _text(payload, is_error=not ok)
    if name == "k1cad_import_step":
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
            if not mesh.tris:
                payload["ok"] = False
                payload["mesh_error"] = "the b-rep triangulated to nothing"
            else:
                folder = os.path.dirname(os.path.abspath(target))
                os.makedirs(folder, exist_ok=True)
                write_stl_binary(target, mesh, name=os.path.basename(target))
                payload["mesh"] = {
                    "path": os.path.abspath(target), "triangles": len(mesh.tris),
                    "volume": round(mesh.signed_volume(), 6),
                    "watertight": mesh.is_watertight(),
                }
        out = arguments.get("out")
        if out:
            document = to_document(model)
            if document is None:
                payload["ok"] = False
                payload["error"] = "b-rep was read but no single primitive could be rebuilt"
            else:
                folder = os.path.dirname(os.path.abspath(out))
                os.makedirs(folder, exist_ok=True)
                with open(out, "w", encoding="utf-8", newline="\n") as handle:
                    json.dump(document, handle, indent=2, ensure_ascii=False)
                    handle.write("\n")
                payload["out"] = os.path.abspath(out)
        return _text(payload, is_error=not payload["ok"])
    raise ValueError("unknown tool: %s" % name)


def _result(msg_id, result):
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _error(msg_id, code, message):
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def handle(message):
    """Return a response dict, or None for notifications; never leak bad input."""
    if not isinstance(message, dict):
        return _error(None, -32600, "invalid request")
    method = message.get("method")
    msg_id = message.get("id")
    if not isinstance(method, str):
        return _error(msg_id, -32600, "method must be a string")
    raw_params = message.get("params")
    if raw_params is None:
        params = {}
    elif isinstance(raw_params, dict):
        params = raw_params
    else:
        return _error(msg_id, -32602, "params must be an object")

    if method == "initialize":
        return _result(msg_id, {
            "protocolVersion": MCP_PROTOCOL_VERSION,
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
        if name not in TOOL_NAMES:
            return _error(msg_id, -32602, "unknown tool: %s" % name)
        args = params.get("arguments")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return _error(msg_id, -32602, "arguments must be an object")
        try:
            return _result(msg_id, call_tool(name, args))
        except Exception as exc:  # keep the server alive and report a tool error
            return _result(msg_id, _text({"ok": False, "delivery_ready": False,
                                          "errors": [{"code": "MCP.TOOL_FAILED",
                                                      "message": str(exc)}]}, is_error=True))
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
        try:
            response = handle(message)
        except Exception as exc:  # defensive outer boundary for long-lived sessions
            response = _error(message.get("id") if isinstance(message, dict) else None,
                              -32603, "internal error: %s" % exc)
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            stdout.flush()
    return 0
