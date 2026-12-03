"""Additive ST-02 transaction boundary; legacy workflow guards remain intact."""

from copy import deepcopy
from datetime import UTC, datetime
from uuid import UUID

from jewelai_domain.clarification_state import evidence_hash
from jewelai_domain.models_v1_1 import migrate_design_revision_v1_to_v1_1
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from .models import (
    ClarificationRoundTurnRow,
    DesignSessionRow,
    InitialConversationTurnRow,
    MessageRow,
)
from .preparations import locked_reader
from .repository import EnrichmentIntegrityError, NotFoundError, StaleRevisionError


def verified(db, row, sid, oid):
    p = row.payload
    message = db.get(MessageRow, row.message_id)
    if (
        row.organization_id != oid
        or row.session_id != sid
        or p["session_id"] != str(sid)
        or p["organization_id"] != str(oid)
        or p["request"]["request_id"] != str(row.request_id)
        or p["request"]["expected_revision_id"] != str(row.parent_revision_id)
        or p["result_revision_id"] != str(row.result_revision_id)
        or p["design_id"] != str(row.design_id)
        or p["sequence"] != row.sequence
        or p["message_id"] != str(row.message_id)
        or evidence_hash(p) != row.payload_hash
        or message is None
        or message.session_id != sid
        or message.actor != "user"
        or message.content != p["source_text"]
        or p["request"]["action"] != "admit"
        and (
            message.created_at.replace(tzinfo=UTC)
            if message.created_at.tzinfo is None
            else message.created_at
        )
        != datetime.fromisoformat(p["created_at"])
        or (row.delivery_payload is None) != (row.delivery_hash is None)
        or row.delivery_payload is not None
        and evidence_hash(row.delivery_payload) != row.delivery_hash
    ):
        raise EnrichmentIntegrityError("ST-02 source/delivery hash or scope mismatch")
    return deepcopy(dict(input=p, input_hash=row.payload_hash, delivery=row.delivery_payload))


def history(repository, sid, oid):
    repository.get_design_session(sid, oid)
    with repository._session_factory() as db:
        return tuple(
            verified(db, row, sid, oid)
            for row in db.scalars(
                select(ClarificationRoundTurnRow)
                .where(ClarificationRoundTurnRow.session_id == sid)
                .order_by(ClarificationRoundTurnRow.sequence)
            )
        )


def commit(repository, *, sid, oid, message, payload, revisions, verify):
    """One decision + source + optional exact lossless upgrade/field edit, atomically."""
    request = payload["request"]
    rid, expected = UUID(request["request_id"]), UUID(request["expected_revision_id"])
    try:
        with repository._session_factory.begin() as db:
            session = db.scalar(repository._scoped_session_query(sid, oid).with_for_update())
            if session is None:
                raise NotFoundError("Session not found")
            retained = db.get(ClarificationRoundTurnRow, (sid, rid))
            if retained is not None:
                if verified(db, retained, sid, oid)["input"]["request"] != request:
                    raise StaleRevisionError("Request identity has different input")
                return False
            initial = db.get(InitialConversationTurnRow, sid)
            if (
                initial is None
                or initial.reply_payload is None
                or initial.input_hash != payload["initial_hash"]
            ):
                raise StaleRevisionError("Verified delivered first turn is required")
            rows = list(
                db.scalars(
                    select(ClarificationRoundTurnRow)
                    .where(ClarificationRoundTurnRow.session_id == sid)
                    .order_by(ClarificationRoundTurnRow.sequence)
                )
            )
            if (
                session.current_revision_id != expected
                or len(rows) + 1 != payload["sequence"]
                or rows
                and rows[-1].delivery_payload is None
            ):
                raise StaleRevisionError("State or clarification context changed")
            if message is not None and (
                message.session_id != sid
                or message.actor != "user"
                or message.content != request["text"]
            ):
                raise EnrichmentIntegrityError("ST-02 message differs from submitted source")
            parent = repository._locked_revision(db, sid, expected)
            for revision in revisions:
                if parent.schema_version == "1.0.0" and revision.schema_version == "1.1.0":
                    exact = migrate_design_revision_v1_to_v1_1(
                        repository._domain_revision(parent),
                        revision_id=revision.revision_id,
                        created_at=revision.created_at,
                        source=revision.event.source,
                        reason=revision.event.reason,
                    )
                    if exact != revision:
                        raise EnrichmentIntegrityError(
                            "Upgrade differs from exact stored-parent migration"
                        )
                else:
                    repository._validate_next_revision(parent, revision)
                parent = repository._revision_row(sid, revision)
                db.add(parent)
                db.flush()
            if str(parent.revision_id) != payload["result_revision_id"]:
                raise EnrichmentIntegrityError("Result revision mismatch")
            # CAS is effective on SQLite as well as the PostgreSQL session lock.
            updated = db.execute(
                update(DesignSessionRow)
                .where(
                    DesignSessionRow.session_id == sid,
                    DesignSessionRow.current_revision_id == expected,
                )
                .values(
                    current_revision_id=parent.revision_id,
                    design_schema_version=parent.schema_version,
                    updated_at=datetime.fromisoformat(payload["created_at"]),
                )
            )
            if updated.rowcount != 1:
                raise StaleRevisionError("Concurrent clarification won CAS")
            if message is not None:
                db.add(message)
                db.flush()
            row = ClarificationRoundTurnRow(
                session_id=sid,
                organization_id=oid,
                request_id=rid,
                sequence=payload["sequence"],
                message_id=UUID(payload["message_id"]),
                design_id=parent.design_id,
                parent_revision_id=expected,
                result_revision_id=parent.revision_id,
                payload=payload,
                payload_hash=evidence_hash(payload),
                delivery_payload=None,
                delivery_hash=None,
                created_at=datetime.fromisoformat(payload["created_at"]),
            )
            db.add(row)
            db.flush()
            verify(locked_reader(db))
        return True
    except IntegrityError:
        # The service re-reads the winning same-ID receipt; otherwise a genuine conflict.
        raise StaleRevisionError(
            "Concurrent clarification source or turn already committed"
        ) from None


def deliver(repository, *, sid, oid, request_id, input_hash, delivery, verify):
    with repository._session_factory.begin() as db:
        session = db.scalar(repository._scoped_session_query(sid, oid).with_for_update())
        if session is None:
            raise NotFoundError("Session not found")
        row = db.get(ClarificationRoundTurnRow, (sid, request_id))
        if row is None:
            raise NotFoundError("Clarification turn not found")
        record = verified(db, row, sid, oid)
        if row.delivery_payload is not None:
            return False
        if (
            record["input_hash"] != input_hash
            or session.current_revision_id != row.result_revision_id
        ):
            raise StaleRevisionError("Clarification delivery is stale")
        row.delivery_payload, row.delivery_hash = delivery, evidence_hash(delivery)
        db.flush()
        verify(locked_reader(db))
    return True
