"""Frozen historical record types only; no Knowledge1 loading or execution."""

import hashlib
import json

from .retired_knowledge import retired_knowledge


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


KnowledgeArtifactStoreV1_1 = retired_knowledge
