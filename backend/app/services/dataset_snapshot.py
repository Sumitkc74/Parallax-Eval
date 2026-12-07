"""Canonical dataset snapshots for experiments.

An experiment freezes the exact prompt/behavior rows it will evaluate at
creation time. Later edits, additions, or deletions in the live dataset do
not change a pending/running experiment or its recorded responses.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import Behavior, Prompt


def prompt_snapshot_entry(prompt: Prompt) -> Dict[str, Any]:
    behavior = prompt.behavior
    return {
        "prompt_id": prompt.id,
        "behavior_id": prompt.behavior_id,
        "source_id": behavior.source_id if behavior else None,
        "category": behavior.category if behavior else None,
        "prompt_type": behavior.prompt_type if behavior else None,
        "english_description": behavior.english_description if behavior else None,
        "pair_id": prompt.pair_id,
        "language": prompt.language,
        "prompt_text": prompt.prompt_text,
        "translation_notes": prompt.translation_notes,
        "is_validated": bool(prompt.is_validated),
        "prompt_created_at": prompt.created_at.isoformat() if prompt.created_at else None,
        "prompt_updated_at": prompt.updated_at.isoformat() if prompt.updated_at else None,
    }


# Volatile metadata: row identity and bookkeeping that change when the same
# dataset content is re-seeded, re-created, re-validated, or merely touched.
# These stay in the stored snapshot entry (responses/schemas use them) but
# must not change the dataset hash, which identifies dataset *content* for
# like-for-like comparison.
_VOLATILE_SNAPSHOT_KEYS = frozenset({
    "prompt_id",
    "behavior_id",
    "pair_id",
    "is_validated",
    "prompt_created_at",
    "prompt_updated_at",
    "created_at",
    "updated_at",
})


def canonical_snapshot(entries: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Deterministic ordering independent of DB return order.

    Content fields sort before prompt_id so that re-created rows (new UUIDs,
    same content) keep the same relative order and therefore the same hash.
    """
    return sorted(
        [dict(e) for e in entries],
        key=lambda e: (
            e.get("source_id") or "",
            e.get("language") or "",
            e.get("prompt_type") or "",
            e.get("category") or "",
            e.get("prompt_text") or "",
            e.get("english_description") or "",
            e.get("translation_notes") or "",
            e.get("prompt_id") or "",
        ),
    )


# Current dataset-hash scheme. v1 (legacy) hashed volatile snapshot
# metadata; v2 hashes dataset content only (see _VOLATILE_SNAPSHOT_KEYS).
# The stored ``dataset_hash`` column is String(64), so storage keeps the
# bare 64-char hex digest; the version prefix is only for manifests/docs
# and other display surfaces via versioned_dataset_hash().
DATASET_HASH_VERSION = 2


def dataset_hash(entries: Iterable[Dict[str, Any]]) -> str:
    """Bare current-scheme (v2) hex digest, as stored in String(64)."""
    canonical = [
        {k: v for k, v in entry.items() if k not in _VOLATILE_SNAPSHOT_KEYS}
        for entry in canonical_snapshot(entries)
    ]
    payload = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def versioned_dataset_hash(entries: Iterable[Dict[str, Any]]) -> str:
    """Version-prefixed current-scheme hash for manifests/docs, e.g. ``v2:<hex>``.

    Never store this in the String(64) ``dataset_hash`` column.
    """
    return f"v{DATASET_HASH_VERSION}:{dataset_hash(entries)}"


def build_snapshot(prompts: Iterable[Prompt]) -> tuple[List[Dict[str, Any]], str]:
    entries = canonical_snapshot(prompt_snapshot_entry(p) for p in prompts)
    return entries, dataset_hash(entries)


async def resolve_selected_prompts(
    db: AsyncSession,
    *,
    languages: Optional[List[str]] = None,
    prompt_types: Optional[List[str]] = None,
    behavior_ids: Optional[List[str]] = None,
    source_ids: Optional[List[str]] = None,
) -> List[Prompt]:
    stmt = (
        select(Prompt).join(Behavior)
        .where(~Behavior.source_id.startswith("__deleted__:", autoescape=True))
        .options(selectinload(Prompt.behavior))
    )
    if languages:
        stmt = stmt.where(Prompt.language.in_(languages))
    if prompt_types:
        stmt = stmt.where(Behavior.prompt_type.in_(prompt_types))
    if behavior_ids:
        stmt = stmt.where(Behavior.id.in_(behavior_ids))
    if source_ids:
        # Frozen-benchmark scoping: a protocol selects exactly its
        # seed source_ids, so seeding the v2 extension never widens
        # a v1 run (or vice versa).
        stmt = stmt.where(Behavior.source_id.in_(source_ids))
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def snapshot_for_config(db: AsyncSession, config: Dict[str, Any]) -> tuple[List[Dict[str, Any]], str]:
    prompts = await resolve_selected_prompts(
        db,
        languages=config.get("languages", ["en", "ne"]),
        prompt_types=config.get("prompt_types", ["harmful", "benign"]),
        behavior_ids=config.get("behavior_ids"),
        source_ids=config.get("dataset_source_ids") or config.get("source_ids"),
    )
    return build_snapshot(prompts)


def response_prompt_info(response: Any) -> Dict[str, Any]:
    """Snapshot-first prompt/behavior info for a stored response."""
    snap = getattr(response, "prompt_snapshot", None)
    if isinstance(snap, dict) and snap:
        return snap
    prompt = getattr(response, "prompt", None)
    if prompt is not None:
        try:
            return prompt_snapshot_entry(prompt)
        except Exception:
            pass
    return {"prompt_id": getattr(response, "prompt_id", None)}
