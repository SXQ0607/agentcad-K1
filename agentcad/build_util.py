"""Small helpers shared by the domain builders."""

from __future__ import annotations

import hashlib
import os


def safe_name(text):
    """Make an object id safe to use as a file name."""
    keep = []
    for ch in str(text):
        keep.append(ch if (ch.isalnum() or ch in "._-") else "_")
    out = "".join(keep).strip("._") or "part"
    return out[:80]


def sha256_of(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def register_file(report, path, out_dir, fmt):
    rel = os.path.relpath(path, out_dir).replace("\\", "/")
    report.add_file(rel, fmt, os.path.getsize(path), sha256_of(path))
    return rel
