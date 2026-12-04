"""Run the existing Domain check on its verified current or historical surface."""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from pr_selection import build_selection, git_changes, validate_selection

KB2_MARKER = "apps/api/src/jewelai_api/kb2_continuation.py"
DOMAIN_CONFIG = "packages/domain/pyproject.toml"
HISTORICAL_TARGETS = ["packages/domain/tests"]


def event_refs(event_name, event):
    if event_name == "pull_request":
        pr = event["pull_request"]
        if pr["base"]["ref"] != "jewelai-v2":
            raise ValueError("domain_target_ref_mismatch")
        base, head = pr["base"]["sha"], pr["head"]["sha"]
    elif event_name == "push":
        if event["ref"] != "refs/heads/jewelai-v2":
            raise ValueError("domain_target_ref_mismatch")
        base, head = event["before"], event["after"]
    else:
        raise ValueError("unsupported_domain_event")
    if any(
        not isinstance(s, str) or not re.fullmatch(r"[0-9a-f]{40}", s) or s == "0" * 40
        for s in (base, head)
    ):
        raise ValueError("domain_source_identity_missing")
    return base, head


def selection(root, event_name, event):
    base, head = event_refs(event_name, event)
    actual = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    if actual != head:
        raise ValueError("domain_checkout_ref_mismatch")
    merge_base, paths = git_changes(root, base, head)  # Missing objects fail before test execution.
    config = json.loads((root / "tools/ci/pr_routes.json").read_text())
    manifest = build_selection(root, paths, config, source_sha=head, merge_base=merge_base)
    validate_selection(manifest, root)
    if manifest["blocked_reasons"]:
        raise ValueError("domain_risk_manifest_blocked")
    if not (root / KB2_MARKER).exists():
        return manifest, HISTORICAL_TARGETS, "historical_complete_domain"
    if (manifest.get("active_surface") or {}).get("status") != "VERIFIED_SOURCE":
        raise ValueError("domain_current_surface_not_verified")
    group = manifest["suites"].get("packages/domain")
    if not group or group["config"] != DOMAIN_CONFIG or not group["targets"]:
        raise ValueError("domain_current_coverage_empty")
    targets = group["targets"]
    if any(
        not target.startswith("packages/domain/tests/") or ".." in Path(target.split("::")[0]).parts
        for target in targets
    ):
        raise ValueError("domain_current_coverage_invalid")
    return manifest, targets, "verified_current_domain"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event-name", required=True)
    parser.add_argument("--event-path", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--select-only", action="store_true")
    args = parser.parse_args()
    root = Path.cwd()
    manifest, targets, mode = selection(
        root, args.event_name, json.loads(args.event_path.read_text())
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(dict(mode=mode, targets=targets, manifest=manifest), indent=2) + "\n"
    )
    print(
        json.dumps(
            dict(
                mode=mode,
                source_sha=manifest["source_sha"],
                merge_base=manifest["merge_base"],
                targets=targets,
            )
        )
    )
    if not args.select_only:
        subprocess.run(
            [sys.executable, "-m", "pytest", "-c", DOMAIN_CONFIG, *targets, "-q"],
            cwd=root,
            check=True,
        )


if __name__ == "__main__":
    main()
