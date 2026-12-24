"""Build a self-contained preview page from the bundled examples.

    python tools/build_preview.py

Writes docs/preview.html with the two rendered solids, the schematic SVG and
the drawing SVG inlined as base64 / markup, so the page works offline.
"""

from __future__ import annotations

import base64
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
DOCS = os.path.join(ROOT, "docs")


def run(args):
    subprocess.run([sys.executable, "-m", "agentcad.cli"] + args,
                   check=True, capture_output=True, cwd=ROOT)


def inline_svg(path):
    with open(path, "r", encoding="utf-8") as fh:
        svg = fh.read()
    svg = re.sub(r"<\?xml[^>]*\?>\s*", "", svg)
    return svg.replace("<svg ", '<svg style="width:100%;height:auto;display:block" ', 1)


def main():
    os.makedirs(DOCS, exist_ok=True)
    run(["build", "examples/control-panel.ecad.json", "-o", "out/panel"])
    run(["build", "examples/plate.draft.json", "-o", "out/plate"])

    for doc, png, colour in (
        ("examples/bracket.solid.json", "docs/render-bracket.png", "0.72,0.78,0.86"),
        ("examples/flange.solid.json", "docs/render-flange.png", "0.70,0.75,0.82"),
    ):
        if not os.path.exists(os.path.join(ROOT, png)):
            subprocess.run([sys.executable, os.path.join(TOOLS, "render_preview.py"),
                            "--doc", doc, "--out", png, "--color", colour], check=True, cwd=ROOT)

    with open(os.path.join(DOCS, "render-bracket.png"), "rb") as fh:
        bracket = base64.b64encode(fh.read()).decode("ascii")
    with open(os.path.join(DOCS, "render-flange.png"), "rb") as fh:
        flange = base64.b64encode(fh.read()).decode("ascii")

    with open(os.path.join(TOOLS, "preview_template.html"), "r", encoding="utf-8") as fh:
        html = fh.read()
    html = (html.replace("__BRACKET_PNG__", bracket)
                .replace("__FLANGE_PNG__", flange)
                .replace("__ECAD_SVG__", inline_svg(os.path.join(ROOT, "out/panel/control-panel_schematic.svg")))
                .replace("__DRAFT_SVG__", inline_svg(os.path.join(ROOT, "out/plate/plate_preview.svg"))))

    out = os.path.join(DOCS, "preview.html")
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(html)
    print("wrote %s  %d bytes" % (out, os.path.getsize(out)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
