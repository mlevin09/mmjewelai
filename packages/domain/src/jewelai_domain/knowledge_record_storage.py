"""Frozen historical record types only; no Knowledge1 loading or execution."""

from .models import ImmutableModel
from .retired_knowledge import retired_knowledge


class KnowledgeArtifactStorageError(ValueError):
    """Raised when a durable artifact is missing, mutable, or fails integrity checks."""


class StoredKnowledgeArtifact(ImmutableModel):
    package_id: str
    artifact_version: str
    source_sha256: str
    runtime_sha256: str
    manifest_sha256: str
    release_path: str


KnowledgeArtifactStore = retired_knowledge
