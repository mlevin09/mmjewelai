"""Focused service logic proofs. PostgreSQL-only invariants have separate guarded tests."""

import copy
from dataclasses import replace
from unittest.mock import Mock
from uuid import UUID

import pytest
from jewelai_domain.kb_contract import KnowledgeKbError, canonical_json, sha256_hex
from jewelai_persistence import Base, create_database_engine, create_session_factory
from jewelai_persistence.kb_models import KbChangeLogRow
from jewelai_persistence.knowledge_kb import KbAdmin, KbPublishBlocked, verify_portable
from jewelai_persistence.knowledge_kb_pilot import load_seed, read_seed
from sqlalchemy import event, func, select
from test_conversation_model import context_inputs as context_inputs
from test_professional_knowledge_http import real_config as real_config


@pytest.fixture
def local(tmp_path):
    engines = []

    def make(name):
        engine = create_database_engine("sqlite+pysqlite:///" + str(tmp_path / (name + ".sqlite")))
        engines.append(engine)
        Base.metadata.create_all(engine)
        factory = create_session_factory(engine)
        serial = [0]

        def ids(session, *_):
            # SQLite service-logic fixture only; this is not trigger/migration proof.
            for row in session.new:
                if isinstance(row, KbChangeLogRow) and row.change_id is None:
                    serial[0] += 1
                    row.change_id = serial[0]

        event.listen(factory, "before_flush", ids)
        return engine, factory

    yield make
    for engine in engines:
        engine.dispose()


def publish(factory):
    with factory.begin() as db:
        report = load_seed(db, read_seed(), "synthetic-local")
        admin = KbAdmin(db, "synthetic-local")
        admin.publish("test-release", "synthetic local proof", None)
        package = admin.export_release("test-release")
    return package, report


def test_portable_complete_provenance_replay_and_tamper_rollback(local):
    _, source = local("source")
    target_engine, target = local("target")
    package, _ = publish(source)
    assert package["legacy_map"] and package["package_version"] == "2.0.0"
    _invalid_source_audit_is_rejected_before_session_access(package)
    _invalid_release_audit_is_rejected_before_session_access(package)
    with target.begin() as db:
        admin = KbAdmin(db, "different-importer")
        admin.import_release(package)
        assert admin.export_release("test-release") == package
        assert canonical_json(admin.export_release("test-release")["provenance"]) == canonical_json(
            package["provenance"]
        )
        # The persisted revision audit, not only the seal copy, retains the source author.
        from jewelai_persistence.kb_models import KbClaimRevisionRow
        from jewelai_persistence.knowledge_kb import ARTIFACTS

        for group, rows in (
            (
                "claims",
                [
                    (KbClaimRevisionRow, c["revision_id"], c["revision_id"])
                    for c in package["claims"]
                ],
            ),
            (
                "artifacts",
                [
                    (
                        ARTIFACTS[a["kind"]][0],
                        a["payload"]["revision_id"],
                        a["kind"] + ":" + a["payload"]["revision_id"],
                    )
                    for a in package["artifacts"]
                ],
            ),
        ):
            for model, rid, key in rows:
                revision = db.get(model, rid)
                assert {
                    "reason": revision.reason,
                    "created_by": revision.created_by,
                    "created_at": revision.created_at.isoformat(),
                } == package["provenance"][group][key]
        admin.import_release(copy.deepcopy(package))
        from jewelai_persistence.knowledge_kb import PORTABLE_V1_KEYS

        legacy = {k: v for k, v in package.items() if k in PORTABLE_V1_KEYS}
        assert admin.import_release(legacy).checksum == package["checksum"]
    _, empty = local("legacy-empty")
    with empty.begin() as db:
        with pytest.raises(KnowledgeKbError, match="v1 lacks complete provenance"):
            KbAdmin(db, "legacy-reader").import_release(legacy)
    for field in ("legacy_map", "claims", "artifacts"):
        bad = copy.deepcopy(package)
        if field == "legacy_map":
            bad[field][0]["explanation"] = "changed provenance"
        elif field == "claims":
            bad[field][0]["value"] = {"num": "999"}
        else:
            bad[field][0]["payload"]["reason"] = "changed source"
        # Both stale digest and rehashed conflicting replay must fail.
        for rehash in (False, True):
            if rehash:
                bad["package_digest"] = sha256_hex(
                    {k: v for k, v in bad.items() if k != "package_digest"}
                )
            with target.begin() as db:
                with pytest.raises(KnowledgeKbError):
                    KbAdmin(db, "attacker").import_release(bad)
                assert KbAdmin(db, "reader").export_release("test-release") == package
    with target_engine.connect() as db:
        assert db.scalar(select(func.count()).select_from(KbChangeLogRow)) > 0


