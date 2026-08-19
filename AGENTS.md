# Repository instructions

## Project purpose

Climate Station Explorer is a bilingual local web application for discovering,
downloading, normalizing, and visualizing official NOAA GHCN-Daily and ISD-Lite
weather-station data.

Keep this Git repository focused on reproducible source code, tests,
documentation, and build inputs. Runtime data and generated artifacts may exist
locally, but they must not be committed.

## Canonical repository layout

```text
.
|-- .github/                 GitHub workflows and templates
|-- climate_app/             Application source code
|   `-- static/              Required frontend and vendored assets
|-- docs/                    Public documentation and methodology
|-- packaging/               PyInstaller inputs only
|-- scripts/                 Maintenance and validation scripts
|-- tests/                   Automated tests
|-- .gitignore
|-- AGENTS.md
|-- CHANGELOG.md
|-- LICENSE
|-- pyproject.toml
|-- README.md
|-- THIRD_PARTY_NOTICES.md
`-- start.bat
```

Do not introduce a new top-level source directory without documenting why.
Preserve the current root-level `climate_app/` package; do not move it into a
`src/` layout unless the user explicitly requests a packaging migration.

## Files that must stay out of Git

Never stage or commit:

- `data/`, downloaded NOAA data, SQLite databases, generated CSV files, or ZIP exports;
- `build/`, `dist/`, `release/`, `archives/`, executables, or release archives;
- `packaging/.pyinstaller/`, `packaging/build/`, `packaging/dist/`, or
  `packaging/verification/`;
- `__pycache__/`, `*.pyc`, test caches, virtual environments, editor state, or OS files;
- `.env` files, credentials, API keys, tokens, or private user data.

Windows executables and release ZIP files belong in GitHub Releases, not in the
Git source tree. Do not delete local generated data or release artifacts unless
the user explicitly requests deletion.

## Change and verification rules

- Inspect the relevant implementation and documentation before editing.
- Preserve unrelated user changes and keep each change focused.
- Do not reorganize directories as part of an unrelated task.
- Ask before adding a production dependency and explain why it is needed.
- Preserve third-party notices and record vendored assets in
  `THIRD_PARTY_NOTICES.md`.
- Update public documentation when externally visible behavior changes.
- Preserve raw NOAA data separately from normalized output, do not silently fill
  missing observations, and document transformations.

After source changes, run from the repository root:

```powershell
python scripts/check_repo_structure.py
python -m unittest discover -s tests -v
```

Both checks must pass before describing a source change as complete.

## Git rules

Before a commit, review `git status --short` and the staged diff. Confirm that no
generated files, databases, archives, executables, credentials, or downloaded
climate data are staged. Keep commits focused and use descriptive messages.

Do not commit, push, force-push, rewrite history, create a release, or delete a
branch unless the user explicitly requests that Git operation. Do not use
`git add .` before verifying ignore rules and reviewing the resulting file list.
