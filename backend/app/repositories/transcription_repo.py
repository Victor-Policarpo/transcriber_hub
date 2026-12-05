"""PostgreSQL persistence for transcription records."""

from typing import Any
from uuid import UUID

import psycopg
from psycopg import sql
from psycopg.rows import DictRow, dict_row
from psycopg.types.json import Jsonb

from app.core.config import DATABASE_URL
from app.schemas.transcription import JobState


def _connect() -> psycopg.Connection[Any]:
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL is not configured")
    conn = psycopg.connect(DATABASE_URL)
    conn.row_factory = dict_row  # type: ignore[assignment]
    return conn


def _normalize_uuid(item_id: str) -> str | None:
    try:
        return str(UUID(item_id))
    except (ValueError, TypeError):
        return None


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def init_db() -> None:
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS transcriptions (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                title VARCHAR(255) NOT NULL,
                source_type VARCHAR(20) NOT NULL,
                source_url TEXT,
                duration_seconds INTEGER,
                language VARCHAR(10),
                preset VARCHAR(30) NOT NULL,
                raw_transcript TEXT NOT NULL,
                processed_markdown TEXT,
                metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_transcriptions_search
            ON transcriptions
            USING GIN (
                to_tsvector(
                    'portuguese',
                    coalesce(title, '') || ' ' || coalesce(processed_markdown, raw_transcript)
                )
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS transcription_jobs (
                id UUID PRIMARY KEY,
                title VARCHAR(255) NOT NULL,
                status VARCHAR(20) NOT NULL,
                progress INTEGER NOT NULL DEFAULT 0,
                message TEXT NOT NULL,
                transcription_id UUID REFERENCES transcriptions(id) ON DELETE SET NULL,
                error TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )


def upsert_job(job: JobState) -> None:
    """Persist queue state separately; unfinished jobs are not transcriptions."""
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO transcription_jobs (
                id, title, status, progress, message, transcription_id, error
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET
                title = EXCLUDED.title,
                status = EXCLUDED.status,
                progress = EXCLUDED.progress,
                message = EXCLUDED.message,
                transcription_id = EXCLUDED.transcription_id,
                error = EXCLUDED.error,
                updated_at = NOW()
            """,
            (
                job.job_id,
                job.title[:255],
                job.status.value.upper(),
                job.progress,
                job.message,
                job.transcription_id,
                job.error,
            ),
        )


def create(
    *,
    title: str,
    source_type: str,
    source_url: str | None,
    duration_seconds: int | None,
    language: str | None,
    preset: str,
    raw_transcript: str,
    processed_markdown: str | None,
    metadata: dict[str, Any],
) -> dict[str, Any]:
    safe_title = title.strip()[:255] or "Sem título"
    with _connect() as conn:
        row = conn.execute(
            """
            INSERT INTO transcriptions (
                title,
                source_type,
                source_url,
                duration_seconds,
                language,
                preset,
                raw_transcript,
                processed_markdown,
                metadata
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING *, id::text AS id
            """,
            (
                safe_title,
                source_type,
                source_url,
                duration_seconds,
                language,
                preset,
                raw_transcript,
                processed_markdown,
                Jsonb(metadata),
            ),
        ).fetchone()

    if row is None:
        raise RuntimeError("Failed to insert transcription record")
    return dict(row)


def list_all(search: str | None = None, preset: str | None = None) -> list[dict[str, Any]]:
    clauses: list[sql.Composable] = []
    params: list[Any] = []

    clean_search = search.strip() if search else ""
    if clean_search:
        clauses.append(
            sql.SQL(
                "("
                "title ILIKE %s ESCAPE '\\' OR "
                "to_tsvector('portuguese', coalesce(title, '') || ' ' || coalesce(processed_markdown, raw_transcript)) "
                "@@ plainto_tsquery('portuguese', %s)"
                ")"
            )
        )
        params.extend([f"%{_escape_like(clean_search)}%", clean_search])

    if preset and preset != "all":
        clauses.append(sql.SQL("preset = %s"))
        params.append(preset)

    where_clause = (
        sql.SQL(" WHERE ") + sql.SQL(" AND ").join(clauses) if clauses else sql.SQL("")
    )
    query = sql.SQL(
        "SELECT id::text AS id, title, source_type, source_url, duration_seconds, "
        "language, preset, metadata, created_at "
        "FROM transcriptions{where} ORDER BY created_at DESC"
    ).format(where=where_clause)

    with _connect() as conn:
        return [dict(row) for row in conn.execute(query, params).fetchall()]


def get_by_id(item_id: str) -> dict[str, Any] | None:
    normalized = _normalize_uuid(item_id)
    if normalized is None:
        return None

    with _connect() as conn:
        row = conn.execute(
            "SELECT *, id::text AS id FROM transcriptions WHERE id = %s",
            (normalized,),
        ).fetchone()
    return dict(row) if row is not None else None


def update_processed(
    item_id: str,
    processed_markdown: str | None,
    metadata_patch: dict[str, Any],
) -> dict[str, Any] | None:
    normalized = _normalize_uuid(item_id)
    if normalized is None:
        return None

    with _connect() as conn:
        row = conn.execute(
            """
            UPDATE transcriptions
            SET processed_markdown = %s,
                preset = coalesce(%s, preset),
                metadata = coalesce(metadata, '{}'::jsonb) || %s
            WHERE id = %s
            RETURNING *, id::text AS id
            """,
            (
                processed_markdown,
                metadata_patch.get("preset"),
                Jsonb(metadata_patch),
                normalized,
            ),
        ).fetchone()
    return dict(row) if row is not None else None


def delete_by_id(item_id: str) -> bool:
    normalized = _normalize_uuid(item_id)
    if normalized is None:
        return False

    with _connect() as conn:
        result = conn.execute("DELETE FROM transcriptions WHERE id = %s", (normalized,))
        return result.rowcount > 0
