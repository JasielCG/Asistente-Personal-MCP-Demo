from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base
from app.models.entities import now


class OAuthRequest(Base):
    __tablename__ = "oauth_requests"

    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    challenge: Mapped[str] = mapped_column(String(43))
    state: Mapped[str] = mapped_column(String(512))
    scope: Mapped[str] = mapped_column(String(32))
    expires_at: Mapped[datetime] = mapped_column(index=True)


class OAuthCode(Base):
    __tablename__ = "oauth_codes"

    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    admin_id: Mapped[int] = mapped_column(ForeignKey("admins.id"), index=True)
    challenge: Mapped[str] = mapped_column(String(43))
    scope: Mapped[str] = mapped_column(String(32))
    resource: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(index=True)


class OAuthGrant(Base):
    __tablename__ = "oauth_grants"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    admin_id: Mapped[int] = mapped_column(ForeignKey("admins.id"), index=True)
    access_digest: Mapped[str] = mapped_column(String(64), unique=True)
    refresh_digest: Mapped[str] = mapped_column(String(64), unique=True)
    resource: Mapped[str] = mapped_column(Text)
    scope: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(default=now)
    access_expires_at: Mapped[datetime]
    refresh_expires_at: Mapped[datetime] = mapped_column(index=True)


class MCPWrite(Base):
    __tablename__ = "mcp_writes"
    __table_args__ = (
        UniqueConstraint("admin_id", "tool", "request_id", name="uq_mcp_write_request"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    admin_id: Mapped[int] = mapped_column(ForeignKey("admins.id"), index=True)
    tool: Mapped[str] = mapped_column(String(64))
    request_id: Mapped[UUID | None]
    input_digest: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict] = mapped_column(JSON)
    origin: Mapped[str] = mapped_column(String(12), default="mcp")
    created_at: Mapped[datetime] = mapped_column(default=now)