def _invalid_source_audit_is_rejected_before_session_access(package):
    for group in ("claims", "artifacts"):
        key = next(iter(package["provenance"][group]))
        original = package["provenance"][group][key]
        malformed = [{}, None, [], "invented-audit"]
        malformed.extend({k: v for k, v in original.items() if k != field} for field in original)
        for field, values in {
            "reason": (None, 7, "", " "),
            "created_by": (None, [], "", " ", "x" * 129),
            "created_at": (None, 123, "", "not-a-time", "2026-11-29", "2026-02-30T12:00:00"),
        }.items():
            malformed.extend({**original, field: value} for value in values)
        for invalid in malformed:
            bad = copy.deepcopy(package)
            bad["provenance"][group][key] = invalid
            bad["package_digest"] = sha256_hex(
                {k: v for k, v in bad.items() if k != "package_digest"}
            )
            # A valid digest must not substitute for the required original audit structure.
            with pytest.raises(KnowledgeKbError, match="portable package integrity failed"):
                verify_portable(bad)
            session = Mock()
            with pytest.raises(KnowledgeKbError, match="portable package integrity failed"):
                KbAdmin(session, "must-not-become-source-author").import_release(bad)
            assert session.mock_calls == []  # not even a savepoint/flush or replay lookup


def _invalid_release_audit_is_rejected_before_session_access(package):
    original = package["provenance"]["release"]
    for timestamp in (
        "2026-11-29T12:00:00",
        "2026-11-29T12:00:00.123456+02:00",
        "2026-11-29T10:00:00Z",
    ):
        valid = copy.deepcopy(package)
        valid["provenance"]["release"]["published_at"] = timestamp
        valid["package_digest"] = sha256_hex(
            {k: v for k, v in valid.items() if k != "package_digest"}
        )
        verify_portable(valid)
        assert valid["provenance"]["release"]["published_at"] == timestamp
    malformed = [{k: v for k, v in original.items() if k not in {"published_by", "published_at"}}]
    malformed.extend([{}, None, [], "invented-audit"])
    malformed.extend({k: v for k, v in original.items() if k != field} for field in original)
    malformed.append({**original, "invented": "audit"})
    for field, values in {
        "published_by": (None, [], "", " ", "x" * 129),
        "published_at": (None, 123, "", "not-a-time", "2026-11-29", "2026-02-30T12:00:00"),
        "kind": (None, [], "", "draft"),
        "base_release_id": ([], 1, "", " ", "x" * 81, "different-parent"),
        "changelog": (None, [], "", " ", "different changelog"),
        "checksum": (None, [], "", "0" * 64),
        "manifest": (None, [], {}),
        "validation_report": (None, [], {}, {"errors": [], "warnings": []}),
        "diff_report": (None, [], {}, {"base_release_id": None}),
    }.items():
        malformed.extend({**original, field: value} for value in values)
    for field in ("errors", "warnings", "counts"):
        report = original["validation_report"]
        malformed.append(
            {**original, "validation_report": {k: v for k, v in report.items() if k != field}}
        )
        malformed.append({**original, "validation_report": {**report, field: "invalid"}})
    for field in original["diff_report"]:
        report = original["diff_report"]
        malformed.append(
            {**original, "diff_report": {k: v for k, v in report.items() if k != field}}
        )
        malformed.append({**original, "diff_report": {**report, field: 7}})
    malformed.extend(
        {**original, "validation_report": {**original["validation_report"], **change}}
        for change in ({"errors": ["publication failed"]}, {"warnings": [7]}, {"counts": {}})
    )
    malformed.extend(
        {
            **original,
            "diff_report": {**original["diff_report"], "status_or_permission_changes": change},
        }
        for change in ([{}], [{"claim_id": "x", "from": [], "to": ["VERIFIED", "p"]}])
    )
    bad_provenance = [{**package["provenance"], "release": audit} for audit in malformed]
    bad_provenance.extend([{}, None, [], "invented-provenance"])
    bad_provenance.extend(
        {k: v for k, v in package["provenance"].items() if k != field}
        for field in package["provenance"]
    )
    for provenance in bad_provenance:
        bad = copy.deepcopy(package)
        bad["provenance"] = provenance
        bad["package_digest"] = sha256_hex({k: v for k, v in bad.items() if k != "package_digest"})
        with pytest.raises(KnowledgeKbError, match="portable package integrity failed"):
            verify_portable(bad)
        session = Mock()
        with pytest.raises(KnowledgeKbError, match="portable package integrity failed"):
            KbAdmin(session, "must-not-become-source-publisher").import_release(bad)
        assert session.mock_calls == []


