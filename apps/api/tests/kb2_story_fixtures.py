"""Test-only published terminology for the approved ST01/ST02 source journeys.

No claims are added or promoted. Curated flags here are synthetic validation
fixtures, never professional catalog approval or a live-release recommendation.
"""

from first_turn_kb_fixtures import PIN, publish_source_fixture
from jewelai_persistence.knowledge_kb import KbAdmin


def publish_story_fixture(engine, *, additional_terms=()):
    factory = publish_source_fixture(engine, publish=False)
    with factory.begin() as db:
        admin = KbAdmin(db, "test-st01-st02-only")
        for identity, category, en, ru in (
            ("test.product.earrings", "product_type", "earrings", "серьги"),
            ("test.product.pendant", "product_type", "pendant", "подвеска"),
            ("test.shape.round", "shape", "round", "круглый"),
            ("test.shape.pear", "shape", "pear", "груша"),
        ):
            admin.ensure_entity(identity, category, parent_id=None, label_en=en, label_ru=ru)
            for lang, text in (("en", en), ("ru", ru)):
                term_id = identity + "." + lang
                admin.draft_artifact(
                    "term",
                    term_id + "@1",
                    "TEST ONLY exact story normalization",
                    term_id=term_id,
                    entity_id=identity,
                    lang=lang,
                    text=text,
                    kind="name",
                    is_preferred=True,
                    review_status="curated",
                    review_note="TEST ONLY",
                )
        for index, (entity, lang, text) in enumerate(
            (
                ("gem.corundum.sapphire", "en", "sapphires"),
                ("gem.corundum.sapphire", "ru", "сапфирами"),
                ("gem.diamond", "en", "diamonds"),
                ("gem.diamond", "ru", "бриллиантами"),
                ("test.shape.pear", "en", "pear-shaped"),
                ("test.shape.round", "ru", "круглыми"),
                ("test.shape.pear", "ru", "грушевидными"),
            )
        ):
            term_id = f"test.story.synonym.{index}"
            admin.draft_artifact(
                "term",
                term_id + "@1",
                "TEST ONLY exact story normalization",
                term_id=term_id,
                entity_id=entity,
                lang=lang,
                text=text,
                kind="synonym",
                is_preferred=False,
                review_status="curated",
                review_note="TEST ONLY",
            )
        # Explicit test variants qualify only source-backed lexical fixture terms.
        for term_id, entity, lang, text in additional_terms:
            admin.draft_artifact(
                "term",
                term_id + "@1",
                "TEST ONLY versioned fixture variant",
                term_id=term_id,
                entity_id=entity,
                lang=lang,
                text=text,
                kind="synonym",
                is_preferred=False,
                review_status="curated",
                review_note="TEST ONLY; lexical source data/dictionary/v1.0.0.json",
            )
        # Negative recognition fixtures: explicitly UNREVIEWED, no write/option authority.
        admin.ensure_entity(
            "test.metal.silver", "metal", parent_id=None, label_en="silver", label_ru="серебро"
        )
        for lang, text in (("en", "silver"), ("ru", "серебро")):
            term_id = "test.unreviewed.silver." + lang
            admin.draft_artifact(
                "term",
                term_id + "@1",
                "TEST ONLY rejection sentinel",
                term_id=term_id,
                entity_id="test.metal.silver",
                lang=lang,
                text=text,
                kind="name",
                is_preferred=True,
                review_status="unreviewed",
                review_note="Not qualified for normalization or writes",
            )
        admin.publish(PIN, "TEST ONLY story lexical fixture; no professional claims added")
    return factory
