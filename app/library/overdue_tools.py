"""연체 tool: 운영 에이전트의 `list_overdue_loans`(조회).

연체 안내 REST와 같은 service(`services/overdue_notices.py`)를 부른다. 기관은 실행기가 정한다.
회원 값(이름, 회원번호, 전화번호)은 LLM에 보내지 않는다: 결과 모델(`OverdueLoanList`)의 필드만
내고 입력을 실행 기록에 남기지 않는다. 연체 안내 양식을 쓰는 tool은 없다(양식은 관리자 화면의
[도서관 안내]에서 고친다).

외부 대출 기관 프로필에는 이 tool을 넣지 않는다. service도 409로 막는다.
"""

from typing import Any

from pydantic import ConfigDict

from app.agent.tools import Tool, ToolContext, ToolInput
from app.library.schemas.overdue_notice import OverdueLoanItem, OverdueLoanList
from app.library.services import overdue_notices as svc

LIST_LIMIT = 20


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
    "지금 연체 중인 대출(반납 예정일이 지났고 반납하지 않음)을 본다. 책마다 서명, 등록번호, 반납 "
    f"예정일, 연체 일수가 있고 {LIST_LIMIT}건까지다. 누가 빌렸는지는 알려 주지 않는다. "
    "입력이 없다.",
    NoInput,
    _list,
    "연체 목록을 보고 있어요",
)
