"""Historical Knowledge1/OpenAI cases are retired, never relabelled KB2 acceptance.

The original input remains the real-Qwen/Parser/KB2/DB/Studio acceptance boundary.
This current CI check asserts source fidelity only, with no model answers.
"""

import hashlib
import json
import re

from conftest import ROOT


def test_original_professional_source_stays_exact_for_real_e2e():
    source = (ROOT / "apps/web/e2e/us01-browser.cjs").read_text()
    match = re.search(r'const PROFESSIONAL_REQUEST\s*=\s*("(?:[^"\\]|\\.)*");', source)
    assert match
    original = json.loads(match.group(1))
    assert hashlib.sha256(original.encode()).hexdigest() == (
        "3aa9f91a9e1cf886dd429780445068232a67cb1c5e1961e25e30e816a251d771"
    )
