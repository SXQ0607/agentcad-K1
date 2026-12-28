"""Install the packaged agent skill into a user-selected skills directory."""

from __future__ import annotations

import hashlib
from importlib import resources
from pathlib import Path


def install_skill(dest, force=False):
    """Write ``dest/k1cad/SKILL.md`` from the wheel's bundled canonical file.

    Existing different content requires ``force=True`` so an unrelated skill is
    never overwritten accidentally.
    """
    target = Path(dest).expanduser().resolve() / "k1cad" / "SKILL.md"
    data = resources.files("k1cad").joinpath("skill/SKILL.md").read_bytes()
    if target.exists() and not force and target.read_bytes() != data:
        raise FileExistsError("skill already exists and differs; pass --force to replace: %s" % target)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return {
        "path": str(target),
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
