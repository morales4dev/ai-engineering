"""PostgreSQL persistence for named agent profiles."""

from __future__ import annotations

from datetime import UTC, datetime

import structlog
from sqlalchemy import desc, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from persistence.database import get_engine
from persistence.models import AgentProfileRow
from schemas.agent_profiles import AgentProfile, AgentProfileInput

log = structlog.get_logger()


class AgentProfilesUnavailable(Exception):
    """Raised when profile storage is unavailable."""


class AgentProfileNotFound(Exception):
    """Raised when an operation targets a missing profile."""


class AgentProfileNameConflict(Exception):
    """Raised when a profile name is already in use."""


def _engine():
    engine = get_engine()
    if engine is None:
        raise AgentProfilesUnavailable("DATABASE_URL is not set")
    return engine


def _as_profile(row: AgentProfileRow) -> AgentProfile:
    config = dict(row.config or {})
    return AgentProfile(
        id=row.id,
        name=row.name,
        persona=row.persona,
        is_default=row.is_default,
        avatar_base64=row.avatar_base64,
        avatar_content_type=row.avatar_content_type,
        created_at=row.created_at or datetime.now(UTC),
        updated_at=row.updated_at or datetime.now(UTC),
        **config,
    )


def _config(payload: AgentProfileInput) -> dict:
    return payload.model_dump(
        exclude={
            "name",
            "persona",
            "is_default",
            "avatar_base64",
            "avatar_content_type",
        },
        exclude_none=True,
    )


def list_profiles() -> list[AgentProfile]:
    try:
        with Session(_engine()) as session:
            rows = session.scalars(
                select(AgentProfileRow).order_by(
                    desc(AgentProfileRow.is_default), func.lower(AgentProfileRow.name)
                )
            ).all()
            return [_as_profile(row) for row in rows]
    except AgentProfilesUnavailable:
        raise
    except Exception as exc:
        raise AgentProfilesUnavailable(str(exc)[:200]) from exc


def get_profile(profile_id: int) -> AgentProfile:
    try:
        with Session(_engine()) as session:
            row = session.get(AgentProfileRow, profile_id)
            if row is None:
                raise AgentProfileNotFound(profile_id)
            return _as_profile(row)
    except AgentProfileNotFound:
        raise
    except AgentProfilesUnavailable:
        raise
    except Exception as exc:
        raise AgentProfilesUnavailable(str(exc)[:200]) from exc


def _clear_default(session: Session) -> None:
    session.execute(
        update(AgentProfileRow).where(AgentProfileRow.is_default.is_(True)).values(is_default=False)
    )


def create_profile(payload: AgentProfileInput) -> AgentProfile:
    try:
        with Session(_engine()) as session:
            if payload.is_default:
                _clear_default(session)
            row = AgentProfileRow(
                name=payload.name,
                persona=payload.persona,
                config=_config(payload),
                is_default=payload.is_default,
                avatar_base64=payload.avatar_base64,
                avatar_content_type=payload.avatar_content_type,
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return _as_profile(row)
    except IntegrityError as exc:
        raise AgentProfileNameConflict(payload.name) from exc
    except AgentProfilesUnavailable:
        raise
    except Exception as exc:
        raise AgentProfilesUnavailable(str(exc)[:200]) from exc


def update_profile(profile_id: int, payload: AgentProfileInput) -> AgentProfile:
    try:
        with Session(_engine()) as session:
            row = session.get(AgentProfileRow, profile_id)
            if row is None:
                raise AgentProfileNotFound(profile_id)
            if payload.is_default:
                _clear_default(session)
            row.name = payload.name
            row.persona = payload.persona
            row.config = _config(payload)
            row.is_default = payload.is_default
            row.avatar_base64 = payload.avatar_base64
            row.avatar_content_type = payload.avatar_content_type
            session.commit()
            session.refresh(row)
            return _as_profile(row)
    except (AgentProfileNotFound, AgentProfileNameConflict, AgentProfilesUnavailable):
        raise
    except IntegrityError as exc:
        raise AgentProfileNameConflict(payload.name) from exc
    except Exception as exc:
        raise AgentProfilesUnavailable(str(exc)[:200]) from exc


def delete_profile(profile_id: int) -> None:
    try:
        with Session(_engine()) as session:
            row = session.get(AgentProfileRow, profile_id)
            if row is None:
                raise AgentProfileNotFound(profile_id)
            session.delete(row)
            session.commit()
    except (AgentProfileNotFound, AgentProfilesUnavailable):
        raise
    except Exception as exc:
        raise AgentProfilesUnavailable(str(exc)[:200]) from exc
