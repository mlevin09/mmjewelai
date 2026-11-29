"""Negative controls for accidental cost/durability regression; no cloud access."""

import contextlib
import io
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
READ_TEXT = Path.read_text


class PreprodCostInvariants(unittest.TestCase):
    def check(self, filename=None, old=None, new=None):
        def read(path, *args, **kwargs):
            value = READ_TEXT(path, *args, **kwargs)
            if path == ROOT / "preprod" / str(filename):
                if old not in value:
                    raise AssertionError("Negative-control fixture no longer matches source")
                value = value.replace(old, new, 1)
            return value

        with patch.object(Path, "read_text", read), contextlib.redirect_stdout(io.StringIO()):
            runpy.run_path(str(ROOT / "check_invariants.py"))

    def test_accepted_configuration(self):
        self.check()

    def test_expensive_or_unsafe_regression_is_rejected(self):
        cases = [
            (
                "variables.tf",
                'default     = "db-custom-1-3840"',
                'default     = "db-custom-2-7680"',
            ),
            ("variables.tf", 'default = "ZONAL"', 'default = "REGIONAL"'),
            ("variables.tf", 'default     = "*/5 * * * *"', 'default     = "* * * * *"'),
            ("variables.tf", 'default     = "2,17,32,47 * * * *"', 'default     = "*/5 * * * *"'),
            ("variables.tf", 'default     = "7,37 * * * *"', 'default     = "*/5 * * * *"'),
            ("database.tf", "deletion_protection = true", "deletion_protection = false"),
            (
                "database.tf",
                "deletion_protection_enabled = true",
                "deletion_protection_enabled = false",
            ),
            (
                "database.tf",
                "point_in_time_recovery_enabled = true",
                "point_in_time_recovery_enabled = false",
            ),
        ]
        for filename, old, new in cases:
            # Terraform fmt aligns assignments, so preserve the actual spacing in each fixture.
            source = READ_TEXT(ROOT / "preprod" / filename)
            if filename == "database.tf":
                import re

                key, value = old.split(" = ")
                old = re.search(rf"{key}\s+=\s+{value}", source)[0]
                new = old.replace("true", "false")
            with (
                self.subTest(filename=filename, old=old),
                self.assertRaisesRegex(SystemExit, "preprod"),
            ):
                self.check(filename, old, new)


if __name__ == "__main__":
    unittest.main()
