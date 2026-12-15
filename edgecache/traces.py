"""Real-world trace readers and a checksum-verified downloader.

Supported formats
* ``oracle_general``  libCacheSim binary: packed little-endian
                      <uint32 time, uint64 obj_id, uint32 size, int64 next_access_vtime>
* ``lcs_csv``         "time, object, size, next_access_vtime" (libCacheSim CSV,
                      used by the Twitter cache traces)
* ``cloudphysics_csv`` "version,time,op,size,lbn" block I/O (key = logical block number)
* ``plain``           one key per line
* ``msr_csv``         MSR Cambridge "Timestamp,Hostname,DiskNumber,Type,Offset,Size,ResponseTime";
                      key = 4 KiB block (Offset // 4096)

Real traces are NOT committed to the repository. ``download`` fetches them from a
pinned commit of libCacheSim (Apache-2.0) and verifies SHA-256 before use.
"""
from __future__ import annotations

import hashlib
import os
import struct
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass

_LCS = "https://raw.githubusercontent.com/1a1a11a/libCacheSim/7f5efb5930ddb339cb72cc51ec31687b5ad172b2/data/"


@dataclass(frozen=True)
class TraceSpec:
    name: str
    url: str
    sha256: str
    fmt: str
    description: str


REGISTRY: dict[str, TraceSpec] = {
    "twitter52": TraceSpec(
        "twitter52", _LCS + "twitter_cluster52.csv",
        "cf4d37d041569bb30c3bc32b7b54dd40b40438c53ee72e4919acf810063d189a", "lcs_csv",
        "Twitter in-memory cache, cluster 52 (Yang et al., OSDI'20): 1M key-value requests"),
    "cloudphysics": TraceSpec(
        "cloudphysics", _LCS + "cloudPhysicsIO.oracleGeneral.bin",
        "65438dd7b2d3dec7ffe8a5c9348045da92de3311f339b7b59c9a0a44e6050dea", "oracle_general",
        "CloudPhysics VM block I/O (Waldspurger et al., FAST'15): 113K block requests"),
}

_REC = struct.Struct("<IQIq")


def read_oracle_general(path: str) -> Iterator[int]:
    with open(path, "rb") as fh:
        while chunk := fh.read(_REC.size * 8192):
            for _, obj, _, _ in _REC.iter_unpack(chunk[: len(chunk) - len(chunk) % _REC.size]):
                yield obj


def read_lcs_csv(path: str) -> Iterator[int]:
    with open(path) as fh:
        for line in fh:
            if line.startswith("#") or not line.strip():
                continue
            yield int(line.split(",", 2)[1])


def read_cloudphysics_csv(path: str) -> Iterator[int]:
    with open(path) as fh:
        next(fh, None)  # header
        for line in fh:
            if line.strip():
                yield int(line.rsplit(",", 1)[1])


def read_plain(path: str) -> Iterator[int | str]:
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            if s:
                yield int(s) if s.isdigit() else s


def read_msr_csv(path: str, block: int = 4096) -> Iterator[int]:
    with open(path) as fh:
        for line in fh:
            parts = line.split(",")
            if len(parts) >= 6 and parts[4].isdigit():
                yield int(parts[4]) // block


READERS = {"oracle_general": read_oracle_general, "lcs_csv": read_lcs_csv,
           "cloudphysics_csv": read_cloudphysics_csv, "plain": read_plain, "msr_csv": read_msr_csv}


def load(path: str, fmt: str, limit: int | None = None) -> list:
    if fmt not in READERS:
        raise ValueError(f"unknown format {fmt!r}; choose from {sorted(READERS)}")
    out = []
    for i, k in enumerate(READERS[fmt](path)):
        if limit is not None and i >= limit:
            break
        out.append(k)
    return out


def cache_dir() -> str:
    d = os.environ.get("EDGECACHE_DATA") or os.path.join(os.path.expanduser("~"), ".cache", "edgecache")
    os.makedirs(d, exist_ok=True)
    return d


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def download(name: str, force: bool = False) -> str:
    """Download a registered trace (once) and verify its checksum. Returns the local path."""
    spec = REGISTRY[name]
    path = os.path.join(cache_dir(), os.path.basename(spec.url))
    if os.path.exists(path) and not force and _sha256(path) == spec.sha256:
        return path
    tmp = path + ".part"
    with urllib.request.urlopen(spec.url, timeout=120) as r, open(tmp, "wb") as out:
        while block := r.read(1 << 20):
            out.write(block)
    digest = _sha256(tmp)
    if digest != spec.sha256:
        os.remove(tmp)
        raise OSError(f"checksum mismatch for {name}: expected {spec.sha256}, got {digest}")
    os.replace(tmp, path)
    return path


def load_registered(name: str, limit: int | None = None) -> list:
    return load(download(name), REGISTRY[name].fmt, limit)
