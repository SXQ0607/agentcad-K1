"""Parameterised batch build: one template, many variants.

The template is plain agentcad JSON with placeholders such as
"height": "{{thickness}}". Substitution happens on the JSON text, so a
placeholder can stand in for a number, a string or a whole array.

    agentcad batch bracket.tpl.json sizes.csv -o out/sizes
"""

from __future__ import annotations

import csv
import json
import os
import re

from .build import build as build_document
from .build_util import safe_name
from .diagnostics import Report
from .exporters.tables import write_json
from .model import Document

PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}")


def read_table(path):
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        rows = [dict(row) for row in reader]
        return list(reader.fieldnames or []), rows


def substitute(text, params):
    """Replace {{name}} with values. Returns (text, missing names)."""
    missing = set()

    def repl(match):
        key = match.group(1)
        value = params.get(key)
        if value is None or str(value).strip() == "":
            missing.add(key)
            return match.group(0)
        return str(value).strip()

    return PLACEHOLDER.sub(repl, text), missing


def run(template_path, table_path, out_dir, limit=None):
    rep = Report()
    try:
        with open(template_path, "r", encoding="utf-8") as fh:
            template = fh.read()
    except OSError as exc:
        rep.error("IO.NOT_FOUND", "cannot read template: %s" % exc)
        return rep

    try:
        header, rows = read_table(table_path)
    except OSError as exc:
        rep.error("IO.NOT_FOUND", "cannot read parameter table: %s" % exc)
        return rep
    if not rows:
        rep.error("BATCH.PARAM_MISSING", "parameter table has no data rows", data={"header": header})
        return rep
    if limit:
        rows = rows[:int(limit)]

    variants = []
    failed = 0
    for i, row in enumerate(rows):
        name = str(row.get("name") or "").strip() or ("variant_%02d" % (i + 1))
        body, missing = substitute(template, row)
        if missing:
            rep.error("BATCH.PARAM_MISSING",
                      "%s: no value for %s" % (name, ", ".join(sorted(missing))),
                      obj=name, data={"missing": sorted(missing), "header": header})
            failed += 1
            continue
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            rep.error("BATCH.TEMPLATE_INVALID", "%s: %s" % (name, exc), obj=name)
            failed += 1
            continue

        doc = Document(payload)
        doc.name = name
        report = build_document(doc, out_dir=os.path.join(out_dir, safe_name(name)))
        entry = {
            "name": name,
            "params": {k: v for k, v in row.items() if k != "name"},
            "ok": report.ok,
            "errors": report.errors,
            "warnings": sorted({w["code"] for w in report.warnings}),
            "files": report.files,
        }
        if report.ok:
            parts = report.stats.get("parts")
            if isinstance(parts, list) and parts:
                entry["volume"] = parts[0]["mesh"]["volume"]
                entry["triangles"] = parts[0]["mesh"]["triangles"]
            else:
                entry["stats"] = {k: v for k, v in report.stats.items()
                                  if k in ("devices", "wires", "entities")}
        else:
            failed += 1
        variants.append(entry)

    if failed:
        rep.error("BATCH.VARIANT_FAILED", "%d of %d variants failed" % (failed, len(rows)),
                  hint="see variants[].errors in the summary for each failure code")

    os.makedirs(out_dir, exist_ok=True)
    summary_path = os.path.join(out_dir, "summary.json")
    write_json(summary_path, {
        "template": os.path.basename(template_path),
        "table": os.path.basename(table_path),
        "columns": header,
        "count": len(variants),
        "ok": failed == 0,
        "variants": variants,
    })
    rep.add_file("summary.json", "json", os.path.getsize(summary_path))

    rep.stats.update({
        "kind": "batch",
        "template": os.path.basename(template_path),
        "table": os.path.basename(table_path),
        "variants": len(variants),
        "failed": failed,
        "names": [v["name"] for v in variants],
    })
    return rep
