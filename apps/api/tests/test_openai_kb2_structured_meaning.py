"""Historical wire bytes stay evidence; no executable external text adapter."""

import hashlib
import importlib.util
import subprocess

from conftest import ROOT


def test_retired_wire_source_is_immutable_and_not_importable():
    historical = subprocess.check_output(
        [
            "git",
            "show",
            "6a0c8c60c53ab1d955ef6f70148aff7f6b8128ff:"
            "apps/api/src/jewelai_api/conversation_openai.py",
        ],
        cwd=ROOT,
    )
    assert (
        hashlib.sha256(historical).hexdigest()
        == "0b7cf5185ea51923a8534cb0ef72f2565da17f0caae8f310700b4e13dc85782d"
    )
    assert importlib.util.find_spec("jewelai_api.conversation_openai") is None
