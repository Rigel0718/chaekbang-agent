"""공식 서지(기관 공통), 기관 도서와 소장 사본(기관별)."""

from datetime import date, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from app.central.models import Book
from app.core.contributors import author_keys
from app.core.model_base import ISBN_PATTERN, Base, TimestampMixin, str_enum
from app.core.text import JAMO_STARTS_FUNCTION, clean_spaces, compact_computed, kdc_key

# 공식 서지와 기관 도서가 함께 가진 서지 필드. 연결된 도서는 공식 값을 먼저 보여 준다.
BIBLIOGRAPHIC_FIELDS = (
    "title",
    "author",
    "publisher",
    "published_date",
    "list_price",
    "kdc",
    "cover_url",
    "description",
)
# 공식 서지에만 있는 필드. 기관은 입력하지 않고, 연결되면 조회 응답에 나온다.
OFFICIAL_ONLY_FIELDS = (
    "subtitle",
    "table_of_contents",
    "series_name",
    "external_source",  # 서명·저자의 출처
    "cover_source",  # 표지 URL의 출처(`Book.cover_source`)
    "external_url",
    "external_category",
)


class EnrichmentStatus(StrEnum):
    PENDING = "pending"  # 공식 서지 채움 대기
    ENRICHED = "enriched"  # 공식 서지에 연결됨
    NOT_FOUND = "not_found"  # 외부 API에서 찾지 못함
    MISMATCH = "mismatch"  # 응답의 ISBN이 요청과 다름


class HoldingStatus(StrEnum):
    AVAILABLE = "available"
    ON_LOAN = "on_loan"
    LOST = "lost"
    DAMAGED = "damaged"
    WITHDRAWN = "withdrawn"  # 제적: 가져온 파일에서 빠졌거나 관리자가 뺀 사본


class AcquisitionType(StrEnum):
    PURCHASED = "purchased"  # 매입·공식 납품
    DONATED = "donated"  # 기증
    UNKNOWN = "unknown"  # 알 수 없음 (도서 목록 가져오기에서만 생긴다)


class HoldingSource(StrEnum):
    MANUAL = "manual"
    IMPORTED = "imported"


class ImportStatus(StrEnum):
    PREVIEW = "preview"  # 미리 보기만 만들었다. 소장 도서는 바뀌지 않았다
    APPLIED = "applied"


