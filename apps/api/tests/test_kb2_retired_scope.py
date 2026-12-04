"""Retirement keeps native call signatures and tenant checks; it grants no workflow."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from jewelai_domain.retired_knowledge import RetiredKnowledgeContract
from jewelai_persistence import NotFoundError

from jewelai_api.prompt_enrichment_runtime import PromptEnrichmentRuntimeService


@pytest.mark.parametrize(
    "method",
    [
        "apply_scoped_user_correction",
        "apply_persisted_user_correction",
        "record_clarification_answer",
        "record_persisted_clarification_answer",
    ],
)
@pytest.mark.parametrize("owned", [True, False])
def test_retired_native_writer_checks_original_organization_argument(method, owned):
    sid, oid = uuid4(), uuid4()
    calls = []

    def get_session(session_id, organization_id):
        calls.append((session_id, organization_id))
        if not owned:
            raise NotFoundError("Not in tenant scope")
        return SimpleNamespace()

    service = PromptEnrichmentRuntimeService(
        SimpleNamespace(get_design_session=get_session), None, clock=None, uuid_factory=None
    )
    request = SimpleNamespace(session_id=sid)
    with pytest.raises(RetiredKnowledgeContract if owned else NotFoundError):
        if method == "record_clarification_answer":
            # Authority belongs to the answer's session, not an unrelated plan argument.
            service.record_clarification_answer(
                oid, SimpleNamespace(session_id=uuid4()), request, answer_record_id=uuid4()
            )
        elif method == "apply_scoped_user_correction":
            service.apply_scoped_user_correction(organization_id=oid, correction=request)
        else:
            getattr(service, method)(organization_id=oid, request=request)
    assert calls == [(sid, oid)]