def test_revert_observes_validation_before_new_publication(local, monkeypatch):
    engine, factory = local("revert")
    original, _ = publish(factory)
    for failure in ("invalid policy", "missing evidence", "invalid qualification"):
        with factory.begin() as db:
            admin = KbAdmin(db, "reverter")
            monkeypatch.setattr(
                admin, "validate", lambda *a, failure=failure: {"errors": [failure]}
            )
            with pytest.raises(KbPublishBlocked):
                admin.revert("test-release", "bad", "denied")
            assert admin.export_release("test-release") == original
            with pytest.raises(KnowledgeKbError):
                admin.export_release("bad")
    with factory.begin() as db:
        admin = KbAdmin(db, "reverter")
        reverted = admin.revert("test-release", "good", "approved local rollback")
        assert reverted.checksum == original["checksum"]
        assert admin.export_release("good")["legacy_map"] == original["legacy_map"]
        reverted_package = admin.export_release("good")
        # Revert composition parent differs from its comparison baseline, and
        # neither parent needs to exist in an independent import deployment.
        assert reverted_package["provenance"]["release"]["base_release_id"] == "test-release"
        assert reverted_package["provenance"]["release"]["diff_report"]["base_release_id"] is None
    _, independent = local("revert-import")
    with independent.begin() as db:
        admin = KbAdmin(db, "different-importer")
        admin.import_release(reverted_package)
        assert admin.export_release("good") == reverted_package
    import test_knowledge_kb_postgres as pg_cases

    with factory.begin() as db:
        KbAdmin(db, "fixture").activate("test-release", "local negative-control bootstrap")
    with monkeypatch.context() as scope:
        scope.setattr(pg_cases, "PILOT", "test-release")
        pg_cases._revert_revalidates_invalid_historical_compositions((engine, factory, None))


