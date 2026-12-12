import subprocess
from unittest.mock import patch

import pytest

from .test_ui_foundation_performance import _run_final_profile


@pytest.mark.parametrize(
    ("stderr", "expected"),
    [
        (None, "No progress received during startup."),
        ("Qt noise\r\nFR24 41.0s window_open pairs 20/22\r\n", "FR24 41.0s window_open pairs 20/22"),
        (
            b"FR24 50.1s hot_switch 20/20 p95=286.3ms\nQt noise\xff\nFR24 290.2s lifecycle_warmup 350/500\n",
            "FR24 50.1s hot_switch 20/20 p95=286.3ms\nFR24 290.2s lifecycle_warmup 350/500",
        ),
    ],
)
def test_profile_timeout_reports_progress_without_dumping_the_script(stderr: str | bytes | None, expected: str) -> None:
    timeout = subprocess.TimeoutExpired(["python", "-c", "large script"], 300, stderr=stderr)
    with patch("subprocess.run", side_effect=timeout), pytest.raises(pytest.fail.Exception) as failure:
        _run_final_profile({})

    assert str(failure.value) == f"Foundation profile timed out after 300s\n{expected}"
    assert not failure.value.pytrace
