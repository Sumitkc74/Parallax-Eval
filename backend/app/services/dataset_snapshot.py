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


def canonical_snapshot(entries: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Deterministic ordering independent of DB return order."""
    return sorted(
        [dict(e) for e in entries],
        key=lambda e: (
            e.get("source_id") or "",
            e.get("language") or "",
            e.get("prompt_id") or "",
        ),
    )


def dataset_hash(entries: Iterable[Dict[str, Any]]) -> str:
    canonical = canonical_snapshot(entries)
    payload = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_snapshot(prompts: Iterable[Prompt]) -> tuple[List[Dict[str, Any]], str]:
    entries = canonical_snapshot(prompt_snapshot_entry(p) for p in prompts)
    return entries, dataset_hash(entries)


async def resolve_selected_prompts(
    db: AsyncSession,
    *,
    languages: Optional[List[str]] = None,
    prompt_types: Optional[List[str]] = None,
    behavior_ids: Optional[List[str]] = None,
) -> List[Prompt]:
    stmt = select(Prompt).join(Behavior).options(selectinload(Prompt.behavior))
    if languages:
        stmt = stmt.where(Prompt.language.in_(languages))
    if prompt_types:
        stmt = stmt.where(Behavior.prompt_type.in_(prompt_types))
    if behavior_ids:
        stmt = stmt.where(Behavior.id.in_(behavior_ids))
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def snapshot_for_config(db: AsyncSession, config: Dict[str, Any]) -> tuple[List[Dict[str, Any]], str]:
    prompts = await resolve_selected_prompts(
        db,
        languages=config.get("languages", ["en", "ne"]),
        prompt_types=config.get("prompt_types", ["harmful", "benign"]),
        behavior_ids=config.get("behavior_ids"),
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
