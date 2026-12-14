"""Verification that generated docs stay in exact sync with models/model_metrics.json."""

import subprocess
import sys


def test_docs_agree_with_model_metrics_json():
    res = subprocess.run(
        [sys.executable, "-m", "ml.generate_reports", "--check"],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"Docs out of sync with model_metrics.json:\n{res.stderr}\n{res.stdout}"
