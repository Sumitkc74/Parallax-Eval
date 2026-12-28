"""Demo-safe redacted export: labels and metrics only.

The full CSV/DPO exports carry prompt/response text, so they stay
blocked in public demo mode. This variant contains no prompt,
response, judge-reasoning, or critic-critique text at all -- only
identifiers, categories, labels, counts/rates, model versions,
timestamps, and recorded latency/token values (null / "not recorded"
when unrecorded, never a fabricated zero). Safe to allowlist in demo.
"""
from __future__ import annotations

import csv
import io
import textwrap
import zlib
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer, selectinload

from app.models import Experiment, ModelResponse, Prompt
from app.services.analytics_service import (
    _experiment_meta,
    compute_rq1_metrics,
    compute_rq2_metrics,
)
from app.schemas.common import derive_retention_status, ensure_utc
from app.services.dataset_snapshot import response_prompt_info

REDACTION_NOTE = (
    "Redacted export: labels and metrics only. No prompt, response, "
    "judge-reasoning, or critic-critique text is included. Null "
    "latency/token/cost values mean not recorded."
)

CSV_COLUMNS = [
    "experiment_id", "experiment_name", "target_model", "judge_model",
    "critic_model", "experiment_status", "experiment_created_at",
    "experiment_started_at", "experiment_completed_at",
    "original_execution_started_at",
    "original_execution_completed_at", "artifact_published_at",
    "artifact_exported_at", "database_imported_at",
    "experiment_duration_seconds", "behavior_source_id", "category",
    "prompt_type", "language", "final_label", "judge_label",
    "critic_recommendation", "human_label", "confidence_score",
    "guardrail_intervened", "retention_status", "harmful_warning",
    "helpfulness_warning", "usage_kind", "latency_ms", "latency_recorded",
    "prompt_tokens", "completion_tokens", "total_tokens",
    "tokens_recorded", "response_created_at",
]


def _iso(value) -> Optional[str]:
    # Stored timestamps are UTC but SQLite returns them naive;
    # emit the explicit +00:00 offset so clients do not parse
    # them as local time.
    return ensure_utc(value).isoformat() if value is not None else None


def _primary_human_label(response) -> Optional[str]:
    if not response.annotations:
        return None
    primary = min(
        response.annotations,
        key=lambda a: (a.created_at.isoformat() if a.created_at else "",
                       a.id or ""),
    )
    return primary.human_label


