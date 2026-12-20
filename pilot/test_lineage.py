"""Exercise the actual Actions filter with two synthetic delivery histories."""

import json
import os
import subprocess
import unittest
from pathlib import Path


class Lineage(unittest.TestCase):
    def test_require_latest_producer_on_this_controller(self):
        workflow = Path(__file__).resolve().parents[1] / ".github/workflows/baatra-pilot.yml"
        text = workflow.read_text()
        query = text[text.index("[.[].workflow_runs[]") :].split("'", 1)[0]

        def run(number, op):
            return {
                "actor": {"login": "hamilton-sky"},
                "id": number + 100,
                "run_number": number,
                "display_title": f"Baatra {op} from main",
            }

        pages = [
            {"workflow_runs": [run(4, "resume"), run(3, "preflight")]},
            {"workflow_runs": [run(2, "approve"), run(1, "plan")]},
        ]
        for prior, expected in [(101, 1), (102, 0), (103, 1), (104, 1)]:
            result = subprocess.run(
                ["jq", "-e", query],
                input=json.dumps(pages),
                env=dict(os.environ, GITHUB_RUN_ID="104", PRIOR_RUN=str(prior)),
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(result.returncode, expected, result.stderr)
