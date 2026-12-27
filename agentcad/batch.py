"""Parameterised batch build: one template, many variants.

A variant is a pure function of the template text and one row of the parameter
table, so the rows can be built in separate processes. `jobs=0` uses every core.

    agentcad batch bracket.tpl.json sizes.csv -o out/sizes --jobs 0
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


def build_variant(job):
    """Build one variant. Module level so worker processes can pickle it."""
    template, row, out_dir, index = job
    name = str(row.get("name") or "").strip() or ("variant_%02d" % (index + 1))
    body, missing = substitute(template, row)
    if missing:
        return {"name": name, "failure": {
            "code": "BATCH.PARAM_MISSING",
            "message": "%s: no value for %s" % (name, ", ".join(sorted(missing))),
            "data": {"missing": sorted(missing)},
        }}
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        return {"name": name, "failure": {
            "code": "BATCH.TEMPLATE_INVALID",
            "message": "%s: %s" % (name, exc),
            "data": {},
        }}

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
    return {"name": name, "entry": entry}


def _worker_count(jobs, rows):
    if not jobs or int(jobs) <= 0:
        jobs = os.cpu_count() or 1
    return max(1, min(int(jobs), len(rows)))


def run(template_path, table_path, out_dir, limit=None, jobs=1):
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
        rep.error("BATCH.PARAM_MISSING", "parameter table has no data rows",
                  data={"header": header})
        return rep
    if limit:
        rows = rows[:int(limit)]

    plan = [(template, row, out_dir, i) for i, row in enumerate(rows)]
    workers = _worker_count(jobs, rows)
    if workers > 1:
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(build_variant, plan))
    else:
        results = [build_variant(job) for job in plan]

    variants = []
    failed = 0
    for item in results:
        if "failure" in item:
            bad = item["failure"]
            rep.error(bad["code"], bad["message"], obj=item["name"], data=bad["data"])
            failed += 1
            continue
        entry = item["entry"]
        if not entry["ok"]:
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
        "jobs": workers,
        "names": [v["name"] for v in variants],
    })
    return rep