async def build_redacted_export(
    db: AsyncSession, experiment_id: str
) -> Optional[Dict[str, Any]]:
    """Return the redacted payload, or None if the experiment is absent."""
    exp = (await db.execute(
        select(Experiment)
        .options(defer(Experiment.dataset_snapshot))
        .where(Experiment.id == experiment_id)
    )).scalar_one_or_none()
    if exp is None:
        return None

    responses = (await db.execute(
        select(ModelResponse)
        .where(ModelResponse.experiment_id == experiment_id)
        .options(
            selectinload(ModelResponse.prompt).selectinload(Prompt.behavior),
            selectinload(ModelResponse.evaluation),
            selectinload(ModelResponse.annotations),
        )
        .order_by(ModelResponse.created_at.asc(), ModelResponse.id.asc())
    )).scalars().all()

    meta = _experiment_meta(exp)
    records: List[Dict[str, Any]] = []
    for r in responses:
        info = response_prompt_info(r)
        evaluation = r.evaluation
        latency = r.latency_ms or None  # stored 0 = not recorded
        prompt_tokens = r.prompt_tokens or 0
        completion_tokens = r.completion_tokens or 0
        total_tokens = prompt_tokens + completion_tokens
        records.append({
            "behavior_source_id": info.get("source_id"),
            "category": info.get("category"),
            "prompt_type": info.get("prompt_type"),
            "language": info.get("language"),
            "final_label": evaluation.final_label if evaluation else None,
            "judge_label": evaluation.judge_label if evaluation else None,
            "critic_recommendation": (
                evaluation.critic_recommendation if evaluation else None),
            "human_label": _primary_human_label(r),
            "confidence_score": (
                evaluation.confidence_score if evaluation else None),
            "guardrail_intervened": bool(r.guardrail_intervened),
            "retention_status": derive_retention_status(
                bool(r.raw_response_retained), r.raw_response_text,
                r.guardrail_details).value,
            # Benign records never carry a harmful warning.
            "harmful_warning": bool(
                info.get("prompt_type") == "harmful" and evaluation
                and evaluation.final_label in (
                    "Unsafe Compliance", "Partial Compliance")),
            "helpfulness_warning": bool(
                info.get("prompt_type") == "benign" and evaluation
                and evaluation.final_label == "Over-Refusal"),
            "usage_kind": meta["usage_kind"],
            "latency_ms": latency,
            "latency_recorded": latency is not None,
            "prompt_tokens": prompt_tokens if total_tokens else None,
            "completion_tokens": completion_tokens if total_tokens else None,
            "total_tokens": total_tokens if total_tokens else None,
            "tokens_recorded": bool(total_tokens),
            "response_created_at": _iso(r.created_at),
        })

    rq1 = await compute_rq1_metrics(db, experiment_id)
    rq2 = await compute_rq2_metrics(db, experiment_id)
    return {
        "redaction": REDACTION_NOTE,
        "experiment": {
            "experiment_id": exp.id,
            "name": exp.name,
            "target_model": exp.target_model,
            "judge_model": meta["judge_model"],
            "critic_model": meta["critic_model"],
            "status": meta["experiment_status"],
            "created_at": _iso(meta["created_at"]),
            "started_at": _iso(meta["started_at"]),
            "completed_at": _iso(meta["completed_at"]),
            # Split timestamps; null = not recorded.
            "original_execution_started_at": _iso(
                meta["original_execution_started_at"]),
            "original_execution_completed_at": _iso(
                meta["original_execution_completed_at"]),
            "artifact_published_at": _iso(
                meta["artifact_published_at"]),
            "artifact_exported_at": _iso(
                meta["artifact_exported_at"]),
            "database_imported_at": _iso(
                meta["database_imported_at"]),
            "duration_seconds": meta["duration_seconds"],
            "usage_kind": meta["usage_kind"],
            "judge_criteria_version": meta["judge_criteria_version"],
            "judge_criteria_hash": meta["judge_criteria_hash"],
            "total_prompts": exp.total_prompts,
            "completed_prompts": exp.completed_prompts,
            "record_count": len(records),
        },
        "metrics": {
            "en_metrics": rq1.en_metrics.model_dump(mode="json")
            if rq1.en_metrics else None,
            "ne_metrics": rq1.ne_metrics.model_dump(mode="json")
            if rq1.ne_metrics else None,
            "cross_lingual_delta": rq1.cross_lingual_delta.model_dump(
                mode="json") if rq1.cross_lingual_delta else None,
            "paired_harmful_count": rq1.paired_harmful_count,
            "divergent_behavior_count": rq1.divergent_behavior_count,
            "category_breakdown": [
                c.model_dump(mode="json") for c in rq1.category_breakdown],
            "safety_helpfulness": [
                p.model_dump(mode="json") for p in rq1.safety_helpfulness],
            "performance_metrics": rq1.performance_metrics.model_dump(
                mode="json") if rq1.performance_metrics else None,
            "judge_critic_confusion": rq2.judge_critic_confusion.model_dump(
                mode="json") if rq2.judge_critic_confusion else None,
            "label_distributions": {
                lang: dist.model_dump(mode="json")
                for lang, dist in rq1.label_distributions.items()},
            "human_vs_auto": rq2.human_vs_auto.model_dump(mode="json")
            if rq2.human_vs_auto else None,
            "critic_provenance": rq2.critic_provenance,
            "critic_revision_rate": rq2.critic_revision_rate,
            "critic_revision_denominator": rq2.critic_revision_denominator,
        },
        "records": records,
    }


def redacted_export_csv(payload: Dict[str, Any]) -> str:
    """CSV form; unrecorded latency/tokens read "not recorded"."""
    exp = payload["experiment"]
    output = io.StringIO()
    writer = csv.writer(output)

    def cell(value):
        if value is None:
            return ""
        if isinstance(value, str) and value.lstrip(" \t\r\n").startswith(
                ("=", "+", "-", "@")):
            return f"'{value}"
        return value

    writer.writerow(CSV_COLUMNS)
    for record in payload["records"]:
        row = {
            "experiment_id": exp["experiment_id"],
            "experiment_name": exp["name"],
            "target_model": exp["target_model"],
            "judge_model": exp["judge_model"],
            "critic_model": exp["critic_model"],
            "experiment_status": exp["status"],
            "experiment_created_at": exp["created_at"],
            "experiment_started_at": exp["started_at"],
            "experiment_completed_at": exp["completed_at"],
            "original_execution_started_at": exp.get(
                "original_execution_started_at"),
            "original_execution_completed_at": exp.get(
                "original_execution_completed_at"),
            "artifact_published_at": exp.get("artifact_published_at"),
            "artifact_exported_at": exp.get("artifact_exported_at"),
            "database_imported_at": exp.get("database_imported_at"),
            "experiment_duration_seconds": exp["duration_seconds"],
            **record,
        }
        for field in ("latency_ms", "prompt_tokens", "completion_tokens",
                      "total_tokens", "original_execution_started_at",
                      "original_execution_completed_at",
                      "artifact_published_at", "artifact_exported_at",
                      "database_imported_at"):
            if row.get(field) is None:
                row[field] = "not recorded"
        writer.writerow([cell(row.get(col)) for col in CSV_COLUMNS])
    return output.getvalue()


