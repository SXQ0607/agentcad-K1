"""Exporters: turn domain results into files other software can open."""

from .mesh import write_obj, write_stl_binary
from .tables import write_csv, write_json

__all__ = ["write_obj", "write_stl_binary", "write_csv", "write_json", "write_glb", "write_fbx"]


def write_glb(path, items, material_defs, name="k1cad", **kw):
    from .gltf import write_glb as _impl
    return _impl(path, items, material_defs, name=name, **kw)


def write_fbx(path, items, material_defs=None, name="k1cad", **kw):
    from .fbx import write_fbx as _impl
    return _impl(path, items, material_defs=material_defs, name=name, **kw)