class LibraryBook(TimestampMixin, Base):
    """기관 도서: 이 도서관의 그 책. 기관 값과 ISBN 없는 책이 여기 있다."""

    __tablename__ = "library_books"
    __table_args__ = (
        UniqueConstraint("library_id", "id", name="uq_library_books_library_id_id"),
        UniqueConstraint("library_id", "isbn", name="uq_library_books_library_id_isbn"),
        CheckConstraint(f"isbn ~ '{ISBN_PATTERN}'", name="isbn_format"),
        CheckConstraint("list_price >= 0", name="list_price_nonnegative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    library_id: Mapped[int] = mapped_column(ForeignKey("libraries.id", ondelete="RESTRICT"))
    book_id: Mapped[int | None] = mapped_column(
        ForeignKey("books.id", ondelete="RESTRICT"), index=True
    )
    isbn: Mapped[str | None] = mapped_column(CHAR(13))
    title: Mapped[str] = mapped_column(String(500))
    author: Mapped[str] = mapped_column(String(300))
    # 서명·저자 찾기 키(`app/core/text.py`의 `jamo_starts`). DB가 계산하고 코드는 쓰지 않는다
    title_jamo_starts: Mapped[list[str] | None] = mapped_column(
        ARRAY(Text), Computed(f"{JAMO_STARTS_FUNCTION}(title)", persisted=True)
    )
    author_jamo_starts: Mapped[list[str] | None] = mapped_column(
        ARRAY(Text), Computed(f"{JAMO_STARTS_FUNCTION}(author)", persisted=True)
    )
    # 저자 키(`app/core/contributors.py`의 `author_keys`): 기관 저자 원문의 지은이 이름 맞춤 키.
    # 저자를 쓸 때 `_set_author_keys`가 함께 정한다. 기본값이 없어 빠뜨린 직접 저장은 DB가 거부한다.
    # 연결 여부와 상관없이 채우고, 공식 서지에 연결되지 않은 책에서만 읽는다(같은 저자 조회).
    author_keys: Mapped[list[str]] = mapped_column(ARRAY(Text))
    publisher: Mapped[str | None] = mapped_column(String(200))
    published_date: Mapped[date | None] = mapped_column(Date)
    list_price: Mapped[int | None] = mapped_column(Integer)
    kdc: Mapped[str | None] = mapped_column(String(20))
    cover_url: Mapped[str | None] = mapped_column(String(1000))
    description: Mapped[str | None] = mapped_column(Text)
    # 키워드 검색 칸의 비교용 값(`app/core/text.py`의 `compact`). DB가 계산하고 코드는 쓰지 않는다.
    # 부제·시리즈 칸은 기관 도서에 없다(공식 서지에만)
    title_compact: Mapped[str | None] = mapped_column(Text, compact_computed("title"))
    author_compact: Mapped[str | None] = mapped_column(Text, compact_computed("author"))
    description_compact: Mapped[str | None] = mapped_column(Text, compact_computed("description"))
    enrichment_status: Mapped[EnrichmentStatus] = mapped_column(
        str_enum(EnrichmentStatus, "enrichment_status"),
        server_default=EnrichmentStatus.PENDING.value,
    )
    enrichment_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    book: Mapped[Book | None] = relationship(lazy="joined")

    @validates("author")
    def _set_author_keys(self, _key: str, value: str) -> str:
        """저자를 쓰는 모든 ORM 경로(등록, 수정, 가져오기)가 저자 키를 함께 정한다."""
        self.author_keys = author_keys(value)
        return value

    @validates("kdc")
    def _normalize_kdc(self, _key: str, value: str | None) -> str | None:
        """분류기호는 KDC 숫자 문자열로 맞춘다. 읽을 수 없으면 공백만 정리해 둔다."""
        if value is None:
            return None
        return kdc_key(value) or clean_spaces(value) or None

    def shown(self, field: str) -> Any:
        """표시 값: 연결된 공식 서지의 값을 먼저 쓰고, 비어 있으면 기관 값을 쓴다."""
        official = getattr(self.book, field) if self.book is not None else None
        return official if official is not None else getattr(self, field)


class Holding(TimestampMixin, Base):
    __tablename__ = "holdings"
    __table_args__ = (
        UniqueConstraint(
            "library_id", "accession_number", name="uq_holdings_library_id_accession_number"
        ),
        UniqueConstraint("library_id", "id", name="uq_holdings_library_id_id"),
        ForeignKeyConstraint(
            ["library_id", "library_book_id"],
            ["library_books.library_id", "library_books.id"],
            name="fk_holdings_library_id_library_book_id_library_books",
            ondelete="RESTRICT",
        ),
        CheckConstraint("purchase_price >= 0", name="purchase_price_nonnegative"),
        CheckConstraint(
            "(acquisition_type = 'purchased' AND donor IS NULL"
            " AND (purchase_price IS NOT NULL OR source = 'imported'))"
            " OR (acquisition_type = 'donated' AND purchase_price IS NULL)"
            " OR (acquisition_type = 'unknown' AND purchase_price IS NULL AND donor IS NULL)",
            name="acquisition_fields",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    library_id: Mapped[int] = mapped_column(ForeignKey("libraries.id", ondelete="RESTRICT"))
    library_book_id: Mapped[int] = mapped_column(Integer, index=True)
    accession_number: Mapped[str] = mapped_column(String(50))
    call_number: Mapped[str | None] = mapped_column(String(100))
    shelf_location: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[HoldingStatus] = mapped_column(
        str_enum(HoldingStatus, "holding_status"), server_default=HoldingStatus.AVAILABLE.value
    )
    acquisition_type: Mapped[AcquisitionType] = mapped_column(
        str_enum(AcquisitionType, "acquisition_type")
    )
    purchase_price: Mapped[int | None] = mapped_column(Integer)
    donor: Mapped[str | None] = mapped_column(String(200))
    source: Mapped[HoldingSource] = mapped_column(
        str_enum(HoldingSource, "holding_source"), server_default=HoldingSource.MANUAL.value
    )
    library_book: Mapped[LibraryBook] = relationship(lazy="joined")


class HoldingImport(TimestampMixin, Base):
    """도서 목록 가져오기 기록. 인식한 열의 값만 rows에 둔다. 원본 파일은 저장하지 않는다."""

    __tablename__ = "holding_imports"
    __table_args__ = (
        UniqueConstraint("library_id", "id", name="uq_holding_imports_library_id_id"),
        ForeignKeyConstraint(
            ["library_id", "staff_user_id"],
            ["staff_users.library_id", "staff_users.id"],
            name="fk_holding_imports_library_id_staff_user_id_staff_users",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    library_id: Mapped[int] = mapped_column(ForeignKey("libraries.id", ondelete="RESTRICT"))
    staff_user_id: Mapped[int] = mapped_column(Integer)
    filename: Mapped[str] = mapped_column(String(300))
    status: Mapped[ImportStatus] = mapped_column(
        str_enum(ImportStatus, "import_status"), server_default=ImportStatus.PREVIEW.value
    )
    column_mapping: Mapped[dict[str, Any]] = mapped_column(JSONB)
    rows: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