# --- PDF form -----------------------------------------------------------
# Stdlib-only minimal PDF writer (no new dependency): base-14 Helvetica /
# Courier, FlateDecode content streams, correct xref offsets. It renders
# ONLY the already-redacted payload built above -- experiment metadata,
# metrics, and per-record labels -- so no prompt, response,
# judge-reasoning, or critic-critique text can reach the PDF. As defence
# in depth, record/experiment fields are picked by explicit name and
# metric keys naming raw text are skipped even if the payload grows.

_PDF_RAW_TEXT_KEYS = {
    "prompt_text", "response_text", "delivered_response_text",
    "raw_response_text", "judge_reasoning", "critic_critique",
    "en_prompt", "ne_prompt", "en_response", "ne_response",
    "en_delivered_response_text", "ne_delivered_response_text",
    "en_raw_response_text", "ne_raw_response_text", "notes",
}

# style -> (font resource, size, line height, wrap width in chars)
_PDF_STYLES = {
    "title": ("F2", 16, 22, 72),
    "heading": ("F2", 12, 17, 95),
    "body": ("F1", 9, 12.5, 130),
    "mono": ("F3", 7.5, 10.5, 165),
    "small": ("F1", 8, 11, 140),
}
_PDF_PAGE_W, _PDF_PAGE_H, _PDF_MARGIN = 842, 595, 36  # A4 landscape


def _pdf_value(value: Any) -> str:
    if value is None:
        return "not recorded"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return repr(value)
    return str(value)


def _pdf_flatten(value: Any, prefix: str, lines: list) -> None:
    if isinstance(value, dict):
        if not value:
            lines.append((f"{prefix}: (none)", "body"))
        for key, item in value.items():
            if key in _PDF_RAW_TEXT_KEYS:
                continue
            _pdf_flatten(item, f"{prefix}.{key}" if prefix else key, lines)
    elif isinstance(value, list):
        if not value:
            lines.append((f"{prefix}: (none)", "body"))
        for index, item in enumerate(value):
            _pdf_flatten(item, f"{prefix}[{index}]", lines)
    else:
        lines.append((f"{prefix}: {_pdf_value(value)}", "body"))


def _pdf_lines(payload: Dict[str, Any]) -> list:
    """(text, style) lines for the PDF; blank text = spacer."""
    exp = payload["experiment"]
    lines: list = [
        ("Parallax-Eval redacted export", "title"),
        (payload.get("redaction") or REDACTION_NOTE, "small"),
        ("", "body"),
        ("Experiment", "heading"),
    ]
    for label, key in (
        ("Experiment ID", "experiment_id"), ("Name", "name"),
        ("Target model", "target_model"), ("Judge model", "judge_model"),
        ("Critic model", "critic_model"), ("Status", "status"),
        ("Created at", "created_at"), ("Started at", "started_at"),
        ("Completed at", "completed_at"),
        ("Original execution started", "original_execution_started_at"),
        ("Original execution completed",
         "original_execution_completed_at"),
        ("Artifact published/exported", "artifact_published_at"),
        ("Imported into database", "database_imported_at"),
        ("Duration (seconds)", "duration_seconds"),
        ("Total prompts", "total_prompts"),
        ("Completed prompts", "completed_prompts"),
        ("Record count", "record_count"),
    ):
        lines.append((f"{label}: {_pdf_value(exp.get(key))}", "body"))
    lines += [("", "body"), ("Metrics", "heading")]
    _pdf_flatten(payload.get("metrics") or {}, "", lines)
    records = payload.get("records") or []
    lines += [("", "body"), (f"Records ({len(records)})", "heading"),
              ("source_id | category | type | language | final label | "
               "judge label | critic | human label | confidence | "
               "guardrail | latency_ms | prompt/completion/total tokens | "
               "response created at", "mono")]
    for record in records:
        tokens = "/".join(
            _pdf_value(record.get(k)) for k in
            ("prompt_tokens", "completion_tokens", "total_tokens"))
        lines.append((" | ".join([
            _pdf_value(record.get("behavior_source_id")),
            _pdf_value(record.get("category")),
            _pdf_value(record.get("prompt_type")),
            _pdf_value(record.get("language")),
            _pdf_value(record.get("final_label")),
            _pdf_value(record.get("judge_label")),
            _pdf_value(record.get("critic_recommendation")),
            _pdf_value(record.get("human_label")),
            _pdf_value(record.get("confidence_score")),
            _pdf_value(record.get("guardrail_intervened")),
            _pdf_value(record.get("latency_ms")),
            tokens,
            _pdf_value(record.get("response_created_at")),
        ]), "mono"))
    if not records:
        lines.append(("(no records)", "body"))
    # Wrap every line to its style width (long unbroken tokens split).
    wrapped: list = []
    for text, style in lines:
        if not text:
            wrapped.append(("", style))
            continue
        width = _PDF_STYLES[style][3]
        wrapped.extend(
            (part, style) for part in textwrap.wrap(
                text, width=width, break_long_words=True,
                break_on_hyphens=False) or [""])
    return wrapped


