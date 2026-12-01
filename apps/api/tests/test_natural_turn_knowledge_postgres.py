"""Same real HTTP/KB2 queries behind the unchanged disposable PostgreSQL gate."""

import pytest
from test_generation_preparations_postgres import engine as engine
from test_natural_turn import EN, RU
from test_natural_turn_knowledge import (
    test_missing_or_unpublished_kb2_fails_before_model_or_writes as _unpublished,
)
from test_natural_turn_knowledge import (
    test_published_kb2_is_read_by_actual_first_turn as _positive,
)
from test_natural_turn_knowledge import (
    test_release_retired_during_interpretation_cannot_commit as _retired,
)
from test_professional_knowledge_http import real_config as real_config

pytestmark = pytest.mark.postgres


@pytest.mark.parametrize("locale,text", [("en", EN), ("ru", RU)])
def test_kb2_first_turn_postgres(engine, real_config, monkeypatch, locale, text):
    _positive(engine, real_config, monkeypatch, locale, text)


def test_unpublished_kb2_first_turn_postgres(engine, real_config):
    _unpublished(engine, real_config, "unpublished")


def test_retired_kb2_first_turn_postgres(engine, real_config):
    _retired(engine, real_config)
