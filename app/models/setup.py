from datetime import datetime

from sqlalchemy import CheckConstraint, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class Activation(Base):
    """Retained in metadata so the previously deployed table remains intact."""

    __tablename__ = "admin_activation"
    __table_args__ = (CheckConstraint("id = 1", name="ck_single_activation"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    digest: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime]
    browser: Mapped[bool]
