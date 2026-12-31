"""Command line entry point.

Every subcommand prints one JSON object to stdout and uses exit codes an agent
can branch on: 0 ok, 1 diagnostics with errors, 2 bad usage. No prompts, no
colour, no spinners - anything interactive is a bug here.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from . import __version__
from .build import build as build_document, validate as validate_document
from .build_util import safe_name
from .model import Document, load, describe as describe_api, document_schema

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_USAGE = 2


class _UsageError(Exception):
    pass


class _JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise _UsageError(message)


def _emit(payload):
    json.dump(payload, sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
    sys.stdout.flush()


def _load(path, strict=False):
    try:
        return load(path, strict=strict)
    except FileNotFoundError:
        _emit({"ok": False, "errors": [{"code": "IO.NOT_FOUND",
                                        "message": "file not found: %s" % path}],
               "warnings": [], "stats": {}, "files": []})
        return None
    except json.JSONDecodeError as exc:
        _emit({"ok": False, "errors": [{"code": "IO.BAD_JSON",
                                        "message": str(exc),
                                        "hint": "the file must contain one JSON object"}],
               "warnings": [], "stats": {}, "files": []})
        return None


def cmd_describe(args):
    _emit(describe_api())
    return EXIT_OK


def cmd_schema(args):
    _emit(document_schema(strict=bool(getattr(args, "strict", False))))
    return EXIT_OK


def cmd_validate(args):
    doc = _load(args.file, strict=args.strict)
    if doc is None:
        return EXIT_FAIL
    report = validate_document(doc)
    payload = report.to_dict(include_files=False)
    payload["kind"] = doc.kind
    payload["name"] = doc.name
    payload["units"] = doc.units
    payload["objects"] = len(doc.objects)
    _emit(payload)
    return EXIT_OK if report.ok else EXIT_FAIL


def cmd_build(args):
    doc = _load(args.file, strict=args.strict)
    if doc is None:
        return EXIT_FAIL
    formats = tuple(f.strip() for f in args.formats.split(",") if f.strip()) if args.formats else None
    report = build_document(doc, out_dir=args.out, formats=formats)
    payload = report.to_dict()
    payload["kind"] = doc.kind
    payload["name"] = doc.name
    _emit(payload)
    return EXIT_OK if report.ok else EXIT_FAIL


def cmd_info(args):
    doc = _load(args.file)
    if doc is None:
        return EXIT_FAIL
    report = validate_document(doc)
    payload = {
        "ok": report.ok,
        "name": doc.name,
        "kind": doc.kind,
        "units": doc.units,
        "schema": doc.raw.get("schema"),
        "objects": [{"id": o.get("id"), "type": o.get("type")} for o in doc.objects],
        "types": sorted({o.get("type") for o in doc.objects}),
        "layers": [l.get("id") for l in doc.layers],
        "errors": report.errors,
        "warnings": report.warnings,
    }
    _emit(payload)
    return EXIT_OK if report.ok else EXIT_FAIL


def cmd_views(args):
    doc = _load(args.file)
    if doc is None:
        return EXIT_FAIL
    from .views import build as build_views
    out_dir = args.out or os.path.join("out", safe_name(doc.name or "views") + "_views")
    report = build_views(doc, out_dir=out_dir, part=args.part)
    payload = report.to_dict()
    payload["kind"] = "views"
    payload["name"] = doc.name
    payload["out_dir"] = os.path.abspath(out_dir)
    _emit(payload)
    return EXIT_OK if report.ok else EXIT_FAIL


def cmd_batch(args):
    from .batch import run as run_batch
    out_dir = args.out or os.path.join("out", "batch")
    report = run_batch(args.template, args.table, out_dir, limit=args.limit,
                       jobs=args.jobs)
    payload = report.to_dict()
    payload["kind"] = "batch"
    payload["out_dir"] = os.path.abspath(out_dir)
    _emit(payload)
    return EXIT_OK if report.ok else EXIT_FAIL


def cmd_inspect(args):
    doc = _load(args.file)
    if doc is None:
        return EXIT_FAIL
    from .inspect import build as build_inspect
    out_dir = args.out or os.path.join("out", safe_name(doc.name or "inspect") + "_inspect")
    report = build_inspect(doc, out_dir=out_dir, part=args.part)
    payload = report.to_dict()
    payload["kind"] = "inspect"
    payload["name"] = doc.name
    payload["out_dir"] = os.path.abspath(out_dir)
    _emit(payload)
    return EXIT_OK if report.ok else EXIT_FAIL


def cmd_step(args):
    doc = _load(args.file)
    if doc is None:
        return EXIT_FAIL
    from .steper import build as build_step
    out_dir = args.out or os.path.join("out", safe_name(doc.name or "step") + "_step")
    report = build_step(doc, out_dir=out_dir, part=args.part, surface=args.surface,
                        assembly=args.assembly)
    payload = report.to_dict()
    payload["kind"] = "step"
    payload["name"] = doc.name
    payload["out_dir"] = os.path.abspath(out_dir)
    _emit(payload)
    return EXIT_OK if report.ok else EXIT_FAIL


def cmd_import_step(args):
    import json as _json
    from .step_import import load, to_document
    try:
        model = load(args.file)
    except (OSError, UnicodeDecodeError) as error:
        _emit({"ok": False, "kind": "import-step", "error": str(error)})
        return EXIT_FAIL
    payload = model.summary()
    payload["kind"] = "import-step"
    if args.mesh:
        from .step_mesh import mesh_of as step_mesh_of
        from .exporters.mesh import write_stl_binary
        mesh = step_mesh_of(model)
        if not mesh.tris:
            payload["ok"] = False
            payload["mesh_error"] = "the b-rep triangulated to nothing"
        else:
            folder = os.path.dirname(os.path.abspath(args.mesh))
            if folder and not os.path.isdir(folder):
                os.makedirs(folder, exist_ok=True)
            write_stl_binary(args.mesh, mesh, name=os.path.basename(args.mesh))
            payload["mesh"] = {
                "path": os.path.abspath(args.mesh),
                "triangles": len(mesh.tris),
                "volume": round(mesh.signed_volume(), 6),
                "watertight": mesh.is_watertight(),
            }
    if args.out:
        document = to_document(model)
        if document is None:
            payload["ok"] = False
            payload["error"] = ("b-rep was read but no single primitive could be "
                                "rebuilt; counts above tell you what the file holds")
            _emit(payload)
            return EXIT_FAIL
        folder = os.path.dirname(os.path.abspath(args.out))
        if folder and not os.path.isdir(folder):
            os.makedirs(folder, exist_ok=True)
        with open(args.out, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(_json.dumps(document, indent=2, ensure_ascii=False) + "\n")
        payload["out"] = os.path.abspath(args.out)
        payload["objects"] = document["objects"]
    _emit(payload)
    return EXIT_OK if payload["ok"] else EXIT_FAIL


def cmd_import_dxf(args):
    from .dxf_import import run as run_import
    out_json = args.out or (os.path.splitext(os.path.basename(args.file))[0] + ".draft.json")
    report, imported = run_import(args.file, out_json)
    payload = report.to_dict()
    payload["kind"] = "import-dxf"
    payload["out"] = os.path.abspath(out_json)
    if imported is not None and args.build:
        from .build import build as build_document
        from .model import Document
        doc = Document(imported)
        built = build_document(doc, out_dir=os.path.join("out", safe_name(doc.name)))
        payload["build"] = built.to_dict()
        if not built.ok:
            payload["ok"] = False
    _emit(payload)
    return EXIT_OK if payload.get("ok") else EXIT_FAIL


def cmd_skill(args):
    from .skill_tool import install_skill
    try:
        result = install_skill(args.dir, force=args.force)
    except FileExistsError as exc:
        _emit({"ok": False, "delivery_ready": False,
               "error": {"code": "SKILL.EXISTS", "message": str(exc)}})
        return EXIT_FAIL
    result.update({"ok": True, "delivery_ready": True})
    _emit(result)
    return EXIT_OK


def cmd_mcp(args):
    from .mcp_server import serve
    serve()
    return EXIT_OK


def build_parser():
    parser = _JsonArgumentParser(
        prog="k1cad",
        description="Declarative 3D / electrical / 2D engineering toolkit with "
                    "structured diagnostics and an MCP interface.")
    parser.add_argument("--version", action="version", version="k1cad %s" % __version__)
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("describe", help="print the machine readable capability listing")
    p.set_defaults(func=cmd_describe)

    p = sub.add_parser("schema", help="print one JSON Schema covering the document format")
    p.add_argument("--strict", action="store_true", help="disallow unknown fields")
    p.set_defaults(func=cmd_schema)

    p = sub.add_parser("validate", help="validate a document and print diagnostics as JSON")
    p.add_argument("file")
    p.add_argument("--strict", action="store_true", help="reject all unknown object fields")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("build", help="validate and export files")
    p.add_argument("file")
    p.add_argument("-o", "--out", default=None, help="output directory (default out/<safe name>)")
    p.add_argument("--formats", default=None, help="comma separated, e.g. stl,obj")
    p.add_argument("--strict", action="store_true", help="reject all unknown object fields")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("info", help="summarise a document")
    p.add_argument("file")
    p.set_defaults(func=cmd_info)

    p = sub.add_parser("views", help="project a solid into front/top/side drawings (DXF + SVG)")
    p.add_argument("file")
    p.add_argument("-o", "--out", default=None, help="output directory")
    p.add_argument("--part", default=None, help="object id to project, default: first root")
    p.set_defaults(func=cmd_views)

    p = sub.add_parser("batch", help="build many variants from a template and a CSV parameter table")
    p.add_argument("template")
    p.add_argument("table")
    p.add_argument("-o", "--out", default=None, help="output directory (default out/batch)")
    p.add_argument("--limit", type=int, default=None, help="only the first N rows")
    p.add_argument("--jobs", type=int, default=1, help="worker processes, 0 = every core")
    p.set_defaults(func=cmd_batch)

    p = sub.add_parser("inspect", help="print-readiness report for a solid")
    p.add_argument("file")
    p.add_argument("-o", "--out", default=None, help="output directory")
    p.add_argument("--part", default=None, help="object id to inspect, default: first root")
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("import-step", help="read a STEP AP214 b-rep into a summary")
    p.add_argument("file")
    p.add_argument("-o", "--out", default=None,
                   help="write a primitive .solid.json when the shape allows it")
    p.add_argument("--mesh", default=None,
                   help="triangulate the b-rep and write an STL")
    p.set_defaults(func=cmd_import_step)

    p = sub.add_parser("import-dxf", help="read a DXF into a draft document")
    p.add_argument("file")
    p.add_argument("-o", "--out", default=None, help="output json path")
    p.add_argument("--build", action="store_true", help="also build the imported document")
    p.set_defaults(func=cmd_import_dxf)

    p = sub.add_parser("step", help="export solids as STEP AP214 b-rep files")
    p.add_argument("file")
    p.add_argument("-o", "--out", default=None, help="output directory")
    p.add_argument("--part", default=None, help="object id to export, default: every root")
    p.add_argument("--surface", default="auto", choices=("auto", "analytic", "faceted"),
                   help="auto: exact surfaces for cylinders and cones, facets otherwise")
    p.add_argument("--assembly", action="store_true",
                   help="write every root into one assembly STEP with a product per part")
    p.set_defaults(func=cmd_step)

    p = sub.add_parser("skill", help="install the bundled agent SKILL.md into a skills directory")
    p.add_argument("--dir", default="skills", help="skills root directory (default ./skills)")
    p.add_argument("--force", action="store_true", help="replace different existing content")
    p.set_defaults(func=cmd_skill)

    p = sub.add_parser("mcp", help="run the MCP server on stdio")
    p.set_defaults(func=cmd_mcp)

    return parser


def main(argv=None):
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except _UsageError as error:
        _emit({"ok": False, "delivery_ready": False, "kind": "usage",
               "error": {"code": "CLI.USAGE", "message": str(error)}})
        return EXIT_USAGE
    if not getattr(args, "command", None):
        _emit({"ok": False, "delivery_ready": False, "kind": "usage",
               "error": {"code": "CLI.USAGE", "message": "a subcommand is required"}})
        return EXIT_USAGE
    try:
        return args.func(args)
    except SystemExit:
        raise
    except Exception as error:  # the CLI promises JSON, always
        _emit({
            "ok": False,
            "delivery_ready": False,
            "kind": "error",
            "error": {"code": "CLI.INTERNAL",
                      "message": "%s: %s" % (type(error).__name__, error)},
        })
        return EXIT_FAIL


if __name__ == "__main__":
    sys.exit(main())
