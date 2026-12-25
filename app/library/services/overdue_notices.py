"""연체 안내 service: 연체 안내 양식(기관마다 하나, 비면 기본 양식), 연체 줄, 연체 안내 목록.

관리 REST(`api/overdue_notices.py`)와 운영 에이전트의 연체 목록 tool(`overdue_tools.py`)이 이
함수들을 부른다. 양식은 `libraries.overdue_notice_body` 칸 하나이고 승인·이력이 없다. 저장하면 다음
목록부터 바로 쓰이고, 지우면 코드의 기본 양식(`overdue_template.DEFAULT_BODY`)으로 돌아간다. 연체
안내 목록은 요청할 때마다 지금의 연체 대출과 쓰는 양식으로 계산하고 저장하지 않는다. 회원 값은 이
service 밖(LLM)으로 나가지 않는다: tool은 `OverdueLoan`에서 회원 칸을 빼고 쓴다.
"""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.models import Book
from app.core import clock
from app.core.errors import InvalidRequestError
from app.library import overdue_template as tpl
from app.library.models.catalog import Holding, LibraryBook
from app.library.models.circulation import Loan, Member
from app.library.models.library import Library
from app.library.privacy import mask_personal
from app.library.schemas.overdue_notice import (
    LastMessageRead,
    NoticeLine,
    NoticeList,
    TemplateRead,
    TemplateWrite,
)
from app.library.services.overdue_exclusion import exclusion_of, last_messages

PERSONAL_IN_BODY = (
    "양식에 전화번호·이메일·회원번호 같은 개인정보가 있어요. 회원 값은 자리표시로만 써 주세요."
)


@dataclass(frozen=True)
class OverdueLoan:
    """연체 대출 한 건. 회원 칸은 관리자용 목록에만 쓰고 LLM에 보내는 tool은 쓰지 않는다."""

    loan_id: int
    title: str
    accession_number: str
    due_on: date
    overdue_days: int
    member_number: str
    name: str
    phone: str | None
    message_opt_out: bool


async def _library(session: AsyncSession, library_id: int) -> Library:
    library = await session.get(Library, library_id)
    assert library is not None
    return library


def current_body(library: Library) -> str:
    """그 기관이 쓰는 양식: 저장한 양식, 없으면 기본 양식."""
    return library.overdue_notice_body or tpl.DEFAULT_BODY


def _read(library: Library) -> TemplateRead:
    return TemplateRead(
        body=current_body(library),
        is_default=library.overdue_notice_body is None,
        default_body=tpl.DEFAULT_BODY,
    )


async def get_template(session: AsyncSession, library_id: int) -> TemplateRead:
    return _read(await _library(session, library_id))


async def save_template(
    session: AsyncSession, library_id: int, data: TemplateWrite
) -> TemplateRead:
    """양식을 통째로 바꾼다. 자리표시 규칙과 개인정보 형태를 어기면 422이고 바뀌지 않는다.

    개인정보 형태가 든 양식은 몰래 가리지 않고 거부한다. 메시지에 찾은 값을 담지 않는다.
    """
    library = await _library(session, library_id)
    tpl.check_body(data.body)
    if await mask_personal(session, library_id, data.body) != data.body:
        raise InvalidRequestError(PERSONAL_IN_BODY)
    library.overdue_notice_body = data.body
    await session.commit()
    return _read(library)


async def reset_template(session: AsyncSession, library_id: int) -> None:
    """기본 양식으로 되돌린다. 이미 기본 양식이어도 된다."""
    library = await _library(session, library_id)
    library.overdue_notice_body = None
    await session.commit()


async def overdue_loans(
    session: AsyncSession,
    library_id: int,
    today: date | None = None,
    *,
    loan_id: int | None = None,
) -> list[OverdueLoan]:
    """연체 대출을 회원번호, 반납 예정일, 대출 id 순으로 돌려준다(`services/loans.py`와 같은 조건).
    loan_id를 주면 그 대출만 본다(아직 연체인지 다시 볼 때).

    도서명은 공식 서지를 먼저 쓴다. 미반납 대출은 저장 계층이 회원을 요구하므로 회원은 늘 있다.
    """
    today = today or clock.today()
    query = (
        select(
            Loan.id,
            Loan.due_on,
            Holding.accession_number,
            LibraryBook.title.label("own_title"),
            Book.title.label("official_title"),
            Member.member_number,
            Member.name,
            Member.phone,
            Member.message_opt_out,
        )
        .join(
            Holding,
            and_(Holding.library_id == Loan.library_id, Holding.id == Loan.holding_id),
        )
        .join(
            LibraryBook,
            and_(
                LibraryBook.library_id == Holding.library_id,
                LibraryBook.id == Holding.library_book_id,
            ),
        )
        .outerjoin(Book, Book.id == LibraryBook.book_id)
        .join(Member, and_(Member.library_id == Loan.library_id, Member.id == Loan.member_id))
        .where(Loan.library_id == library_id, Loan.returned_on.is_(None), Loan.due_on < today)
        .order_by(Member.member_number, Loan.due_on, Loan.id)
    )
    if loan_id is not None:
        query = query.where(Loan.id == loan_id)
    return [
        OverdueLoan(
            loan_id=row.id,
            title=row.official_title if row.official_title is not None else row.own_title,
            accession_number=row.accession_number,
            due_on=row.due_on,
            overdue_days=(today - row.due_on).days,
            member_number=row.member_number,
            name=row.name,
            phone=row.phone,
            message_opt_out=row.message_opt_out,
        )
        for row in await session.execute(query)
    ]


def fill_message(body: str, loan: OverdueLoan, library_name: str) -> str:
    """양식의 자리표시를 이 대출의 값으로 채운다. 회원 이름은 여기서만 문장에 들어간다."""
    return tpl.fill(
        body,
        {
            tpl.NAME: loan.name,
            tpl.TITLE: loan.title,
            tpl.DUE_DATE: loan.due_on.isoformat(),
            tpl.OVERDUE_DAYS: str(loan.overdue_days),
            tpl.LIBRARY: library_name,
        },
    )


async def notice_list(session: AsyncSession, library_id: int, sender_name: str) -> NoticeList:
    """지금의 연체 대출마다 쓰는 양식으로 채운 문안. 양식은 늘 있다. 저장하지 않는다.

    줄마다 지금 연체 문자를 보낸다면 빠지는 까닭과 그 발송기로 보낸 마지막 문자를 함께 준다.
    """
    library = await _library(session, library_id)
    body = current_body(library)
    today = clock.today()
    loans = await overdue_loans(session, library_id, today)
    last = await last_messages(session, library_id, sender_name)
    return NoticeList(
        today=today,
        is_default=library.overdue_notice_body is None,
        total=len(loans),
        lines=[
            NoticeLine(
                member_number=loan.member_number,
                name=loan.name,
                phone=loan.phone,
                title=loan.title,
                accession_number=loan.accession_number,
                due_on=loan.due_on,
                overdue_days=loan.overdue_days,
                message=fill_message(body, loan, library.name),
                exclusion=exclusion_of(
                    opted_out=loan.message_opt_out,
                    phone=loan.phone,
                    last=last.get(loan.loan_id),
                    today=today,
                ),
                last_message=(
                    LastMessageRead(sent_on=sent.on, status=sent.status)
                    if (sent := last.get(loan.loan_id))
                    else None
                ),
            )
            for loan in loans
        ],
    )
