"""연체 안내 service: 연체 안내 양식(기관마다 하나, 비면 기본 양식), 연체 줄, 연체 안내 목록.

관리 REST(`api/overdue_notices.py`)와 운영 에이전트의 연체 목록 tool(`overdue_tools.py`)이 이
함수들을 부른다. 양식은 `libraries.overdue_notice_body` 칸 하나이고 승인·이력이 없다. 저장하면 다음
목록부터 바로 쓰이고, 지우면 코드의 기본 양식(`overdue_template.DEFAULT_BODY`)으로 돌아간다. 연체
안내 목록은 요청할 때마다 지금의 연체 대출과 쓰는 양식으로 계산하고 저장하지 않는다. 회원 값은 이
service 밖(LLM)으로 나가지 않는다: tool은 `OverdueLoan`에서 회원 칸을 빼고 쓴다.

외부 대출 기관은 이 시스템에 대출 기록이 없어 모든 함수가 409로 막는다.
"""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.central.models import Book
from app.core import clock
from app.core.errors import ConflictError, InvalidRequestError
from app.library import overdue_template as tpl
from app.library.models.catalog import Holding, LibraryBook
from app.library.models.circulation import Loan, Member
from app.library.models.library import Library, LoanMode
from app.library.privacy import mask_personal
from app.library.schemas.overdue_notice import NoticeLine, NoticeList, TemplateRead, TemplateWrite

EXTERNAL_LOANS = "이 도서관의 대출은 기존 대출 프로그램에서 관리해서 연체 안내를 만들 수 없어요."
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


async def _library(session: AsyncSession, library_id: int) -> Library:
    """대출을 이 시스템에서 하는 기관만 통과시킨다. 외부 대출 기관은 409."""
    library = await session.get(Library, library_id)
    assert library is not None
    if library.loan_mode == LoanMode.EXTERNAL:
        raise ConflictError(EXTERNAL_LOANS)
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
    session: AsyncSession, library_id: int, today: date | None = None
) -> list[OverdueLoan]:
    """연체 대출을 회원번호, 반납 예정일, 대출 id 순으로 돌려준다(`services/loans.py`와 같은 조건).

    서명은 공식 서지를 먼저 쓴다. 미반납 대출은 저장 계층이 회원을 요구하므로 회원은 늘 있다.
    """
    await _library(session, library_id)
    today = today or clock.today()
    rows = await session.execute(
        select(
            Loan.id,
            Loan.due_on,
            Holding.accession_number,
            LibraryBook.title.label("own_title"),
            Book.title.label("official_title"),
            Member.member_number,
            Member.name,
            Member.phone,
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
        )
        for row in rows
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


async def notice_list(session: AsyncSession, library_id: int) -> NoticeList:
    """지금의 연체 대출마다 쓰는 양식으로 채운 문안. 양식은 늘 있다. 저장하지 않는다."""
    library = await _library(session, library_id)
    body = current_body(library)
    today = clock.today()
    loans = await overdue_loans(session, library_id, today)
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
            )
            for loan in loans
        ],
    )
