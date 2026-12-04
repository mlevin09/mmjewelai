"""Explicit retirement boundary for historical Knowledge1 continuation proofs.

Rows, source messages, State snapshots and their hashes remain unchanged. No
old record is replayed or reconstructed through the new KB2 contract.
"""

from jewelai_domain.retired_knowledge import retired_knowledge


def read_native_frame(service, repository, session_id, organization_id):
    service._require_native_workflow(session_id, organization_id, repository=repository)


preservation_field = retired_knowledge
_native_roots = retired_knowledge