def test_all_sources_and_scope_and_fragment_proof():
    from jewelai_persistence.knowledge_kb_pilot import requalify

    attr = {"value_type": "range"}
    profile = {"profile_id": "ri", "method": "source_range", "params": {"precision": 3}}
    claim = dict(
        entity_id="gem.diamond",
        attribute_id="refractive_index",
        scope={},
        value={"min": "2.417", "max": "2.417"},
        value_kind="source_range",
        proposed_status="VERIFIED",
        permission_code="FACT_DISPLAY_RENDER_HINT",
        evidence=[
            {"ev_id": "fine", "source_value": {"num": "2.417"}},
            {"ev_id": "rounded", "source_value": {"num": "2.42"}},
        ],
    )
    sources = {
        "fine": {"title": "Diamond", "fragment": "RI 2.417"},
        "rounded": {"title": "Diamond", "fragment": "RI 2.42"},
    }
    assert requalify(claim, attr, profile, sources)["status"] == "VERIFIED"
    for change in ("conflict", "scope", "fragment", "range"):
        c = copy.deepcopy(claim)
        evidence = copy.deepcopy(sources)
        if change == "conflict":
            c["evidence"][1]["source_value"] = {"num": "2.5"}
            evidence["rounded"]["fragment"] = "RI 2.5"
        elif change == "scope":
            c["scope"] = {"origin": "synthetic"}
        elif change == "fragment":
            evidence["fine"]["title"] = "Ruby"
        else:
            c["value"] = {"min": "2.417", "max": "2.4171"}
        assert requalify(c, attr, profile, evidence)["status"] == "REFERENCE ONLY", change
    context = copy.deepcopy(claim)
    context["evidence"][1]["role"] = "context"
    sources["rounded"] = {"title": "Other context", "fragment": "Unrelated background"}
    assert requalify(context, attr, profile, sources)["status"] == "VERIFIED"
    alloy = dict(
        entity_id="metal.alloy.srm_925",
        entity_label="СрМ 925",
        attribute_id="density",
        scope={"alloy_grade": "СрМ 925", "document": "ГОСТ 30649-99"},
        value={"num": "10.36"},
        value_kind="exact",
        proposed_status="VERIFIED",
        permission_code="GOST_ALLOY_DENSITY_REFERENCE",
        evidence=[{"ev_id": "gost", "source_value": {"num": "10.36"}}],
    )
    density_profile = {
        "profile_id": "density",
        "method": "exact_number",
        "params": {"precision": 2},
    }
    records = {"gost": {"title": "ГОСТ 30649-99", "fragment": "СрМ 925 — 10.36 g/cm3"}}
    assert (
        requalify(alloy, {"value_type": "number"}, density_profile, records)["status"] == "VERIFIED"
    )
    records["gost"]["fragment"] = "Tables А.1 and Б.1 (density)"
    assert (
        requalify(alloy, {"value_type": "number"}, density_profile, records)["status"]
        == "REFERENCE ONLY"
    )


def test_real_http_requires_explicit_service_principal_not_tenant_role(local):
    from jewelai_persistence.models import OrganizationMembershipRow
    from test_knowledge_kb_http_postgres import _client

    from jewelai_api.knowledge_routes import KnowledgeHttpConfig

    engine, factory = local("http")
    publish(factory)
    with factory.begin() as db:
        KbAdmin(db, "fixture").register_caller(
            "consultant", "test consumer", ["release_metadata", "search"]
        )
    config = KnowledgeHttpConfig(enabled=True)
    with _client(engine, config) as denied:
        from jewelai_persistence.models import AuthPrincipalRow

        assert denied.get("/knowledge/releases/test-release").status_code == 403
        assert (
            denied.get(
                "/knowledge/releases/test-release", headers={"Authorization": ""}
            ).status_code
            == 401
        )
        with factory() as db:
            assert db.scalar(select(func.count()).select_from(AuthPrincipalRow)) == 0
        principal = UUID(denied.get("/me").json()["principal_id"])
        assert denied.post("/organizations", json={"name": "Synthetic tenant"}).status_code == 201
        for role in ("owner", "admin", "member"):
            with factory.begin() as db:
                db.scalar(
                    select(OrganizationMembershipRow).where(
                        OrganizationMembershipRow.principal_id == principal
                    )
                ).role = role
            assert denied.get("/knowledge/releases/test-release").status_code == 403
    with _client(engine, replace(config, service_principal_ids=(principal,))) as allowed:
        before = None
        with factory() as db:
            before = db.scalar(select(func.count()).select_from(KbChangeLogRow))
        assert allowed.get("/knowledge/releases/test-release").status_code == 200
        assert (
            allowed.get(
                "/knowledge/releases/test-release",
                headers={"X-Knowledge-Caller": "semantic_orchestrator"},
            ).status_code
            == 403
        )
        with factory() as db:
            assert db.scalar(select(func.count()).select_from(KbChangeLogRow)) == before
    with _client(engine, KnowledgeHttpConfig()) as disabled:
        assert disabled.get("/knowledge/releases/test-release").status_code == 404


