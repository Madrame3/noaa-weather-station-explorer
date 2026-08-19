"""Validate that the repository contains source inputs, not generated output."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path, PurePosixPath


ROOT = Path(__file__).resolve().parents[1]

REQUIRED_PATHS = (
    ".github/workflows/tests.yml",
    "climate_app",
    "docs",
    "packaging/climate_station_explorer.spec",
    "packaging/climate_station_explorer_launcher.py",
    "scripts/check_repo_structure.py",
    "tests",
    ".gitignore",
    "AGENTS.md",
    "CHANGELOG.md",
    "LICENSE",
    "pyproject.toml",
    "README.md",
    "THIRD_PARTY_NOTICES.md",
    "start.bat",
)

REQUIRED_IGNORE_RULES = (
    "__pycache__/",
    "data/",
    "build/",
    "dist/",
    "release/",
    "archives/",
    "packaging/.pyinstaller/",
    "packaging/build/",
    "packaging/dist/",
    "packaging/verification/",
    ".env",
)

FORBIDDEN_TRACKED_PREFIXES = (
    "data/",
    "build/",
    "dist/",
    "release/",
    "archives/",
    "packaging/.pyinstaller/",
    "packaging/build/",
    "packaging/dist/",
    "packaging/verification/",
)

FORBIDDEN_TRACKED_PARTS = {"__pycache__", ".pytest_cache", ".venv", "venv"}
FORBIDDEN_TRACKED_SUFFIXES = {
    ".db",
    ".exe",
    ".pyc",
    ".pyo",
    ".sqlite",
    ".sqlite3",
}
MAX_TRACKED_FILE_BYTES = 25 * 1024 * 1024


def git_tracked_files() -> list[str] | None:
    result = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z"],
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    return [
        item.decode("utf-8", errors="surrogateescape")
        for item in result.stdout.split(b"\0")
        if item
    ]


def main() -> int:
    errors: list[str] = []

    for relative in REQUIRED_PATHS:
        if not (ROOT / relative).exists():
            errors.append(f"Missing required path: {relative}")

    ignore_text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    ignore_rules = {
        line.strip()
        for line in ignore_text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    for rule in REQUIRED_IGNORE_RULES:
        if rule not in ignore_rules:
            errors.append(f"Missing required .gitignore rule: {rule}")

    tracked = git_tracked_files()
    if tracked is None:
        print("Git repository not initialized; tracked-file checks skipped.")
    else:
        for relative in tracked:
            normalized = relative.replace("\\", "/")
            path = PurePosixPath(normalized)
            if any(normalized.startswith(prefix) for prefix in FORBIDDEN_TRACKED_PREFIXES):
                errors.append(f"Generated path is tracked: {normalized}")
            if FORBIDDEN_TRACKED_PARTS.intersection(path.parts):
                errors.append(f"Cache or environment path is tracked: {normalized}")
            if path.suffix.lower() in FORBIDDEN_TRACKED_SUFFIXES:
                errors.append(f"Generated binary or database is tracked: {normalized}")

            local_path = ROOT / Path(*path.parts)
            if local_path.is_file() and local_path.stat().st_size > MAX_TRACKED_FILE_BYTES:
                errors.append(f"Tracked file exceeds 25 MiB: {normalized}")

    if errors:
        print("Repository structure validation failed:")
        for error in sorted(set(errors)):
            print(f"  - {error}")
        return 1

    print("Repository structure validation passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
