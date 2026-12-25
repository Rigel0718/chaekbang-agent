"""연체 tool: 운영 에이전트의 `list_overdue_loans`(조회)와 `prepare_overdue_messages`(묶음 만들기).

REST와 같은 service(`services/overdue_notices.py`, `services/overdue_messages.py`)를 부른다.
기관은 실행기가 정한다. 묶음 tool은 승인 대기로 만들기만 하고 문자를 보내지 않는다. 승인하거나
보내는 tool은 없고, 입력이 없어 LLM이 회원을 가리킬 방법도 없다.
회원 값(이름, 회원번호, 전화번호)은 LLM에 보내지 않는다: 결과 모델(`OverdueLoanList`)의 필드만
내고 입력을 실행 기록에 남기지 않는다. 연체 안내 양식을 쓰는 tool은 없다(양식은 관리자 화면의
[도서관 안내]에서 고친다).
"""

from typing import Any

from pydantic import ConfigDict

from app.agent.tools import Tool, ToolContext, ToolInput
from app.library.messaging import current_sender
from app.library.schemas.admin_results import ActionLink
from app.library.schemas.overdue_notice import OverdueLoanItem, OverdueLoanList
from app.library.services import overdue_messages as messages_svc
from app.library.services import overdue_notices as svc

LIST_LIMIT = 20
NOTE = "아직 나가지 않았다. 관리자가 [승인]을 눌러야 나간다. 너는 승인할 수 없다."


class NoInput(ToolInput):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"required": []})


async def _list(ctx: ToolContext, data: NoInput) -> dict[str, Any]:
    loans = await svc.overdue_loans(ctx.session, ctx.library_id)
    shown = loans[:LIST_LIMIT]
    result = OverdueLoanList(
        total=len(loans),
        shown=len(shown),
        truncated=len(loans) > len(shown),
        items=[
            OverdueLoanItem(
                title=loan.title,
                accession_number=loan.accession_number,
                due_on=loan.due_on,
                overdue_days=loan.overdue_days,
            )
            for loan in shown
        ],
    )
    return result.model_dump(mode="json")


LIST_OVERDUE_LOANS = Tool(
    "list_overdue_loans",
    "지금 연체 중인 대출(반납 예정일이 지났고 반납하지 않음)을 본다. 책마다 도서명, 등록번호, 반납 "
    f"예정일, 연체 일수가 있고 {LIST_LIMIT}건까지다. 누가 빌렸는지는 알려 주지 않는다. "
    "입력이 없다.",
    NoInput,
    _list,
    "연체 목록을 보고 있어요",
)


async def _prepare(ctx: ToolContext, data: NoInput) -> dict[str, Any]:
    batch = await messages_svc.create_batch(ctx.session, ctx.library_id, current_sender())
    return {
        "batch_id": batch.id,
        "recipient_count": batch.recipient_count,
        "excluded": batch.excluded.model_dump(),
        "is_practice": batch.is_practice,
        "note": NOTE,
    }


def present_batch(data: NoInput, output: dict[str, Any]) -> ActionLink:
    """화면용: 작업의 종류와 묶음 id만. 건수·안내 문구는 싣지 않는다."""
    return ActionLink(action="overdue_messages", id=output["batch_id"])


PREPARE_OVERDUE_MESSAGES = Tool(
    "prepare_overdue_messages",
    "지금 연체 중인 대출 전체에 보낼 연체 문자를 한 묶음으로 준비한다. 바로 나가지 않고, 관리자가 "
    "답 아래 [승인]을 눌러야 나간다. 보낼 건수(recipient_count)와 빠진 건수(excluded: opted_out "
    "수신 거부, no_phone 번호 없음, not_mobile 휴대폰 번호 아님, recently_sent 최근에 보냄)를 "
    "돌려준다. 받을 사람을 고를 수 없다. 입력이 없다.",
    NoInput,
    _prepare,
    "연체 문자를 준비하고 있어요",
    present=present_batch,
)
