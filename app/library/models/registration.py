"""등록 후보: 소장 도서가 되기 전의 책(기관별). 요구사항은 catalog/registration-candidates 스펙."""

from datetime import date, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.model_base import ISBN_PATTERN, Base, TimestampMixin, str_enum
from app.library.models.catalog import AcquisitionType

# 관리자가 적는 소개의 상한. 잰 책 중 이 길이까지는 임베딩 입력 한도(512토큰)를 넘지 않았다
DESCRIPTION_MAX = 800
COPIES_MAX = 99  # 후보 하나로 한 번에 등록하는 권수의 상한


class LookupStatus(StrEnum):
    WAITING = "waiting"  # 아직 확인하지 않음
    FOUND = "found"  # 책이 정해짐
    CHOOSE = "choose"  # 관리자가 골라야 함(여러 권, 제목이 다름)
    NOT_FOUND = "not_found"  # 세 출처에 없음
    UNAVAILABLE = "unavailable"  # 앞 출처에 없고 뒤 출처가 멈춰 확인하지 못함
    INPUT_ONLY = "input_only"  # 관리자가 입력한 정보만 쓰기로 함


class CandidateOrigin(StrEnum):
    FILE = "file"
    MANUAL = "manual"


class RegistrationCandidate(TimestampMixin, Base):
    """등록하려는 책 한 권. 검색·추천·분석은 이 테이블을 읽지 않는다.

    열은 입력 값이다. 외부에서 찾은 값은 `found`에만 두고, 등록할 때 공식 서지가 된다.
    후보를 지우면 찾은 값도 사라진다(YES24 값을 등록하지 않은 책까지 쌓지 않는다).
    """

    __tablename__ = "registration_candidates"
    __table_args__ = (
        CheckConstraint(f"isbn ~ '{ISBN_PATTERN}'", name="isbn_format"),
        CheckConstraint("title IS NOT NULL OR isbn IS NOT NULL", name="title_or_isbn"),
        CheckConstraint("price >= 0", name="price_nonnegative"),
        CheckConstraint(
            "(lookup_status = 'found') = (found IS NOT NULL)", name="found_matches_status"
        ),
        CheckConstraint(
            "(lookup_status = 'choose') = (choices IS NOT NULL)", name="choices_match_status"
        ),
        CheckConstraint(
            f"char_length(description) BETWEEN 1 AND {DESCRIPTION_MAX}", name="description_length"
        ),
        CheckConstraint(f"copies BETWEEN 1 AND {COPIES_MAX}", name="copies_range"),
        # 여러 권이면 번호를 이어서 매긴다. 적은 번호의 다음 번호는 이미 쓰였을 수 있다
        CheckConstraint("copies = 1 OR accession_number IS NULL", name="copies_unnumbered"),
        Index(
            "uq_registration_candidates_library_id_accession_number",
            "library_id",
            "accession_number",
            unique=True,
            postgresql_where=text("accession_number IS NOT NULL"),
        ),
        Index("ix_registration_candidates_library_id_isbn", "library_id", "isbn"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    library_id: Mapped[int] = mapped_column(ForeignKey("libraries.id", ondelete="RESTRICT"))
    origin: Mapped[CandidateOrigin] = mapped_column(str_enum(CandidateOrigin, "candidate_origin"))
    accession_number: Mapped[str | None] = mapped_column(String(50))
    title: Mapped[str | None] = mapped_column(String(500))
    author: Mapped[str | None] = mapped_column(String(300))
    isbn: Mapped[str | None] = mapped_column(CHAR(13))
    publisher: Mapped[str | None] = mapped_column(String(200))
    published_date: Mapped[date | None] = mapped_column(Date)
    kdc: Mapped[str | None] = mapped_column(String(20))
    call_number: Mapped[str | None] = mapped_column(String(100))
    shelf_location: Mapped[str | None] = mapped_column(String(100))
    separate_mark: Mapped[str | None] = mapped_column(String(50))  # 뜻은 기관 개별 기능이 해석한다
    addition_code: Mapped[str | None] = mapped_column(String(50))
    acquisition_type: Mapped[AcquisitionType | None] = mapped_column(
        str_enum(AcquisitionType, "acquisition_type")
    )
    price: Mapped[int | None] = mapped_column(Integer)
    donor: Mapped[str | None] = mapped_column(String(200))  # 응답에는 있는지만 알린다
    # 관리자가 고친 소개. 비면 고치지 않은 것이고, 찾은 소개는 `found`에 그대로 있다
    description: Mapped[str | None] = mapped_column(Text)
    copies: Mapped[int] = mapped_column(Integer, default=1, server_default="1")  # 등록할 권수

    lookup_status: Mapped[LookupStatus] = mapped_column(
        str_enum(LookupStatus, "lookup_status"), server_default=LookupStatus.WAITING.value
    )
    # 찾은 책의 값(`app/central/book_finder.py`의 `to_json`). none_as_null: 비우면 SQL NULL이다
    found: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    choices: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB(none_as_null=True))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
