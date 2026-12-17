"""add registration candidates

등록 후보(add-registration-candidates): 소장 도서가 되기 전의 책과 외부에서 찾은 값.
되돌리면 등록하지 않은 후보만 사라진다. 소장 도서와 공식 서지는 그대로다.

Revision ID: e6a1c4d8b253
Revises: d5f8b2c7e340
Create Date: 2026-12-18 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "e6a1c4d8b253"
down_revision: str | Sequence[str] | None = "d5f8b2c7e340"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "registration_candidates"
UNIQUE_ACCESSION = "uq_registration_candidates_library_id_accession_number"


def _enum(name: str, *values: str) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=True, length=32)


def _text(name: str, length: int) -> sa.Column:
    return sa.Column(name, sa.String(length=length), nullable=True)


def _time(name: str, **kwargs) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), **kwargs)


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("library_id", sa.Integer(), nullable=False),
        sa.Column("origin", _enum("candidate_origin", "file", "manual"), nullable=False),
        _text("accession_number", 50),
        _text("title", 500),
        _text("author", 300),
        sa.Column("isbn", sa.CHAR(length=13), nullable=True),
        _text("publisher", 200),
        sa.Column("published_date", sa.Date(), nullable=True),
        _text("kdc", 20),
        _text("call_number", 100),
        _text("shelf_location", 100),
        _text("separate_mark", 50),
        _text("addition_code", 50),
        sa.Column(
            "acquisition_type",
            _enum("acquisition_type", "purchased", "donated", "unknown"),
            nullable=True,
        ),
        sa.Column("price", sa.Integer(), nullable=True),
        _text("donor", 200),
        sa.Column(
            "lookup_status",
            _enum(
                "lookup_status",
                "waiting",
                "found",
                "choose",
                "not_found",
                "unavailable",
                "input_only",
            ),
            server_default="waiting",
            nullable=False,
        ),
        sa.Column("found", postgresql.JSONB(none_as_null=True), nullable=True),
        sa.Column("choices", postgresql.JSONB(none_as_null=True), nullable=True),
        _time("checked_at", nullable=True),
        _time("created_at", server_default=sa.text("now()"), nullable=False),
        _time("updated_at", server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("isbn ~ '^[0-9]{13}$'", name=op.f(f"ck_{TABLE}_isbn_format")),
        sa.CheckConstraint(
            "title IS NOT NULL OR isbn IS NOT NULL", name=op.f(f"ck_{TABLE}_title_or_isbn")
        ),
        sa.CheckConstraint("price >= 0", name=op.f(f"ck_{TABLE}_price_nonnegative")),
        sa.CheckConstraint(
            "(lookup_status = 'found') = (found IS NOT NULL)",
            name=op.f(f"ck_{TABLE}_found_matches_status"),
        ),
        sa.CheckConstraint(
            "(lookup_status = 'choose') = (choices IS NOT NULL)",
            name=op.f(f"ck_{TABLE}_choices_match_status"),
        ),
        sa.ForeignKeyConstraint(
            ["library_id"],
            ["libraries.id"],
            name=op.f(f"fk_{TABLE}_library_id_libraries"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
    )
    op.create_index(
        UNIQUE_ACCESSION,
        TABLE,
        ["library_id", "accession_number"],
        unique=True,
        postgresql_where=sa.text("accession_number IS NOT NULL"),
    )
    op.create_index(f"ix_{TABLE}_library_id_isbn", TABLE, ["library_id", "isbn"])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table(TABLE)
