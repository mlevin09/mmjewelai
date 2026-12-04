"""Typed KB2 cycle access and the existing session-first transaction boundary.

No table, historical record, session Knowledge1 pin or legacy decoder is changed.
The source_contract and knowledge_contract_version discriminate new rows. Legacy
release columns are indexed mirrors of the real KB2 release/manifest, not an L/F
runtime or validation report; the exact KB2 binding remains authoritative in payload.
"""

from copy import deepcopy
from datetime import UTC, datetime
from uuid import UUID

from jewelai_domain.clarification_state import evidence_hash
from jewelai_domain.kb2_source import SOURCE_CONTRACT
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from .models import DesignSessionRow, EnrichmentCycleRow, MessageRow
from .preparations import _authorize_and_lock, locked_reader
from .repository import EnrichmentIntegrityError, StaleRevisionError


def rows(repository, sid, oid):
    repository.get_design_session(sid, oid)
    with repository._session_factory() as db:
        result = []
        for row in db.scalars(
            select(EnrichmentCycleRow)
            .where(EnrichmentCycleRow.session_id == sid)
            .order_by(EnrichmentCycleRow.cycle_number)
        ):
            if row.source_contract != SOURCE_CONTRACT:
                raise EnrichmentIntegrityError("Native source profiles cannot be mixed")
            p = deepcopy(row.result_payload)
            binding = p["knowledge_binding"]
            if (
                p["source_contract"] != SOURCE_CONTRACT
                or p["cycle_id"] != str(row.enrichment_cycle_id)
                or p["sequence"] != row.cycle_number
                or p["session_id"] != str(sid)
                or p["organization_id"] != str(oid)
                or p["result_revision_id"] != str(row.specification_revision_id)
                or row.enrichment_version != "4.0.0"
                or row.knowledge_contract_version != "2.0.0"
                or row.knowledge_package_id != binding["release_id"]
                or row.knowledge_artifact_version != "2.0.0"
                or row.knowledge_runtime_sha256 != binding["manifest_checksum"]
                or row.knowledge_validation_report_sha256 != binding["manifest_checksum"]
                or row.content_hash
                != evidence_hash({k: v for k, v in p.items() if k != "content_hash"})
                or p["content_hash"] != row.content_hash
                or datetime.fromisoformat(p["created_at"])
                != (
                    row.created_at.replace(tzinfo=UTC)
                    if row.created_at.tzinfo is None
                    else row.created_at
                )
            ):
                raise EnrichmentIntegrityError("KB2 cycle metadata or source hash mismatch")
            result.append(p)
        return tuple(result)


def transaction(repository, sid, oid, principal_id, operation):
    try:
        with repository._session_factory.begin() as db:
            session = _authorize_and_lock(repository, db, oid, sid, principal_id)
            if db.bind.dialect.name == "sqlite":
                db.execute(
                    update(DesignSessionRow)
                    .where(DesignSessionRow.session_id == sid)
                    .values(current_revision_id=DesignSessionRow.current_revision_id)
                )
                db.refresh(session)
            return operation(db, locked_reader(db), session)
    except IntegrityError as exc:
        raise StaleRevisionError("Concurrent KB2 native command") from exc


def inline_message(db, session_id, message_id, content, created_at):
    """Called only under the existing authorized session transaction, after replay/CAS.

    Never adopt a pre-existing UUID, even with identical text in this session. Only
    replay of its original command can reuse an inline-created source Message.
    """
    if db.get(MessageRow, message_id) is not None:
        raise StaleRevisionError("Inline source Message ID is unavailable")
    message = MessageRow(
        message_id=message_id,
        session_id=session_id,
        actor="user",
        content=content,
        created_at=created_at,
    )
    db.add(message)
    db.flush()
    return message


def append(db, session, repository, payload, revision):
    if revision.revision_id != session.current_revision_id:
        parent = repository._locked_revision(db, session.session_id, session.current_revision_id)
        repository._validate_next_revision(parent, revision)
        db.add(repository._revision_row(session.session_id, revision))
        db.flush()
        changed = db.execute(
            update(DesignSessionRow)
            .where(
                DesignSessionRow.session_id == session.session_id,
                DesignSessionRow.current_revision_id == session.current_revision_id,
            )
            .values(
                current_revision_id=revision.revision_id,
                design_schema_version=revision.schema_version,
                updated_at=revision.created_at,
            )
        )
        if changed.rowcount != 1:
            raise StaleRevisionError("Concurrent KB2 correction revision")
    binding = payload["knowledge_binding"]
    db.add(
        EnrichmentCycleRow(
            enrichment_cycle_id=UUID(payload["cycle_id"]),
            session_id=session.session_id,
            cycle_number=payload["sequence"],
            specification_revision_id=revision.revision_id,
            source_contract=SOURCE_CONTRACT,
            knowledge_contract_version="2.0.0",
            knowledge_package_id=binding["release_id"],
            knowledge_artifact_version="2.0.0",
            knowledge_runtime_sha256=binding["manifest_checksum"],
            knowledge_validation_report_sha256=binding["manifest_checksum"],
            enrichment_version="4.0.0",
            result_payload=payload,
            content_hash=payload["content_hash"],
            created_at=datetime.fromisoformat(payload["created_at"]),
        )
    )
    db.flush()
