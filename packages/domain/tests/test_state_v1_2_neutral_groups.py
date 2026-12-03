"""Approved additive neutral grouping; no inferred center/side/count or history rewrite."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from jewelai_domain.lock_protection import state_fields
from jewelai_domain.models import DesignRevision, MessageSource
from jewelai_domain.models_v1_1 import (
    DesignRevisionV1_2,
    DesignV1_2,
    migrate_design_revision_to_v1_2,
    validate_design_revision,
)
from jewelai_domain.revisions import RevisionConflict, confirm_field, lock_field, revise_design
from jewelai_domain.state_paths import iter_prompt_state_fields


def initial():
    now = datetime.now(UTC)
    source = MessageSource(message_id=str(uuid4()), recorded_at=now)
    return DesignRevision(
        schema_version="1.0.0",
        design_id=uuid4(),
        revision_id=uuid4(),
        revision=1,
        created_at=now,
        event=dict(action="create", source=source, reason="synthetic fixture"),
        design={},
    )


def explicit(value, source):
    return dict(
        availability="value", origin="explicit", value=value, source=source.model_dump(mode="json")
    )


def test_additive_upgrade_and_three_neutral_groups_preserve_history():
    before = initial()
    raw = before.model_dump_json()
    upgraded = migrate_design_revision_to_v1_2(
        before,
        revision_id=uuid4(),
        created_at=before.created_at,
        source=before.event.source,
        reason="approved additive State1.2",
    )
    assert before.model_dump_json() == raw
    assert upgraded.parent_revision_id == before.revision_id
    assert upgraded.design.stone_groups == ()
    data = upgraded.design.model_dump(mode="json")
    data["stone_groups"] = [
        dict(
            group_id=gid,
            stones={key: explicit(value, before.event.source) for key, value in attrs.items()},
        )
        for gid, attrs in (
            ("source_a", dict(material="sapphire", shape="oval")),
            ("source_b", dict(material="diamond", shape="round", cut="brilliant")),
            ("source_c", dict(material="diamond", shape="pear")),
        )
    ]
    after = revise_design(
        upgraded,
        data,
        expected_revision_id=upgraded.revision_id,
        source=before.event.source,
        reason="three source-associated groups",
        created_at=before.created_at,
    )
    assert isinstance(after, DesignRevisionV1_2)
    assert after.design.side_stones == () and after.design.center_stone.material is None
    assert all(group.quantity is None for group in after.design.stone_groups)
    assert validate_design_revision(after.model_dump(mode="json")) == after
    fields = dict(iter_prompt_state_fields(after))
    assert fields["stone_groups.source_b.stones.cut"].value == "brilliant"
    assert fields["stone_groups.source_c.stones.shape"].value == "pear"
    assert before.model_dump_json() == raw


def test_duplicate_neutral_identity_rejected():
    with pytest.raises(ValueError, match="unique"):
        DesignV1_2(
            stone_groups=[dict(group_id="same", stones={}), dict(group_id="same", stones={})]
        )


def test_neutral_group_lock_uses_existing_canonical_guard():
    before = initial()
    upgraded = migrate_design_revision_to_v1_2(
        before,
        revision_id=uuid4(),
        created_at=before.created_at,
        source=before.event.source,
        reason="approved additive State1.2",
    )
    data = upgraded.design.model_dump(mode="json")
    data["stone_groups"] = [
        dict(group_id="source_a", stones=dict(material=explicit("sapphire", before.event.source)))
    ]
    current = revise_design(
        upgraded,
        data,
        expected_revision_id=upgraded.revision_id,
        source=before.event.source,
        reason="source group",
        created_at=before.created_at,
    )
    for transition in (confirm_field, lock_field):
        current = transition(
            current,
            "stone_groups.source_a.stones.material",
            expected_revision_id=current.revision_id,
            source=before.event.source,
            reason="test authority",
            created_at=before.created_at,
        )
    assert state_fields(current.design)[("stone_groups", "source_a", "stones", "material")].locked
    data = current.design.model_dump(mode="json")
    data["stone_groups"] = []
    with pytest.raises(RevisionConflict, match="Locked field"):
        revise_design(
            current,
            data,
            expected_revision_id=current.revision_id,
            source=before.event.source,
            reason="must fail",
            created_at=before.created_at,
        )


def test_v1_1_serialized_definition_and_existing_leaves_are_unchanged():
    import ast
    import json
    import subprocess
    from pathlib import Path

    from jewelai_domain.models_v1_1 import DesignRevisionV1_1

    root = Path(__file__).resolve().parents[3]
    relative = "packages/domain/src/jewelai_domain/models_v1_1.py"
    old = ast.parse(
        subprocess.check_output(
            ["git", "show", "23ebff2ca6bd732cd82d008ca095454d602d713f:" + relative],
            cwd=root,
            text=True,
        )
    )
    new = ast.parse((root / relative).read_text())
    new_classes = {n.name: ast.dump(n) for n in new.body if isinstance(n, ast.ClassDef)}
    assert all(new_classes[n.name] == ast.dump(n) for n in old.body if isinstance(n, ast.ClassDef))
    old_revision = DesignRevisionV1_1.model_validate(
        dict(initial().model_dump(mode="json"), schema_version="1.1.0")
    )
    raw = old_revision.model_dump_json()
    decoded = validate_design_revision(json.loads(raw))
    assert decoded.model_dump_json() == raw
    upgraded = migrate_design_revision_to_v1_2(
        decoded,
        revision_id=uuid4(),
        created_at=decoded.created_at,
        source=decoded.event.source,
        reason="new write only",
    )
    assert {
        k: v for k, v in state_fields(upgraded.design).items() if k in state_fields(decoded.design)
    } == state_fields(decoded.design)
    assert decoded.model_dump_json() == raw


def test_retained_knowledge_record_classes_preserve_exact_historical_shapes():
    import ast
    import subprocess
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    pairs = {
        "knowledge_library": "knowledge_record_contracts",
        "knowledge_library_v1_1": "knowledge_record_contracts_v1_1",
        "knowledge_activation": "knowledge_record_activation",
        "knowledge_activation_v1_1": "knowledge_record_activation_v1_1",
        "knowledge_storage": "knowledge_record_storage",
        "knowledge_storage_v1_1": "knowledge_record_storage_v1_1",
        "knowledge_runtime": "knowledge_record_binding",
        "knowledge_base": "knowledge_record_parametric",
    }
    total = 0
    for old, new in pairs.items():
        path = f"packages/domain/src/jewelai_domain/{old}.py"
        original = subprocess.check_output(
            ["git", "show", f"23ebff2ca6bd732cd82d008ca095454d602d713f:{path}"], cwd=root, text=True
        )
        current = (root / f"packages/domain/src/jewelai_domain/{new}.py").read_text()
        old_classes = {
            node.name: ast.dump(node, include_attributes=False)
            for node in ast.parse(original).body
            if isinstance(node, ast.ClassDef)
        }
        new_classes = {
            node.name: ast.dump(node, include_attributes=False)
            for node in ast.parse(current).body
            if isinstance(node, ast.ClassDef)
        }
        for name, definition in new_classes.items():
            assert definition == old_classes[name], (new, name)
            total += 1
    assert total >= 30
    print("RETAINED_DTO_CLASS_AST_EQUAL", total)