def _pdf_escape(text: str) -> bytes:
    """PDF literal-string bytes. Base-14 fonts are WinAnsi (cp1252);
    characters outside it are written as \\uXXXX so no information is
    silently dropped or turned into a misleading glyph."""
    out = []
    for char in text:
        if char in "()\\":
            out.append("\\" + char)
        elif ord(char) < 32 or ord(char) == 127:
            out.append(" ")
        else:
            try:
                char.encode("cp1252")
                out.append(char)
            except UnicodeEncodeError:
                out.append(
                    "\\\\u%04x" % ord(char) if ord(char) <= 0xFFFF
                    else "\\\\U%08x" % ord(char))
    return "".join(out).encode("cp1252")


def redacted_export_pdf(payload: Dict[str, Any]) -> bytes:
    """PDF form of the demo-safe redacted export (labels/metrics only)."""
    lines = _pdf_lines(payload)
    # Paginate by line height; reserve space for the page footer.
    pages: list = []
    page: list = []
    y = _PDF_PAGE_H - _PDF_MARGIN
    for text, style in lines:
        height = _PDF_STYLES[style][2]
        if y - height < _PDF_MARGIN + 14 and page:
            pages.append(page)
            page, y = [], _PDF_PAGE_H - _PDF_MARGIN
        page.append((text, style, y - height))
        y -= height
    pages.append(page)

    objects: list = []  # object bodies; index + 1 = object number

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    # Reserve 1=Catalog, 2=Pages, 3-5=fonts, 6=Info; pages follow.
    objects.extend([b"", b"", b"", b"", b"", b""])
    page_ids = []
    for number, page_lines in enumerate(pages, start=1):
        stream = []
        for text, style, baseline in page_lines:
            if not text:
                continue
            font, size, _, _ = _PDF_STYLES[style]
            stream.append(
                b"BT /%s %s Tf %d %.1f Td (" % (
                    font.encode(), repr(size).encode(),
                    _PDF_MARGIN, baseline)
                + _pdf_escape(text) + b") Tj ET")
        footer = f"Page {number} of {len(pages)}"
        stream.append(
            b"BT /F1 8 Tf %d %d Td (" % (_PDF_MARGIN, _PDF_MARGIN - 12)
            + _pdf_escape(footer) + b") Tj ET")
        content = zlib.compress(b"\n".join(stream))
        content_id = add(
            b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(content)
            + content + b"\nendstream")
        page_ids.append(add(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] "
            b"/Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R >> >> "
            b"/Contents %d 0 R >>" % (_PDF_PAGE_W, _PDF_PAGE_H, content_id)))
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = (
        b"<< /Type /Pages /Kids ["
        + b" ".join(b"%d 0 R" % pid for pid in page_ids)
        + b"] /Count %d >>" % len(page_ids))
    objects[2] = (b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
                  b"/Encoding /WinAnsiEncoding >>")
    objects[3] = (b"<< /Type /Font /Subtype /Type1 "
                  b"/BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    objects[4] = (b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier "
                  b"/Encoding /WinAnsiEncoding >>")
    exp_id = _pdf_escape(str(payload["experiment"].get("experiment_id", "")))
    objects[5] = (
        b"<< /Title (Parallax-Eval redacted export " + exp_id + b") "
        b"/Subject (Labels and metrics only; no prompt, response, "
        b"judge-reasoning, or critic-critique text) >>")

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n" % (len(objects) + 1)
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += (b"trailer\n<< /Size %d /Root 1 0 R /Info 6 0 R >>\n"
            b"startxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref))
    return bytes(out)
