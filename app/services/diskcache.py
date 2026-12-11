"""The built city model on disk, so a restart loads it in seconds instead of rebuilding it.

Merging the drain survey with the ward sheets, conditioning the terrain and coupling
the two takes minutes; none of it changes unless its inputs or the code that builds it
do. So each piece is pickled under app/data/cache/, named by a hash of every input
file's size and modification time and of the source files that build it. Change a data
file or the code and the name changes, the old file is ignored, and the piece is
rebuilt once. Delete the folder to force a rebuild.
"""

import gzip
import hashlib
import os
import pickle
from pathlib import Path
from typing import Any, Callable

from app import config

CACHE_DIR = config.CACHE_DIR
_TEXT_EXTS = {".py", ".csv", ".json", ".txt", ".geojson"}


def _normalized_label(path: Path) -> str:
    try:
        return path.relative_to(config.ROOT_DIR).as_posix()
    except ValueError:
        return path.as_posix()


def _key(inputs: list[Path]) -> str:
    digest = hashlib.sha1()
    for path in sorted(set(inputs), key=_normalized_label):
        digest.update(_normalized_label(path).encode("utf-8"))
        if path.exists():
            data = path.read_bytes()
            if path.suffix.lower() in _TEXT_EXTS:
                data = data.replace(b"\r\n", b"\n")
            digest.update(hashlib.sha1(data).digest())
        else:
            digest.update(b"missing")
    return digest.hexdigest()[:16]


def cached(name: str, inputs: list[Path], build: Callable[[], Any]) -> Any:
    """Load `name` built from `inputs`, or build it, save it and return it."""
    key = _key(inputs)
    path = CACHE_DIR / f"{name}-{key}.pkl"
    if path.exists():
        try:
            with path.open("rb") as fh:
                return pickle.load(fh)
        except Exception:          # a torn or stale file is rebuilt, never trusted
            path.unlink(missing_ok=True)
    prebuilt = config.PREBUILT_DIR / f"{name}-{key}.pkl.gz"
    if prebuilt.exists():
        try:
            with gzip.open(prebuilt, "rb") as fh:
                return pickle.load(fh)
        except Exception:
            pass
    value = build()
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        for old in CACHE_DIR.glob(f"{name}-*.pkl"):
            if old != path:
                old.unlink(missing_ok=True)
        # Two processes building at once must not write into, or delete, each other's file.
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        with tmp.open("wb") as fh:
            pickle.dump(value, fh, protocol=pickle.HIGHEST_PROTOCOL)
        tmp.replace(path)
    except OSError:
        pass
    return value


def sources(*modules: Any) -> list[Path]:
    """The .py files of modules, as cache inputs: editing the code invalidates the cache."""
    return [Path(module.__file__) for module in modules]
