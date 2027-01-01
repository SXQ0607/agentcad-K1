"""K1CAD - AI-native engineering toolkit.

Three domains that used to require a human sitting in front of a GUI:

  * solid  - parametric 3D parts (Blender / SolidWorks territory)
  * ecad   - electrical schematics, netlists and BOMs (Eplan territory)
  * draft  - 2D drawings (AutoCAD territory)

Everything is expressed as declarative JSON, validated into structured
diagnostics, and exported to formats other software can open (STL, OBJ, DXF,
SVG, CSV). No GUI, no mouse, no screenshot loop.
"""

from __future__ import annotations

__version__ = "0.16.0+native.1"
SCHEMA = "agentcad/1"

from .model import Document, load, loads  # noqa: E402
from .diagnostics import Report  # noqa: E402

__all__ = ["Document", "load", "loads", "Report", "SCHEMA", "__version__"]