@pytest.mark.parametrize(
    "locale,text_value",
    [
        ("ru", "Хочу элегантные серьги из белого золота с двумя сапфирами"),
        ("en", "I want elegant white gold earrings with two sapphires"),
    ],
)
def test_first_turn_kb2_published_read_and_no_source_substitution(
    local, context_inputs, locale, text_value
):
    from jewelai_persistence.knowledge_kb import KnowledgeApi
    from test_semantic_proposal import inputs

    from jewelai_api.first_turn_knowledge import read_first_turn_knowledge

    engine, factory = local("first-turn-kb2")
    package, _ = publish(factory)
    proposal, args = inputs(context_inputs, text_value, locale)
    api = KnowledgeApi(factory, "semantic_orchestrator")
    kwargs = {k: args[k] for k in ("text", "parsed", "dictionary", "locale")}
    release, evidence = read_first_turn_knowledge(api, "test-release", proposal, **kwargs)
    assert release["checksum"] == package["checksum"]
    stone = next(
        e for c, e in zip(proposal.changes, evidence, strict=True) if c.target == "stone.material"
    )
    assert stone.outcome == "qualified_read"
    assert {t.entity_id for t in stone.terms.candidates} == {"gem.corundum.sapphire"}
    assert stone.claims.claims
    assert all(
        c.release_id == "test-release" and "prompt" in c.allowed_uses for c in stone.claims.claims
    )
    # Existing authenticated HTTP clients read the same published KB2 source.
    from test_knowledge_kb_http_postgres import _client

    from jewelai_api.knowledge_routes import KnowledgeHttpConfig

    config = KnowledgeHttpConfig(enabled=True, caller_id="semantic_orchestrator")
    with _client(engine, config) as client:
        principal = UUID(client.get("/me").json()["principal_id"])
    config = replace(config, service_principal_ids=(principal,))
    route = "/knowledge/releases/test-release/entities/gem.corundum.sapphire/claims"
    with _client(engine, config) as client:
        response = client.get(route, params={"purpose": "prompt"})
        assert response.status_code == 200, response.json()
        retained = response.json()
        assert retained["claims"] and retained["release_id"] == "test-release"
        assert client.get("/knowledge/releases/unpublished").status_code == 404
    with _client(engine, config) as client:
        assert client.get(route, params={"purpose": "prompt"}).json() == retained

    # Reopen the real persisted source, with no reliance on an active pointer.
    reopened = KnowledgeApi(factory, "semantic_orchestrator")
    assert read_first_turn_knowledge(reopened, "test-release", proposal, **kwargs) == (
        release,
        evidence,
    )
    changed = proposal.model_copy(
        update={
            "changes": tuple(
                c.model_copy(update={"value": "emerald"}) if c.target == "stone.material" else c
                for c in proposal.changes
            )
        }
    )
    _, rejected = read_first_turn_knowledge(api, "test-release", changed, **kwargs)
    stone = next(
        e for c, e in zip(changed.changes, rejected, strict=True) if c.target == "stone.material"
    )
    assert stone.outcome == "source_unresolved" and stone.claims is None
    for unavailable in ("unpublished", "active"):
        with pytest.raises(KnowledgeKbError, match="release_not_found"):
            read_first_turn_knowledge(api, unavailable, proposal, **kwargs)
