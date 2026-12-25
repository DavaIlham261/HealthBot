"""Akses database untuk halaman pemilik: pengaturan tersimpan, versi prompt, statistik.

Fungsi di sini sinkron dan menerima Session; pemanggil (endpoint FastAPI sinkron) yang
mengatur commit untuk operasi tulis.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from pydantic import ValidationError
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, sessionmaker

from app.chat import quota
from app.chat.errors import ChatError
from app.chat.limits import DemoLimits
from app.db.models import AppSetting, LLMTrace, PromptVersion, UsageCounter

log = structlog.get_logger()

DEMO_LIMITS_KEY = "demo_limits"
MODEL_ORDER_KEY = "model_order"
SYSTEM_PROMPT_NAME = "system"


# ── pengaturan tersimpan (app_settings) ─────────────────────────────────────────


def save_setting(db: Session, key: str, value: Any, email: str) -> None:
    stmt = pg_insert(AppSetting).values(key=key, value=value, updated_by=email)
    db.execute(
        stmt.on_conflict_do_update(
            index_elements=[AppSetting.key],
            set_={"value": stmt.excluded.value, "updated_by": email, "updated_at": func.now()},
        )
    )


def delete_setting(db: Session, key: str) -> None:
    db.execute(delete(AppSetting).where(AppSetting.key == key))


def _load(sf: sessionmaker[Session], key: str) -> Any | None:
    with sf() as db:
        return db.scalar(select(AppSetting.value).where(AppSetting.key == key))


def parse_demo_limits(raw: Any, defaults: DemoLimits) -> DemoLimits:
    if raw is None:
        return defaults
    try:
        return DemoLimits.model_validate(raw)
    except ValidationError:
        log.warning("owner.saved_limits_invalid")  # nilai rusak: pakai bawaan, jangan gagal start
        return defaults


def load_demo_limits(sf: sessionmaker[Session], defaults: DemoLimits) -> DemoLimits:
    """Batas tersimpan, atau `defaults` (dari environment) bila belum pernah diubah/rusak."""
    return parse_demo_limits(_load(sf, DEMO_LIMITS_KEY), defaults)


def saved_demo_limits(db: Session, defaults: DemoLimits) -> DemoLimits:
    """Sama seperti load_demo_limits, tetapi memakai Session yang sudah ada."""
    raw = db.scalar(select(AppSetting.value).where(AppSetting.key == DEMO_LIMITS_KEY))
    return parse_demo_limits(raw, defaults)


def load_model_order(sf: sessionmaker[Session]) -> list[tuple[str, bool]] | None:
    raw = _load(sf, MODEL_ORDER_KEY)
    if not isinstance(raw, list):
        return None
    out: list[tuple[str, bool]] = []
    for item in raw:
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            out.append((item["id"], bool(item.get("enabled", True))))
    return out or None


# ── versi prompt ────────────────────────────────────────────────────────────────


def list_prompts(db: Session, name: str = SYSTEM_PROMPT_NAME) -> list[PromptVersion]:
    return list(
        db.scalars(
            select(PromptVersion)
            .where(PromptVersion.name == name)
            .order_by(PromptVersion.id.desc())
        )
    )


def _deactivate(db: Session, name: str) -> None:
    db.execute(
        update(PromptVersion)
        .where(PromptVersion.name == name, PromptVersion.is_active.is_(True))
        .values(is_active=False)
    )


def create_prompt(
    db: Session, content: str, email: str, *, activate: bool, name: str = SYSTEM_PROMPT_NAME
) -> PromptVersion:
    if activate:
        _deactivate(db, name)  # dulu nonaktifkan, baru sisipkan (indeks unik: satu aktif per nama)
    row = PromptVersion(name=name, content=content, is_active=activate, created_by=email)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def activate_prompt(db: Session, prompt_id: int, name: str = SYSTEM_PROMPT_NAME) -> PromptVersion:
    row = db.scalar(
        select(PromptVersion).where(PromptVersion.id == prompt_id, PromptVersion.name == name)
    )
    if row is None:
        raise ChatError("prompt_not_found", "Versi prompt tidak ditemukan.", status=404)
    _deactivate(db, name)
    row.is_active = True
    db.commit()
    db.refresh(row)
    return row


def deactivate_prompts(db: Session, name: str = SYSTEM_PROMPT_NAME) -> None:
    """Tidak ada versi aktif = sistem memakai prompt bawaan di kode."""
    _deactivate(db, name)
    db.commit()


# ── statistik ───────────────────────────────────────────────────────────────────


def usage_today(db: Session, tz: str) -> dict[str, int]:
    day, _, _ = quota.day_bounds(tz)
    global_count = db.scalar(
        select(UsageCounter.message_count).where(
            UsageCounter.scope == "global", UsageCounter.scope_id == "", UsageCounter.day == day
        )
    )
    visitors = db.scalar(
        select(func.count())
        .select_from(UsageCounter)
        .where(UsageCounter.scope == "visitor", UsageCounter.day == day)
    )
    return {"messages": global_count or 0, "active_visitors": visitors or 0}


def _total_ms(timings: dict[str, Any]) -> int:
    return int(sum(v for v in timings.values() if isinstance(v, int | float)))


def trace_summary(db: Session, hours: int = 24) -> dict[str, Any]:
    since = datetime.now(UTC) - timedelta(hours=hours)
    rows = db.execute(
        select(
            LLMTrace.model_id,
            LLMTrace.error,
            LLMTrace.fallback_depth,
            LLMTrace.prompt_tokens,
            LLMTrace.completion_tokens,
            LLMTrace.timings_ms,
        )
        .where(LLMTrace.created_at >= since)
        .order_by(LLMTrace.created_at.desc())
        .limit(5000)
    ).all()

    by_model: dict[str, dict[str, Any]] = {}
    errors = fallbacks = prompt_tokens = completion_tokens = 0
    latencies: list[int] = []
    for r in rows:
        if r.error:
            errors += 1
            continue
        if r.fallback_depth:
            fallbacks += 1
        prompt_tokens += r.prompt_tokens or 0
        completion_tokens += r.completion_tokens or 0
        total = _total_ms(r.timings_ms or {})
        latencies.append(total)
        m = by_model.setdefault(
            r.model_id or "?",
            {
                "model_id": r.model_id or "?",
                "count": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "latency_sum": 0,
            },
        )
        m["count"] += 1
        m["prompt_tokens"] += r.prompt_tokens or 0
        m["completion_tokens"] += r.completion_tokens or 0
        m["latency_sum"] += total

    models = []
    for m in sorted(by_model.values(), key=lambda x: -x["count"]):
        models.append(
            {
                "model_id": m["model_id"],
                "count": m["count"],
                "prompt_tokens": m["prompt_tokens"],
                "completion_tokens": m["completion_tokens"],
                "avg_latency_ms": round(m["latency_sum"] / m["count"]),
            }
        )
    return {
        "hours": hours,
        "answered": len(latencies),
        "errors": errors,
        "fallbacks": fallbacks,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "avg_latency_ms": round(sum(latencies) / len(latencies)) if latencies else None,
        "by_model": models,
    }


def recent_traces(db: Session, limit: int) -> list[LLMTrace]:
    return list(db.scalars(select(LLMTrace).order_by(LLMTrace.id.desc()).limit(limit)))
