"""Published KB2 service pin used by versioned source/State evidence."""

from dataclasses import dataclass

from jewelai_domain.kb_contract import KnowledgeKbError
from jewelai_persistence.knowledge_kb import KnowledgeApi


@dataclass(frozen=True)
class FirstTurnKnowledge:
    """Request-local access to one explicitly pinned, published KB2 release."""

    api: KnowledgeApi
    release_id: str | None
    expected_checksum: str | None = None

    def require_published(self):
        release = _published_release(self.api, self.release_id)
        if self.expected_checksum is not None and release["checksum"] != self.expected_checksum:
            raise KnowledgeKbError("payload_conflict", "KB2 configured checksum mismatch")
        return release

    def diagnostics(self):
        result = {
            "configured_release_id": self.release_id,
            "configured_checksum": self.expected_checksum,
            "verified_release_id": None,
            "verified_checksum": None,
            "status": "unconfigured" if not self.release_id else "unverified",
        }
        try:
            release = self.require_published()
        except KnowledgeKbError as exc:
            return {**result, "failure_code": exc.code}
        return {
            **result,
            "status": "published_qualified_read",
            "verified_release_id": release["release_id"],
            "verified_checksum": release["checksum"],
            "policy_revision_ids": release["policy_revision_ids"],
            "validation_profile_revision_ids": release["validation_profile_revision_ids"],
        }


def _published_release(api, release_id):
    if not release_id or release_id == "active":
        raise KnowledgeKbError("release_not_found", "an explicit KB2 release pin is required")
    release = api.get_release(release_id)
    if (
        release["release_id"] != release_id
        or release["contract_version"] != "2.0.0"
        or not release["available"]
        or not release["policy_revision_ids"]
        or not release["validation_profile_revision_ids"]
        or "prompt" not in release["supported_uses"]
    ):
        raise KnowledgeKbError("release_unavailable", "first-turn qualification requires KB2")
    return release
