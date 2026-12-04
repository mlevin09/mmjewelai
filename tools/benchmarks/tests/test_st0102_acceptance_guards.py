"""Local guard checks only; no API, token, provider or deployment attestation."""

import argparse
import copy
import hashlib
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

spec = importlib.util.spec_from_file_location(
    "acceptance_harness", Path(__file__).resolve().parents[1] / "st0102_acceptance.py"
)
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)


@pytest.mark.parametrize("changed", ["revision", "design", "saved_details"])
def test_pre_send_guard_compares_with_original_state(changed):
    before = {
        "revision": {"revision_id": "before", "design": {"closure": None}},
        "saved_details": [],
    }
    after = copy.deepcopy(before)
    if changed == "revision":
        after["revision"]["revision_id"] = "after"
    elif changed == "design":
        after["revision"]["design"]["closure"] = "premature"
    else:
        after["saved_details"] = [{"target": "closure", "value": "premature"}]
    # The previous guard compared two after-images and would accept this equality.
    response = reload = {"revision_id": after["revision"]["revision_id"]}
    assert reload["revision_id"] == response["revision_id"]
    with pytest.raises(harness.Failed, match="write_before_send"):
        harness.verify_before_selection(before, after, after["revision"], reload)


def test_pre_send_guard_allows_question_and_frame_changes_without_state_write():
    before = {"revision": {"revision_id": "same", "design": {}}, "saved_details": []}
    after = dict(copy.deepcopy(before), question={"id": "new"}, current_frame={"round": "new"})
    harness.verify_before_selection(before, after, before["revision"], {"revision_id": "same"})


def test_target_pin_binds_external_receipt_hash_without_attesting_its_content(tmp_path):
    receipt = tmp_path / "external-receipt.txt"
    receipt.write_bytes(b"synthetic external evidence for a unit check, not a real attestation")
    args = SimpleNamespace(
        expected_sha="a" * 40, deployment_receipt=receipt, api_origin=harness.ORIGIN
    )
    report = {}
    harness.record_target(args, report)
    assert report["expected_tested_sha"] == "a" * 40
    assert report["external_deployment_receipt"] == {
        "sha256": hashlib.sha256(receipt.read_bytes()).hexdigest(),
        "verification": "external_verification_required_not_attested_by_harness",
    }
    args.expected_sha = "0" * 40
    with pytest.raises(harness.Failed, match="expected_tested_sha_required"):
        harness.record_target(args, {})


def test_endpoint_allowlist_has_no_hostname_or_redirect_escape():
    assert harness.allowed_origin(harness.ORIGIN) == harness.ORIGIN
    assert harness.allowed_origin("http://127.0.0.1:8000") == "http://127.0.0.1:8000"
    for value in (
        "http://localhost:8000",
        "https://example.com",
        "http://127.0.0.2:8000",
        "http://127.0.0.1:8000/path",
        "http://127.0.0.1:8000?target=x",
        "http://127.0.0.1:8000#fragment",
        "http://user@127.0.0.1:8000",
        "http://127.0.0.1:8000@evil.example",
        "http://127.0.0.1:0",
        "https://api.preprod.jewellai.online.evil.example",
    ):
        with pytest.raises(argparse.ArgumentTypeError):
            harness.allowed_origin(value)
