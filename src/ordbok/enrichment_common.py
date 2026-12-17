'Shared enrichment contracts, identities, and JSONL utilities.'

from __future__ import annotations
import hashlib
import json
import os
import re
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Iterable
from ordbok import transform



SCHEMA_VERSION = 2

REQUEST_VERSION = 3

REVIEW_SEED = 2026

SOURCE_HASH_VERSION = transform.SOURCE_HASH_VERSION

REGISTER_VALUES = {"", "formellt", "informellt", "vardagligt", "ålderdomligt", "nedsättande", "fackspråk"}

CONTENT_FIELDS = {"expanded_definition", "example", "nuances", "example_contrast", "usage_note", "entry_overview", "contrasts", "collocations", "register", "pronunciation_hint", "word_family"}

FULL_DEPTH_ONLY_FIELDS = ("nuances", "example_contrast", "usage_note", "entry_overview", "pronunciation_hint", "word_family")

RESPONSE_FIELDS = {"schema_version", "request_id", "run_id", "source_hash", *CONTENT_FIELDS}

VALIDATION_FIELDS = {"schema_version", "request_id", "validation_run_id", "generation_run_id", "candidate_hash", "decision", "checks", "issue_codes"}

REQUIRED_CHECKS = {"meaning", "part_of_speech", "natural_example", "semantic_distinction", "style"}

CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

MARKUP_RE = re.compile(r"<[^>]+>")

SENTENCE_END_RE = re.compile(r"[.!?](?:\s|$)")

CROSS_REFERENCE_RE = re.compile(r"\^([^^]+)\^")

REQUEST_METADATA = ("sense_key", "request_version", "priorities")

class ContractError(ValueError):
    pass

def canonical(value: str) -> str:
    return unicodedata.normalize("NFC", " ".join(value.split()))

def digest_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()

def digest_json(value: Any) -> str:
    return digest_bytes(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())

def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    with path.open(encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise ContractError(f"{path}:{line_no}: malformed JSON: {error.msg}") from error
            if not isinstance(row, dict):
                raise ContractError(f"{path}:{line_no}: object required")
            identity = row.get("request_id")
            if identity and identity in seen:
                raise ContractError(f"{path}:{line_no}: duplicate request_id {identity}")
            if identity:
                seen.add(identity)
            rows.append(row)
    return rows

def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

def append_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    """Append one complete batch and flush it before reporting progress."""
    payload = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows).encode("utf-8")
    if not payload:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        offset = 0
        while offset < len(payload):
            offset += os.write(descriptor, payload[offset:])
        os.fsync(descriptor)
    finally:
        os.close(descriptor)

def source_hash(lemma: ET.Element) -> str:
    return transform.lemma_source_hash(lemma)

def identity_for(lemma: ET.Element, source_kind: str) -> dict[str, str]:
    headword, homograph = transform.split_headword(transform.child_text(lemma, "form"))
    return {
        "headword": canonical(headword).casefold(),
        "homograph": homograph,
        "part_of_speech": canonical(transform.strip_lexin_markup(transform.child_text(lemma, "pos"))),
        "source_kind": source_kind,
        "source_hash": source_hash(lemma),
    }
