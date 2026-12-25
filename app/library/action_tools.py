"""작업 tool: 운영 에이전트의 `propose_holding_status`(제안만).

작업 요청 service(`services/admin_actions.py`)로 사본 상태 작업을 제안한다. 사본은 바꾸지 않고,
관리자가 대화의 [확인]을 누르면 REST가 실행한다. 확인·취소 tool은 없다. 기관은 실행기가 정한다.
결과에는 회원 값이 없고(작업 요청에 회원 칸이 없다), 실행 기록에는 등록번호와 바꿀 상태만 남는다.
"""

from typing import Any, Literal

from pydantic import Field

from app.agent.tools import Tool, ToolContext, ToolInput
from app.library.models.catalog import HoldingStatus
from app.library.schemas.admin_results import ActionLink
from app.library.services import admin_actions as svc

NOTE = "아직 바뀌지 않았다. 관리자가 [확인]을 눌러야 실행된다. 너는 확인할 수 없다."


class ProposeHoldingStatusInput(ToolInput):
    accession_number: str = Field(
        min_length=1, max_length=50, description="담당자가 말한 등록번호 그대로"
    )
    status: Literal["lost", "damaged", "withdrawn"] = Field(
        description="바꿀 상태: 분실(lost), 훼손(damaged), 제적(withdrawn)"
    )


async def _propose(ctx: ToolContext, data: ProposeHoldingStatusInput) -> dict[str, Any]:
    action = await svc.propose_holding_status(
        ctx.session, ctx.library_id, data.accession_number, HoldingStatus(data.status)
    )
    return {
        "action_id": action.id,
        "title": action.title,
        "accession_number": action.accession_number,
        "current_status": action.expected_status.value,
        "target_status": action.target_status.value,
        "closes_loan": action.closes_loan,
        "expires_at": action.expires_at.isoformat(),
        "note": NOTE,
    }


def present_action(data: ProposeHoldingStatusInput, output: dict[str, Any]) -> ActionLink:
    """화면용: 작업의 종류와 id만. 도서명·상태·안내 문구는 싣지 않는다."""
    return ActionLink(action="holding_status", id=output["action_id"])


PROPOSE_HOLDING_STATUS = Tool(
    "propose_holding_status",
    "사본 하나의 상태를 분실·훼손·제적으로 바꾸자고 제안한다. 바로 바뀌지 않고, 관리자가 답 아래 "
    "[확인]을 눌러야 바뀐다. 대출 중인 책을 분실로 제안하면 확인 때 반납 처리도 함께 된다. "
    "대출 중인 책의 훼손·제적은 제안할 수 없다(먼저 반납).",
    ProposeHoldingStatusInput,
    _propose,
    "처리 요청을 만들고 있어요",
    record_fields=("accession_number", "status"),
    present=present_action,
)
