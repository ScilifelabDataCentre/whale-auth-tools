#!/usr/bin/env python3
"""Show, check and set the release versions of whale-auth-tools.

Three numbers must stay in sync for a release:

* ``pyproject.toml`` ``[project] version``: the application (and image) version.
* ``charts/whale-auth-tools/Chart.yaml`` ``appVersion``: the image tag the chart
  pulls by default. Must equal the application version.
* ``charts/whale-auth-tools/Chart.yaml`` ``version``: the chart's own version.
  Must change whenever anything in the chart changes, including appVersion.

Release tags: ``v<app version>`` publishes the image, ``helm-v<chart version>``
publishes the chart.

Usage (from anywhere inside the repository):
    versions.py show
    versions.py check            # exit 1 on mismatch or already-released versions
    versions.py check --chart-only   # chart release that reuses a released image
    versions.py set --app 0.3.0 [--chart 0.0.4]
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys
import tomllib

SEMVER = re.compile(r"^\d+\.\d+\.\d+$")


def repo_root() -> Path:
    out = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True
    )
    return Path(out.stdout.strip())


ROOT = repo_root()
PYPROJECT = ROOT / "pyproject.toml"
CHART = ROOT / "charts/whale-auth-tools/Chart.yaml"


def read_versions() -> dict[str, str]:
    package = tomllib.loads(PYPROJECT.read_text())["project"]["version"]
    chart_text = CHART.read_text()

    def field(name: str) -> str:
        match = re.search(rf'^{name}:\s*"?([^"\s]+)"?\s*$', chart_text, re.MULTILINE)
        if not match:
            sys.exit(f"error: {name} not found in {CHART.relative_to(ROOT)}")
        return match.group(1)

    return {"package": package, "appVersion": field("appVersion"), "chart": field("version")}


def released_tags() -> set[str]:
    out = subprocess.run(["git", "tag", "-l"], capture_output=True, text=True, check=True, cwd=ROOT)
    return set(out.stdout.split())


def bump_patch(version: str) -> str:
    major, minor, patch = version.split(".")
    return f"{major}.{minor}.{int(patch) + 1}"


def replace_once(path: Path, pattern: str, replacement: str) -> None:
    text = path.read_text()
    new_text, count = re.subn(pattern, replacement, text, count=1, flags=re.MULTILINE)
    if count != 1:
        sys.exit(f"error: could not update {path.relative_to(ROOT)} ({pattern!r})")
    path.write_text(new_text)


def show(versions: dict[str, str]) -> None:
    print(f"pyproject.toml version   {versions['package']}   -> image tag v{versions['package']}")
    print(f"Chart.yaml appVersion    {versions['appVersion']}")
    print(f"Chart.yaml version       {versions['chart']}   -> chart tag helm-v{versions['chart']}")


def problems(versions: dict[str, str], tags: set[str], chart_only: bool = False) -> list[str]:
    found = []
    for name, value in versions.items():
        if not SEMVER.match(value):
            found.append(f"{name} {value!r} is not MAJOR.MINOR.PATCH")
    if versions["package"] != versions["appVersion"]:
        found.append(
            f"pyproject version {versions['package']} != Chart.yaml appVersion {versions['appVersion']}"
        )
    app_tagged = f"v{versions['package']}" in tags
    if chart_only and not app_tagged:
        found.append(f"--chart-only, but image v{versions['package']} has not been released")
    if app_tagged and not chart_only:
        found.append(f"v{versions['package']} is already tagged: bump the app version")
    if f"helm-v{versions['chart']}" in tags:
        found.append(f"helm-v{versions['chart']} is already tagged: bump the chart version")
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("show")
    check_parser = sub.add_parser("check")
    check_parser.add_argument(
        "--chart-only",
        action="store_true",
        help="the app version is already released; only the chart will be published",
    )
    set_parser = sub.add_parser("set")
    set_parser.add_argument("--app", help="new application version (pyproject + appVersion)")
    set_parser.add_argument(
        "--chart", help="new chart version (default: patch bump when anything changes)"
    )
    args = parser.parse_args()

    versions = read_versions()
    tags = released_tags()

    if args.command == "show":
        show(versions)
        return

    if args.command == "check":
        show(versions)
        found = problems(versions, tags, chart_only=args.chart_only)
        for problem in found:
            print(f"problem: {problem}")
        print("versions are consistent and unreleased" if not found else "versions need fixing")
        sys.exit(1 if found else 0)

    # set
    if not args.app and not args.chart:
        parser.error("set needs --app and/or --chart")
    for value in filter(None, (args.app, args.chart)):
        if not SEMVER.match(value):
            parser.error(f"{value!r} is not MAJOR.MINOR.PATCH")

    app = args.app or versions["package"]
    chart = args.chart
    if chart is None:
        # appVersion lives in the chart, so a new app version is a chart change:
        # bump the chart unless its current version has not been released yet.
        released = f"helm-v{versions['chart']}" in tags
        chart = bump_patch(versions["chart"]) if released else versions["chart"]

    replace_once(PYPROJECT, r'^version = "[^"]+"', f'version = "{app}"')
    replace_once(CHART, r"^appVersion:.*$", f'appVersion: "{app}"')
    replace_once(CHART, r"^version:.*$", f"version: {chart}")

    updated = read_versions()
    show(updated)
    found = problems(updated, tags)
    for problem in found:
        print(f"problem: {problem}")
    sys.exit(1 if found else 0)


if __name__ == "__main__":
    main()
