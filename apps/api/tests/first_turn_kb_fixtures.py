"""Published test-only KB2 source fixtures shared by natural-turn HTTP tests."""

from conftest import ROOT
from jewelai_persistence import create_session_factory
from jewelai_persistence.kb_models import KbChangeLogRow, KbReleaseRow
from jewelai_persistence.knowledge_kb import KbAdmin
from jewelai_persistence.knowledge_kb_pilot import load_seed, read_seed
from sqlalchemy import event, func, select

PIN = "test-first-turn-kb2"


def publish_source_fixture(engine, *, publish=True):
    """Use the existing source/profile qualification, with no invented VERIFIED rows."""
    factory = create_session_factory(engine)
    with factory() as db:
        if db.get(KbReleaseRow, PIN) is not None:
            return factory
    if engine.dialect.name == "sqlite":
        # SQLite does not autogenerate the PostgreSQL BIGINT audit identity.
        def audit_ids(session, *_):
            serial = session.scalar(select(func.max(KbChangeLogRow.change_id))) or 0
            for row in session.new:
                if isinstance(row, KbChangeLogRow) and row.change_id is None:
                    serial += 1
                    row.change_id = serial

        event.listen(factory, "before_flush", audit_ids)
    with factory.begin() as db:
        report = load_seed(
            db, read_seed(ROOT / "data/knowledge-kb/pilot-v1.6.2.json"), "test-first-turn"
        )
        assert (report["verified"], report["reference_only"], report["rejected"]) == (68, 217, 2)
        if publish:
            KbAdmin(db, "test-first-turn").publish(
                PIN, "source fixture, not professional activation"
            )
    return factory
