"""운영 에이전트 프로필. 답 구조, 프롬프트, 프로필 하나.

관리 담당자의 도서·대출 질문에 정해진 분석 tool(`analytics_tools.py`)의 결과로 답하고, 맞는 tool이
없는 집계(회원 집계, 요일별 대출 등)만 분석 SQL(`sql_tools.py`, 검사·실행은 `sql_analytics/`)로
센다. 주제 큐레이션을 요청하면 소장 도서 검색(AI 사서와 같은 tool)으로 찾은 책으로 초안을 만들어
승인 대기로 올린다(`curation_tools.py`). 연체 목록을 본다(`overdue_tools.py`). 연체 안내 양식은
쓰지 않고 [도서관 안내] 탭을 안내한다(기본 양식이 있어 승인할 일이 없다). 구매 후보(희망도서·
인기·분야 숫자)를 보고 그 후보의 ISBN으로 보충 구매 요청서 초안을 승인 대기로 올린다
(`purchase_tools.py`). 금액은 LLM이 보지 않는다(관리 화면에서 정가로 계산하고 승인 때 기록).
사본의 분실·훼손·제적은 제안만 한다(`action_tools.py`). 관리자가 대화의 [확인]을 누르면 작업
요청 REST가 실행한다.
연체 문자는 승인 대기 묶음만 만든다. 관리자가 [승인]하면 연체 문자 REST가 보낸다.
회원 값은 LLM에 가지 않는다. 승인·게시·확정 tool, 작업 요청을 확인·취소하는 tool, 문자를 보내는
tool은 없다.
숫자는 tool이 내고, LLM은 분석·기간·축을 고르고 결과를 옮겨 말한다. 정해진 분석과 분석 SQL로 답할
수 없는 질문은 못 한다고 말하고 종류(`unsupported`)를 고른다. 종류는 실행 행에 남고(최종 답의
기록 필드), 질문 문장은 남지 않는다.

조립은 `app/main.py`가 한다. 기관 개별 기능은 `AdminExtension`으로 분석 축, tool, 프롬프트 문구를
넘기고, 이 모듈은 기능을 이름으로 부르지 않는다. 프롬프트에 날짜 같은 실행마다 바뀌는 값을
넣지 않는다. 모든 기관이 분석 tool 넷과 연체 목록 tool을 받는다(`remove-loan-mode`).

최종 검사는 없다. 답의 숫자가 tool 결과에 있는지는 평가(`evals/admin_agent`)로 먼저 잰다(design
`add-admin-agent` 결정 11).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from pydantic import Field

from app.agent.profile import Profile
from app.agent.tools import AnswerTool, Tool, ToolInput
from app.library.action_tools import PROPOSE_HOLDING_STATUS
from app.library.analytics.axes import AnalysisAxis
from app.library.analytics_tools import analytics_tools
from app.library.curation_tools import DRAFT_CURATION
from app.library.overdue_tools import LIST_OVERDUE_LOANS, PREPARE_OVERDUE_MESSAGES
from app.library.purchase_tools import DRAFT_PURCHASE_REQUEST, LIST_PURCHASE_CANDIDATES
from app.library.sql_tools import RUN_ANALYTICS_QUERY_TOOL
from app.library.tools import SEARCH_COLLECTION

PROFILE_NAME = "admin"
# v6: 화면 말, 승인 대기 안내 한 번, 표가 있는 답의 숫자·단위, 큐레이션 시리즈·소개
# (polish-agent-prompts)
# v7: 연체 안내 양식 초안 tool을 빼고 연체 안내문 요청은 [도서관 안내] 탭으로 안내
# (simplify-overdue-notice-template)
# v8: 사본 상태 제안(분실·훼손·제적)과 [확인], 승인은 답 아래 [승인]이나 [승인 목록]
# v9: 큐레이션은 딱 3권이어도 만든다, "지워 줘"는 제적 제안이 아니다
# (add-admin-action-confirm)
# v10: 연체 문자 묶음(prepare_overdue_messages)과 답 아래 [승인] (add-overdue-message-send)
# v11: 기간 네 모양(최근 N 단위, 작년 9월, 시작과 끝), 분야 낱말과 topic_count 구분, 이어지는 분야
# 질문, ISBN 직접 입력 안내 뺌 (improve-admin-analytics)
# v12: 분석 SQL(run_analytics_query)과 view 목록, 정해진 분석 먼저, 회원은 집계만, 가장 많이 빌린
# 회원은 patron_info, 요일은 SQL로(time_of_day는 시간대만) (add-admin-sql-analytics)
# v13: "장서"를 "소장 도서"·"소장 권수"로 바꿔 씀. 규칙은 그대로다
# v14: "서명"을 "도서명"으로 바꿔 씀(프롬프트, tool 설명). 규칙은 그대로다
PROFILE_VERSION = "v14"
MESSAGE_LIMIT = 600

FALLBACK_MESSAGE = "지금은 분석 결과를 드리기 어려워요. 잠시 뒤에 다시 물어봐 주세요."


class Unsupported(StrEnum):
    """정해진 분석과 분석 SQL로 답할 수 없는 질문의 종류."""

    TOPIC_COUNT = "topic_count"  # 분야 낱말이 아닌 주제로 세기("공룡 책 몇 권")
    PATRON_INFO = "patron_info"  # 이용자·회원 개인에 대한 질문
    TIME_OF_DAY = "time_of_day"  # 시간대별 이용(요일별은 분석 SQL로 센다)
    OTHER_LIBRARY = "other_library"  # 다른 도서관과 비교
    NO_DATA = "no_data"  # 이 도서관에 그 데이터가 없음(입수일 등)
    OTHER = "other"


class AdminAnswer(ToolInput):
    message: str = Field(
        min_length=1, max_length=MESSAGE_LIMIT, description="담당자에게 하는 말. 600자 이내"
    )
    unsupported: Unsupported | None = Field(
        description=(
            "정해진 분석과 분석 SQL로 답할 수 없는 질문이면 그 종류. 분석 tool이나 분석 SQL의 "
            "숫자로 질문에 답했으면 null이다(분야로 센 답은 topic_count가 아니다)"
        )
    )


ANSWER_TOOL = AnswerTool(
    "submit_answer",
    "담당자에게 보낼 최종 답. 다른 tool과 함께 부르지 않는다.",
    AdminAnswer,
    record_fields=("unsupported",),
)

FALLBACK_ANSWER = AdminAnswer(message=FALLBACK_MESSAGE, unsupported=None)


@dataclass(frozen=True)
class AdminExtension:
    """기관 개별 기능이 운영 에이전트에 끼우는 값."""

    axes: tuple[AnalysisAxis, ...] = ()
    tools: tuple[Tool, ...] = ()
    prompt_note: str | None = None


# 내용이 모두 LLM에 간다. 고치면 PROFILE_VERSION을 올린다
BASE_PROMPT = (Path(__file__).parent / "prompts" / "admin.md").read_text(encoding="utf-8")


def system_prompt(notes: Sequence[str] = ()) -> str:
    parts = [BASE_PROMPT, *notes]
    return "\n".join(part.rstrip("\n") + "\n" for part in parts)


def build_admin_profile(extensions: Sequence[AdminExtension] = ()) -> Profile:
    """운영 에이전트 프로필. 서버와 평가가 이 함수를 부른다."""
    axes = tuple(axis for e in extensions for axis in e.axes)
    feature_tools = tuple(t for e in extensions for t in e.tools)
    notes = [e.prompt_note for e in extensions if e.prompt_note]
    return Profile(
        name=PROFILE_NAME,
        version=PROFILE_VERSION,
        system_prompt=system_prompt(notes),
        tools=(
            *analytics_tools(axes),
            SEARCH_COLLECTION,
            *feature_tools,
            DRAFT_CURATION,
            LIST_OVERDUE_LOANS,
            LIST_PURCHASE_CANDIDATES,
            DRAFT_PURCHASE_REQUEST,
            PROPOSE_HOLDING_STATUS,
            PREPARE_OVERDUE_MESSAGES,
            RUN_ANALYTICS_QUERY_TOOL,
        ),
        answer_tool=ANSWER_TOOL,
        fallback_answer=FALLBACK_ANSWER,
    )
