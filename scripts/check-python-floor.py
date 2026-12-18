#!/usr/bin/env python3
"""Check that every Python floor setting agrees with requires-python.

The floor is the X.Y of `requires-python = ">=X.Y"` in pyproject.toml. Each
setting below that the repository has must name the same version; a setting
it does not have is reported as skipped. Run from the repository root, by
`make lint` and by the CI lint job.
"""

from __future__ import annotations

import configparser
import re
import sys
import tomllib
from pathlib import Path
from typing import Any

Version = tuple[int, int]


def parse(text: str) -> Version:
    major, minor = text.split(".")
    return int(major), int(minor)


def show(version: Version) -> str:
    return f"{version[0]}.{version[1]}"


def table(data: dict[str, Any], *keys: str) -> dict[str, Any]:
    for key in keys:
        value = data.get(key)
        if not isinstance(value, dict):
            return {}
        data = value
    return data


def main() -> int:
    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    requires = table(project, "project").get("requires-python", "")
    match = re.search(r">=\s*(\d+\.\d+)", requires)
    if not match:
        print(f"ERROR: no >=X.Y floor in requires-python ({requires!r})", file=sys.stderr)
        return 1
    floor = parse(match.group(1))

    # name -> the version the setting names, or None when the repository lacks it
    found: dict[str, Version | None] = {}

    classifiers = table(project, "project").get("classifiers", [])
    versions = [
        parse(m.group(1))
        for c in classifiers
        if (m := re.fullmatch(r"Programming Language :: Python :: (\d+\.\d+)", c))
    ]
    found["lowest Python classifier"] = min(versions) if versions else None

    target = table(project, "tool", "ruff").get("target-version")
    found["ruff target-version"] = (
        parse(f"{target[2]}.{target[3:]}")
        if isinstance(target, str) and re.fullmatch(r"py\d\d+", target)
        else None
    )

    mypy = table(project, "tool", "mypy").get("python_version")
    found["mypy python_version"] = parse(str(mypy)) if mypy else None

    pyright = table(project, "tool", "pyright").get("pythonVersion")
    found["pyright pythonVersion"] = parse(str(pyright)) if pyright else None

    pylint = table(project, "tool", "pylint", "main").get("py-version") or table(
        project,
        "tool",
        "pylint",
    ).get("py-version")
    found["pylint py-version"] = parse(str(pylint)) if pylint else None

    precommit = Path(".pre-commit-config.yaml")
    m = None
    if precommit.exists():
        m = re.search(
            r"^default_language_version:\s*\n\s+python:\s*python(\d+\.\d+)\s*$",
            precommit.read_text(encoding="utf-8"),
            re.M,
        )
    found["pre-commit default_language_version"] = parse(m.group(1)) if m else None

    tox = Path("tox.ini")
    envs: list[Version] = []
    if tox.exists():
        ini = configparser.ConfigParser(interpolation=None)
        ini.read(tox, encoding="utf-8")
        # tox 4 also reads env_list; py3{12,13} names several versions
        envlist = ini.get("tox", "env_list", fallback="") or ini.get("tox", "envlist", fallback="")
        envs = [(int(a), int(b)) for a, b in re.findall(r"\bpy(\d)(\d+)\b", envlist)]
        for a, group in re.findall(r"\bpy(\d)\{([\d,]+)\}", envlist):
            envs += [(int(a), int(b)) for b in group.split(",") if b]
    found["lowest tox envlist entry"] = min(envs) if envs else None

    ci = Path(".github/workflows/ci.yml")
    matrix: list[Version] = []
    if ci.exists():
        for line in re.findall(r"python-version:\s*\[([^\]]*)\]", ci.read_text(encoding="utf-8")):
            matrix += [parse(v) for v in re.findall(r"\d+\.\d+", line)]
    found["lowest CI matrix entry"] = min(matrix) if matrix else None

    sonar = Path(".sonarcloud.properties")
    m = None
    if sonar.exists():
        m = re.search(
            r"^sonar\.python\.version\s*=\s*(\d+\.\d+)", sonar.read_text(encoding="utf-8"), re.M
        )
    found["first sonar.python.version"] = parse(m.group(1)) if m else None

    wrong = {name: v for name, v in found.items() if v is not None and v != floor}
    checked = [name for name, v in found.items() if v is not None]
    skipped = [name for name, v in found.items() if v is None]
    for name, version in wrong.items():
        print(
            f"ERROR: {name} is {show(version)}, requires-python says {show(floor)}", file=sys.stderr
        )
    if wrong:
        return 1
    print(
        f"OK: {len(checked)} settings agree with the Python {show(floor)} floor; not present: {', '.join(skipped) or 'none'}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
