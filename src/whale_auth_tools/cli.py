"""Command-line utilities for deployment secret generation and the dashboard."""

import argparse
import json
import os
from pathlib import Path
import sys

from whale_auth_tools.altcha_service import generate_secrets


def main() -> None:
    parser = argparse.ArgumentParser(description="Whale Auth Tools utilities")
    parser.add_argument(
        "command", choices=["generate-altcha-secrets", "dashboard"], help="Utility to run"
    )
    arguments, extra = parser.parse_known_args()
    if arguments.command == "generate-altcha-secrets":
        if extra:
            parser.error(f"unrecognized arguments: {' '.join(extra)}")
        print(json.dumps(generate_secrets(), indent=2))
    elif arguments.command == "dashboard":
        # Requires the "dashboard" extra. Extra arguments are passed to streamlit.
        dashboard = Path(__file__).with_name("dashboard.py")
        os.execv(
            sys.executable,
            [sys.executable, "-m", "streamlit", "run", str(dashboard), *extra],
        )
