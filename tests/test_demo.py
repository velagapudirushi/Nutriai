import os
import subprocess
import sys
from pathlib import Path


def test_terminal_demo_runs_both_local_catalogs_and_confirms_order():
    result = subprocess.run(
        [sys.executable, "demo.py"],
        cwd=Path(__file__).resolve().parents[1],
        input="1\n230\naccept\ncook\n1\norder\n1\ny\n",
        env={**os.environ, "COLUMNS": "100"},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    labels = [
        "Saved demo profile",
        "Simulated vision response",
        "Daily nutrition",
        "Personalized recipe recommendations",
        "Missing from pantry",
        "Instamart demo · product search via local FastMCP",
        "Prepared Instamart demo cart",
        "Swiggy Food demo · Bengaluru menus",
        "Ranked meals · budget",
        "Simulated checkout · awaiting approval",
        "Simulated order confirmation",
        "CONFIRMED",
    ]
    positions = [result.stdout.index(label) for label in labels]
    assert positions == sorted(positions)
