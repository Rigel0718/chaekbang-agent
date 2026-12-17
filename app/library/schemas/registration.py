"""등록 후보의 요청·응답. 기증처는 받기만 하고 응답에는 있는지만 알린다."""

from datetime import date, datetime
from typing import Annotated, Any, Self

from pydantic import BaseModel, BeforeValidator, Field, model_validator

from app.central.models import ExternalSource
from app.core.schemas import Isbn, Page, ReadModel, Won
from app.library.importing.normalize import clean_text
from app.library.importing.rows import MAX_LENGTHS
from app.library.models.catalog import AcquisitionType
from app.library.models.registration import (
    COPIES_MAX,
    DESCRIPTION_MAX,
    CandidateOrigin,
    LookupStatus,
    RegistrationCandidate,
)
from app.library.services.registration import (
    CandidateGroup,
    CandidateView,
    Reason,
    clean_description,
)

MAX_WON = 2**31 - 1  # 금액 열(Integer)의 상한


def _blank_to_none(value: Any) -> Any:
    """앞뒤 공백을 정리하고 빈 글자는 값 없음으로 본다."""
    return clean_text(value) if isinstance(value, str) else value


def _clean_description(value: Any) -> Any:
    """소개는 줄바꿈을 남기고 앞뒤 공백만 뺀다."""
    return clean_description(value) if isinstance(value, str) else value


def _text(name: str, default: int = 50) -> Any:
    limited = Annotated[str, Field(max_length=MAX_LENGTHS.get(name, default))]
    return Annotated[limited | None, BeforeValidator(_blank_to_none)]


class CandidateWrite(BaseModel):
    """입력 값. 도서명과 ISBN 중 하나는 있어야 하고 나머지는 비어 있어도 된다."""

    accession_number: _text("accession_number") = None
    title: _text("title") = None
    author: _text("author") = None
    isbn: Annotated[Isbn | None, BeforeValidator(_blank_to_none)] = None
    publisher: _text("publisher") = None
    published_date: date | None = None
    kdc: _text("kdc") = None
    call_number: _text("call_number") = None
    shelf_location: _text("shelf_location") = None
    separate_mark: _text("separate_mark") = None
    addition_code: _text("addition_code") = None
    acquisition_type: AcquisitionType | None = None
    price: Annotated[Won, Field(le=MAX_WON)] | None = None
    donor: _text("donor") = None
    description: Annotated[
        Annotated[str, Field(max_length=DESCRIPTION_MAX)] | None,
        BeforeValidator(_clean_description),
    ] = None
    copies: Annotated[int, Field(ge=1, le=COPIES_MAX)] = 1


class CandidateCreate(CandidateWrite):
    @model_validator(mode="after")
    def _title_or_isbn(self) -> Self:
        if self.title is None and self.isbn is None:
            raise ValueError("도서명이나 ISBN을 넣어 주세요")
        return self


class CandidateUpdate(CandidateWrite):
    """보낸 필드만 바꾼다. null로 보내면 비운다."""

    def changes(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True)


class FoundBookRead(BaseModel):
    """외부에서 찾은 책. 고칠 수 없다."""

    isbn: str
    title: str
    subtitle: str | None
    author: str
    publisher: str | None
    published_date: date | None
    list_price: int | None
    description: str | None
    kdc: str | None
    addition_symbol: str | None
    cover_url: str | None
    cover_source: ExternalSource | None
    source: ExternalSource

    @classmethod
    def of(cls, data: dict[str, Any]) -> "FoundBookRead":
        cover = data["cover_url"]
        # 필드별 출처가 없는 옛 공식 서지는 서지의 출처가 표지의 출처다
        source = data["field_sources"].get("cover_url", data["source"]) if cover else None
        return cls.model_validate({**data, "cover_source": source})


class HeldBookRead(ReadModel):
    """등록하면 사본이 더해질, 이미 있는 책."""

    library_book_id: int
    title: str
    author: str
    publisher: str | None
    copies: int  # 제적을 뺀 지금 권수


class CandidateRead(ReadModel):
    id: int
    group: CandidateGroup
    reasons: list[Reason]  # 확인이 필요한 까닭. `review`일 때만 있다
    origin: CandidateOrigin
    lookup_status: LookupStatus
    accession_number: str | None
    expected_accession_number: str | None  # 등록번호가 비었을 때 등록하면 받을 번호
    title: str | None
    author: str | None
    isbn: str | None
    publisher: str | None
    published_date: date | None
    kdc: str | None
    call_number: str | None
    shelf_location: str | None
    separate_mark: str | None
    addition_code: str | None
    acquisition_type: AcquisitionType | None
    price: int | None
    has_donor: bool
    description: str | None  # 관리자가 고친 소개. 찾은 소개는 `found`에 있다
    copies: int
    held: HeldBookRead | None
    found: FoundBookRead | None
    choices: list[FoundBookRead]
    checked_at: datetime | None
    created_at: datetime

    @classmethod
    def of(cls, view: CandidateView) -> "CandidateRead":
        row: RegistrationCandidate = view.candidate
        computed = {
            "group": view.group,
            "reasons": view.reasons,
            "expected_accession_number": view.expected_number,
            "held": HeldBookRead.model_validate(view.held) if view.held else None,
            "has_donor": row.donor is not None,
            "found": FoundBookRead.of(row.found) if row.found else None,
            "choices": [FoundBookRead.of(choice) for choice in row.choices or []],
        }
        own = set(cls.model_fields) - set(computed)
        return cls(**{name: getattr(row, name) for name in own}, **computed)


class CandidateCounts(BaseModel):
    waiting: int = 0
    ready: int = 0
    review: int = 0


class CandidatePage(Page[CandidateRead]):
    counts: CandidateCounts
    ready_copies: int  # [등록]하면 늘어날 사본
    ready_held_copies: int  # 그중 이미 있는 책의 사본


class CandidateFileResult(BaseModel):
    """파일로 더한 결과. 후보로 만들지 않은 행은 수만 알린다."""

    added: int
    owned: int  # 이미 소장한 등록번호
    duplicated: int  # 이미 후보에 있거나 파일 안에서 겹친 등록번호
    unreadable: int  # 도서명과 ISBN이 모두 없거나 값이 너무 긴 행


class LookupResult(BaseModel):
    processed: int
    remaining: int
    stopped_source: ExternalSource | None = None
    stopped_reason: str | None = None


class ChoiceRequest(BaseModel):
    """고를 책의 ISBN. null이면 입력한 정보만 쓴다. 고르면서 고친 입력 값을 함께 보낼 수 있다."""

    isbn: Isbn | None
    input: CandidateUpdate | None = None


class RegisterResult(BaseModel):
    registered: int  # 만든 사본의 수
