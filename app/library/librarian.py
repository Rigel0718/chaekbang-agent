"""AI 사서 프로필. 답 구조, 프롬프트, 프로필 하나, 정리 규칙.

조립은 `app/main.py`가 한다. 기관 개별 기능은 `LibrarianExtension`으로 tool, 최종 검사, 프롬프트
문구를 넘기고, 이 모듈은 기능을 이름으로 부르지 않는다. 프롬프트에는 기관 이름 같은 값을 넣지 않아
실행 중에 바뀌지 않는다(프롬프트 캐시의 앞부분이 고정된다).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import Field

from app.agent.profile import FinalCheck, Profile, Violation
from app.agent.tools import AnswerTool, Tool, ToolInput
from app.library.curation_tools import GET_CURATIONS
from app.library.recommendation.checks import HoldingCheck
from app.library.tools import (
    FIND_BOOK,
    FIND_RELATED_BOOKS,
    GET_BOOK_DETAIL,
    GET_LIBRARY_GUIDE,
    SEARCH_COLLECTION,
)

PROFILE_NAME = "librarian"
# v4: 관련 책 tool, v5: 어린이 요청의 범위 문구(add-related-books),
# v6: 소장 도서 검색이 주제로 찾기, 검색 낱말·note 문구(add-topic-search-tool)
# v7: 큐레이션 tool(add-approval-flow)
# v8: 화면의 [대출·반납]·[희망도서 신청] 안내, tool은 그대로(add-librarian-actions)
# v9: 해요체·화면 말, 희망도서 안내 표시를 켠 답은 "없어요"까지만, 맞는 책이 여럿이면 2권 이상
# (polish-agent-prompts)
# v10: 책 범위 토글: 기능의 절, 핵심 낱말을 맨 앞에
# v11: 맞는 책은 5권까지 모두(평가만 하고 쓰지 않음)
# v12: 주제와 대상에 모두 맞는 책만, 그런 책이 4권 이상이면 4~5권(improve-librarian-picks)
# v13: "서명"을 "도서명"으로 바꿔 씀(프롬프트, tool 설명). 규칙은 그대로다
PROFILE_VERSION = "v13"
MESSAGE_LIMIT = 300
REASON_LIMIT = 120
MAX_RECOMMENDATIONS = 5

FALLBACK_MESSAGE = "지금은 답을 드리기 어려워요. 잠시 뒤에 다시 물어봐 주세요."
REPAIRED_MESSAGE = "요청에 맞는 책을 골랐어요. 아래 책을 확인해 보세요."


class Recommendation(ToolInput):
    library_book_id: int = Field(description="검색 결과의 library_book_id")
    reason: str = Field(max_length=REASON_LIMIT, description="이 책을 고른 이유. 120자 이내")


class LibrarianAnswer(ToolInput):
    message: str = Field(
        min_length=1, max_length=MESSAGE_LIMIT, description="이용자에게 하는 말. 300자 이내"
    )
    recommendations: list[Recommendation] = Field(
        max_length=MAX_RECOMMENDATIONS,
        description="추천할 소장 도서. 요청의 주제와 대상에 모두 맞는 책만 5권까지, 없으면 빈 목록",
    )
    suggest_book_request: bool = Field(
        description="맞는 소장 도서가 없어 희망도서 신청을 안내하면 true"
    )


ANSWER_TOOL = AnswerTool(
    "submit_answer",
    "이용자에게 보낼 최종 답. 검색한 소장 도서만 추천한다. 다른 tool과 함께 부르지 않는다.",
    LibrarianAnswer,
)

FALLBACK_ANSWER = LibrarianAnswer(
    message=FALLBACK_MESSAGE, recommendations=[], suggest_book_request=False
)


@dataclass(frozen=True)
class LibrarianExtension:
    """기관 개별 기능이 AI 사서에 끼우는 값."""

    tools: tuple[Tool, ...] = ()
    final_checks: tuple[FinalCheck, ...] = ()
    prompt_note: str | None = None


# 내용이 모두 LLM에 간다. 고치면 PROFILE_VERSION을 올린다
BASE_PROMPT = (Path(__file__).parent / "prompts" / "librarian.md").read_text(encoding="utf-8")


def system_prompt(notes: Sequence[str] = ()) -> str:
    parts = [BASE_PROMPT, *notes]
    return "\n".join(part.rstrip("\n") + "\n" for part in parts)


def repair(answer: LibrarianAnswer, violations: Sequence[Violation]) -> LibrarianAnswer | None:
    """위반한 책을 빼고 문장을 고정 문구로 바꾼다. LLM의 문장이 뺀 책을 말하고 있을 수 있어서다."""
    banned = {item for v in violations for item in v.items}
    kept = [r for r in answer.recommendations if r.library_book_id not in banned]
    if not kept:
        return None
    return LibrarianAnswer(
        message=REPAIRED_MESSAGE, recommendations=kept, suggest_book_request=False
    )


def build_librarian_profile(extensions: Sequence[LibrarianExtension] = ()) -> Profile:
    """AI 사서 프로필. 서버와 평가가 이 함수를 부른다."""
    tools = (
        SEARCH_COLLECTION,
        FIND_BOOK,
        FIND_RELATED_BOOKS,
        GET_BOOK_DETAIL,
        GET_LIBRARY_GUIDE,
        GET_CURATIONS,
        *(t for e in extensions for t in e.tools),
    )
    checks = (HoldingCheck(), *(c for e in extensions for c in e.final_checks))
    notes = [e.prompt_note for e in extensions if e.prompt_note]
    return Profile(
        name=PROFILE_NAME,
        version=PROFILE_VERSION,
        system_prompt=system_prompt(notes),
        tools=tools,
        answer_tool=ANSWER_TOOL,
        fallback_answer=FALLBACK_ANSWER,
        final_checks=checks,
        repair=repair,
    )
