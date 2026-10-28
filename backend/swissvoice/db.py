"""SQLite persistence for recordings, transcriptions and reference corrections."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    Engine,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    event,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    mapped_column,
    relationship,
    sessionmaker,
)


def utcnow() -> datetime:
    """Naive UTC timestamp (SQLite has no time zone support); serialised with 'Z'."""
    return datetime.now(UTC).replace(tzinfo=None)


def new_id() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class Recording(Base):
    """One audio input. Comparisons store several transcriptions per recording."""

    __tablename__ = "recordings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
    source: Mapped[str] = mapped_column(String(16))
    container: Mapped[str] = mapped_column(String(16))
    content_type: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    duration_seconds: Mapped[float] = mapped_column(Float)
    # Server-generated file name inside the audio directory; set only when retained.
    audio_filename: Mapped[str | None] = mapped_column(String(64), default=None)
    # Verified references, kept per style so that dialect transcripts are never
    # scored against Standard German text and vice versa.
    reference_standard_german: Mapped[str | None] = mapped_column(Text, default=None)
    reference_swiss_german: Mapped[str | None] = mapped_column(Text, default=None)
    reference_updated_at: Mapped[datetime | None] = mapped_column(default=None)

    transcriptions: Mapped[list[Transcription]] = relationship(
        back_populates="recording",
        cascade="all, delete-orphan",
        order_by="Transcription.created_at",
        lazy="selectin",
    )


class Transcription(Base):
    __tablename__ = "transcriptions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    recording_id: Mapped[str] = mapped_column(
        ForeignKey("recordings.id", ondelete="CASCADE"), index=True
    )
    comparison_id: Mapped[str | None] = mapped_column(String(36), default=None, index=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    provider: Mapped[str] = mapped_column(String(64))
    provider_label: Mapped[str] = mapped_column(String(128))
    model: Mapped[str] = mapped_column(String(128))
    requested_style: Mapped[str] = mapped_column(String(32))
    observed_style: Mapped[str] = mapped_column(String(32), default="unknown")
    language: Mapped[str | None] = mapped_column(String(16), default=None)
    context_hint: Mapped[str | None] = mapped_column(Text, default=None)
    status: Mapped[str] = mapped_column(String(16))
    # Raw provider output, never modified after creation.
    text: Mapped[str | None] = mapped_column(Text, default=None)
    error_code: Mapped[str | None] = mapped_column(String(64), default=None)
    error_message: Mapped[str | None] = mapped_column(Text, default=None)
    processing_ms: Mapped[int | None] = mapped_column(Integer, default=None)
    detected_language: Mapped[str | None] = mapped_column(String(16), default=None)
    metadata_json: Mapped[str | None] = mapped_column(Text, default=None)

    recording: Mapped[Recording] = relationship(back_populates="transcriptions")

    @property
    def metadata_dict(self) -> dict[str, Any]:
        return json.loads(self.metadata_json) if self.metadata_json else {}


def create_db_engine(url: str) -> Engine:
    connect_args: dict[str, Any] = {}
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    engine = create_engine(url, connect_args=connect_args)
    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_connection: Any, _record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    Base.metadata.create_all(engine)
    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Any]:
    return sessionmaker(bind=engine, expire_on_commit=False)
