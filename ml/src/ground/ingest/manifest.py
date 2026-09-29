"""Download manifest (§5.3): one JSON line per retrieved file."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class ManifestRecord:
    provider: str
    query: str              # URL or query parameters, enough to repeat the download
    retrieved_at: str       # ISO 8601 UTC
    licence: str
    checksum_sha256: str
    processing_version: str
    path: str


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: "str | Path") -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def append(manifest_path: "str | Path", record: ManifestRecord) -> None:
    p = Path(manifest_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf8") as fh:
        fh.write(json.dumps(asdict(record), sort_keys=True) + "\n")
