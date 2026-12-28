"""JSON and CSV exporters."""

from __future__ import annotations

import csv
import json


def write_json(path, data):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False, sort_keys=False)
        fh.write("\n")
    return path


def write_csv(path, header, rows):
    """Write a CSV that Excel and pandas both read as UTF-8 (BOM included)."""
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        for row in rows:
            writer.writerow(row)
    return path
