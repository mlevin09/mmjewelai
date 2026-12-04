"""Internal conversational adapter boundary; drafts carry no State authority.

No provider, route, persistence contract or catalog activation is selected here.
The caller supplies the actual committed revision and an already verified release.
Canonical State and source Parser evidence are separate immutable context strings;
the adapter cannot mutate either through a shared ORM object or nested dictionary.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol
from uuid import UUID

from jewelai_domain.retired_knowledge import retired_knowledge

if TYPE_CHECKING:
    from .semantic_proposal import SemanticProposal


@dataclass(frozen=True)
class ConversationContext:
    message_id: UUID
    original_text: str
    locale: str
    role_id: str
    committed_revision_json: str
    source_parse_json: str
    knowledge_binding_json: str
    # US-01 supplies scoped, verified data; defaults preserve the original internal adapter.
    turn_binding_json: str = "{}"
    semantic_evidence_json: str = "{}"
    safe_reply_options_json: str = "[]"


@dataclass(frozen=True)
class UntrustedConversationDraft:
    """Requires server-side claim validation before any future storage or delivery."""

    text: str
    provider: str
    model: str
    prompt_version: str


class ConversationModel(Protocol):
    def interpret(self, context: ConversationContext) -> "SemanticProposal":
        """Primary interpretation; no Parser-derived meaning or State write."""
        ...

    def draft_reply(self, context: ConversationContext) -> UntrustedConversationDraft:
        """No State write, arbitrary tool execution or implicit provider authorization."""
        ...


# Historical builder is not a shipping replay path. DTOs above remain immutable.

build_conversation_context = retired_knowledge
