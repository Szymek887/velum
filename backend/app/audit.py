"""Zapis zdarzeń w dzienniku audytu (WF-43). Wpis zatwierdza się razem z operacją."""

from enum import StrEnum
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditLog


class Action(StrEnum):
    LOGIN_SUCCESS = "auth.login_success"
    LOGIN_FAILED = "auth.login_failed"
    ACCOUNT_LOCKED = "auth.account_locked"
    LOGOUT = "auth.logout"
    PASSWORD_CHANGED = "auth.password_changed"
    TOTP_CONFIGURED = "auth.totp_configured"
    USER_CREATED = "user.created"
    USER_UPDATED = "user.updated"
    USER_TOTP_RESET = "user.totp_reset"
    SETTINGS_UPDATED = "settings.updated"
    JOB_EXPIRED = "job.expired"
    VAULT_SHREDDED = "vault.shredded"
    UPLOAD_CREATED = "upload.created"
    UPLOAD_REJECTED = "upload.rejected"
    UPLOAD_DELETED = "upload.deleted"
    JOB_CREATED = "job.created"
    JOB_ANALYZED = "job.analyzed"
    JOB_FAILED = "job.failed"
    JOB_APPROVED = "job.approved"
    JOB_REJECTED = "job.rejected"
    JOB_EXPORTED = "job.exported"
    RESULT_DOWNLOADED = "result.downloaded"
    RESULT_SUBTITLES_DOWNLOADED = "result.subtitles_downloaded"
    RESULT_DELETED = "result.deleted"
    REPORTER_CREATED = "reporter.created"
    REPORTER_DELETED = "reporter.deleted"
    REPORTER_VOICE_SET = "reporter.voice_set"
    REVIEW_ANALYSIS_VIEWED = "review.analysis_viewed"
    REVIEW_ORIGINAL_VIEWED = "review.original_viewed"
    REVIEW_TRACK_UPDATED = "review.track_updated"
    REVIEW_TRACK_ADDED = "review.track_added"
    REVIEW_TRACK_DELETED = "review.track_deleted"
    REVIEW_SEGMENT_UPDATED = "review.segment_updated"


def record(
    db: Session,
    action: Action,
    *,
    user_id: int | None,
    ip: str | None,
    object_type: str | None = None,
    object_id: str | int | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    entry = AuditLog(
        action=action.value,
        user_id=user_id,
        ip=ip,
        object_type=object_type,
        object_id=None if object_id is None else str(object_id),
        details=details or {},
    )
    db.add(entry)
    db.flush()
    return entry
