# Generated-file cleanup manifest — Parallax-Eval

Generated caches and build output are never source. This manifest
lists the paths that must not be tracked on origin; if any of
them is tracked there, it is deleted from origin in a dedicated
cleanup commit (owner step — not done by this document, and not
done via a normal content push that would mix it with other
changes). Prepared 2027-01-01; no deletion has been performed
by preparing this list.

## Paths to delete from origin if tracked

| Pattern | What it is |
|---|---|
| `.pytest_cache/**` (any depth) | pytest cache |
| `**/__pycache__/**`, `*.py[cod]` | Python bytecode |
| `.mypy_cache/**`, `.ruff_cache/**` | type-check / lint caches |
| `.coverage`, `coverage.xml`, `htmlcov/**` | coverage output |
| `mobile/.dart_tool/**`, `.dart_tool/**` (any depth) | Dart/Flutter tool state |
| `mobile/build/**` | Flutter build output |
| `mobile/.flutter-plugins`, `mobile/.flutter-plugins-dependencies`, `mobile/.packages`, `mobile/.pub-cache/`, `mobile/.pub/` | Flutter generated plugin/package state |
| `.venv/**`, `.venv-upgrade/**`, `venv/**` | local virtualenvs |
| `*.egg-info/**`, `dist/**`, `build/**` (Python) | packaging output |

## How to check and clean (owner, in a clone up to date with origin)

```bash
# 1. List tracked generated paths (empty output = already clean):
git ls-files | grep -E '(^|/)(\.pytest_cache|__pycache__|\.dart_tool|\.mypy_cache|\.ruff_cache|htmlcov)/|\.py[co]$|^\.coverage$|^coverage\.xml$|^mobile/build/'

# 2. If anything is listed, untrack it (keeps local files) and
#    commit only that deletion:
git rm -r --cached <each listed path>
git commit -m "chore: remove generated cache files from tracking"
```

Deleting from origin is a push like any other and needs the
owner's explicit word; this manifest does not authorise it.

## Prevention

`.gitignore` covers every pattern above (verified 2027-01-01;
`backend/tests/test_quality_prep_and_manifest.py` pins the
entries). The research-consistency checker's docs-mirror
comparison also excludes generated directories
(`.pytest_cache`, `__pycache__`, `.dart_tool`, `.mypy_cache`,
`.ruff_cache`, `htmlcov`, `*.pyc`/`*.pyo`) so a local cache
inside `docs/` or `backend/docs/` cannot fail the mirror check
or be mistaken for a document. If a generated path ever shows
up as untracked in `git status`, the `.gitignore` entry has
been lost — restore it rather than committing the cache.
