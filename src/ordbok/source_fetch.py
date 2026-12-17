'Fetch pinned source inputs and verify their hashes.'

from __future__ import annotations
import json
import urllib.request
from pathlib import Path

from ordbok.enrichment_common import ContractError, digest_bytes


def update_sources(manifest_path: Path, directory: Path, update_lock: bool) -> None:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    directory.mkdir(parents=True, exist_ok=True)
    for name, source in manifest["sources"].items():
        target = directory / source["filename"]
        if not target.exists():
            if not source.get("download_url"):
                raise ContractError(f"{name}: export {source['filename']} manually from {source['resource_url']}")
            urllib.request.urlretrieve(source["download_url"], target)
        actual = digest_bytes(target.read_bytes())
        if source.get("sha256") and source["sha256"] != actual and not update_lock:
            raise ContractError(f"{name}: SHA-256 mismatch")
        if update_lock:
            source["sha256"] = actual
    if update_lock:
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
