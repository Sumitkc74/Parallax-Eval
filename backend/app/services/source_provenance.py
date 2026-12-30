"""Source-commit provenance capture (execution vs export).

The commit that *executed* an experiment and the commit that later
*exported* its artifact bundle are different facts and must never be
conflated: a bundle exported weeks later from a newer checkout does
not prove the run executed that code. Execution provenance is
captured when a run starts and persisted on the experiment row (see
``Experiment.execution_source_commit``); export provenance is captured
fresh when a manifest is built (see ``benchmark_artifacts``).

Capture is honest: a full 40-hex commit from a deploy environment
variable or from ``git rev-parse HEAD`` in a checkout, else ``None``
with a "not recorded" reason. It is never inferred from dates,
pinned-link commits, or artifact timestamps. The working-tree dirty
flag is only asserted when it was actually observed via git; for an
environment-supplied commit it is ``None`` (unknown), not ``False``.
"""
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

# Deploy/CI environment variables that carry the exact deployed
# commit, in precedence order. PARALLAX_SOURCE_COMMIT is the explicit
# operator override; the rest are platform-provided.
_COMMIT_ENV_VARS = (
    "PARALLAX_SOURCE_COMMIT",
    "RENDER_GIT_COMMIT",
    "VERCEL_GIT_COMMIT_SHA",
    "GIT_COMMIT",
    "SOURCE_VERSION",
)

_SHA_RE = re.compile(r"[0-9a-f]{40}")

# Config key holding one entry per execution segment (a run resumed
# under a different commit gets a second entry; see experiment_runner).
EXECUTION_SEGMENTS_CONFIG_KEY = "execution_source_commits"


def is_valid_commit(value: Any) -> bool:
    return isinstance(value, str) and _SHA_RE.fullmatch(value) is not None


def _git(args: List[str]) -> Optional[str]:
    """Run git anchored at this file's checkout, or None on failure.

    Anchoring matters: the process cwd may be unrelated to the code
    being executed, and a stray checkout there must not be reported
    as this service's commit. In a container image without a .git
    directory this simply fails and capture falls back to honest
    null.
    """
    here = Path(__file__).resolve()
    # backend/app/services/<this file> -> repository root candidate.
    candidates = [here.parents[3], here.parents[2], here.parent]
    for cwd in candidates:
        try:
            out = subprocess.run(
                ["git", *args], cwd=str(cwd), capture_output=True,
                text=True, timeout=5)
        except Exception:
            return None
        if out.returncode == 0:
            return out.stdout.strip()
    return None


def capture_source_commit() -> Dict[str, Any]:
    """Capture the current source commit, honestly.

    Returns ``{"commit", "source", "working_tree_dirty",
    "captured_at"}``. ``commit`` is a full 40-hex SHA or ``None``;
    ``working_tree_dirty`` is True/False only when observed via git,
    else ``None`` (unknown — never a fabricated clean tree).
    """
    captured_at = datetime.now(timezone.utc).isoformat()
    for var in _COMMIT_ENV_VARS:
        value = (os.environ.get(var) or "").strip().lower()
        if is_valid_commit(value):
            return {
                "commit": value,
                "source": f"environment:{var}",
                # A deploy env commit says nothing about any local
                # working tree; unknown, not clean.
                "working_tree_dirty": None,
                "captured_at": captured_at,
            }
    sha = _git(["rev-parse", "HEAD"])
    if sha is not None and is_valid_commit(sha.strip().lower()):
        status = _git(["status", "--porcelain"])
        return {
            "commit": sha.strip().lower(),
            "source": "git rev-parse HEAD",
            "working_tree_dirty": (
                bool(status.strip()) if status is not None else None),
            "captured_at": captured_at,
        }
    return {
        "commit": None,
        "source": ("not recorded: no commit environment variable "
                   "and no git checkout"),
        "working_tree_dirty": None,
        "captured_at": captured_at,
    }


def execution_segment(capture: Dict[str, Any], attempt: Optional[int] = None) -> Dict[str, Any]:
    """One execution-segment record for the experiment config."""
    segment = {
        "commit": capture.get("commit"),
        "source": capture.get("source"),
        "working_tree_dirty": capture.get("working_tree_dirty"),
        "captured_at": capture.get("captured_at"),
    }
    if attempt is not None:
        segment["attempt"] = attempt
    return segment


def append_execution_segment(config: Optional[Dict[str, Any]],
                             capture: Dict[str, Any],
                             attempt: Optional[int] = None) -> Dict[str, Any]:
    """Return config with this capture appended as a segment.

    A resume under the same commit (and same dirty state) as the
    last recorded segment adds nothing; a resume under a different
    commit is disclosed as an additional segment rather than
    overwriting the original execution provenance.
    """
    config = dict(config or {})
    segments = config.get(EXECUTION_SEGMENTS_CONFIG_KEY)
    segments = list(segments) if isinstance(segments, list) else []
    segment = execution_segment(capture, attempt=attempt)
    if segments:
        last = segments[-1] if isinstance(segments[-1], dict) else {}
        if (last.get("commit") == segment["commit"]
                and last.get("working_tree_dirty")
                == segment["working_tree_dirty"]):
            config[EXECUTION_SEGMENTS_CONFIG_KEY] = segments
            return config
    segments.append(segment)
    config[EXECUTION_SEGMENTS_CONFIG_KEY] = segments
    return config


def recorded_execution_provenance(experiment: Any) -> Dict[str, Any]:
    """Execution provenance as persisted at run start (never fresh).

    Reads the experiment row's execution_* columns plus the segment
    list in its config. Legacy/imported rows that never recorded a
    commit report ``commit: None`` with a not-recorded source — the
    export-time commit is never substituted here.
    """
    commit = getattr(experiment, "execution_source_commit", None)
    source = getattr(experiment, "execution_source_commit_source", None)
    dirty = getattr(experiment, "execution_working_tree_dirty", None)
    captured_at = getattr(
        experiment, "execution_source_commit_captured_at", None)
    if isinstance(captured_at, datetime):
        captured_at = captured_at.isoformat()
    config = getattr(experiment, "config", None) or {}
    raw_segments = config.get(EXECUTION_SEGMENTS_CONFIG_KEY)
    segments: List[Dict[str, Any]] = []
    if isinstance(raw_segments, list):
        for entry in raw_segments:
            if not isinstance(entry, dict):
                continue
            seg_commit = entry.get("commit")
            segments.append({
                "commit": seg_commit if is_valid_commit(seg_commit) else None,
                "source": entry.get("source"),
                "working_tree_dirty": entry.get("working_tree_dirty"),
                "captured_at": entry.get("captured_at"),
                **({"attempt": entry["attempt"]}
                   if entry.get("attempt") is not None else {}),
            })
    if not is_valid_commit(commit):
        # Fall back only to a segment recorded at execution time,
        # never to a fresh capture.
        if segments and segments[0]["commit"] is not None:
            first = segments[0]
            commit = first["commit"]
            source = source or first.get("source")
            dirty = first.get("working_tree_dirty") if dirty is None else dirty
            captured_at = captured_at or first.get("captured_at")
        else:
            commit = None
            source = source or (
                "not recorded: execution source commit was not "
                "captured when this experiment started")
            dirty = None if dirty is None else dirty
    return {
        "commit": commit,
        "source": source,
        "working_tree_dirty": dirty,
        "captured_at": captured_at,
        "segments": segments,
    }
