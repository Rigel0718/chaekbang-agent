"""어린이 기능이 운영 에이전트에 끼우는 값: 어린이 분석 축, 어린이 도서 검색 tool, 프롬프트 문구.

분석 축은 운영 에이전트의 장서·대출 분석에 어린이·일반 구분을 더한다.

그 기관에서 어린이 도서로 구분된 책만 `children`에 배정하고, 구분이 없거나 확실하지 않은 책은
기본값 `general`로 센다(설계 원칙 4와 같은 방향). 결과의 `general`은 "어린이로 분류되지 않음"이다.
`general`로 저장된 행도 기본값과 같아 배정에서 뺀다.

어린이 도서 검색 tool은 AI 사서와 같은 tool이다(`tools.py`). 어린이 큐레이션은 그 결과의 책으로만
만들라고 프롬프트로 이른다. 초안의 책을 코드로 막지는 않는다(큐레이션은 승인 뒤에 게시된다).
"""

from sqlalchemy import Select, literal, select

from app.features.children.models import Audience
from app.features.children.service import children_book_ids
from app.features.children.tools import SEARCH_CHILDREN_BOOKS
from app.library.admin_agent import AdminExtension
from app.library.analytics.axes import AnalysisAxis

AXIS_NAME = "audience"


def _assign(library_id: int) -> Select:
    ids = children_book_ids(library_id).subquery()
    return select(ids.c.library_book_id, literal(Audience.CHILDREN.value).label("value"))


AUDIENCE_AXIS = AnalysisAxis(
    name=AXIS_NAME,
    description=(
        "어린이·일반 구분. children은 이 도서관에서 어린이 도서(영유아·초등)로 분류된 책, "
        "general은 어린이로 분류되지 않은 책(분류가 확실하지 않은 책 포함)"
    ),
    values=(Audience.CHILDREN.value, Audience.GENERAL.value),
    default=Audience.GENERAL.value,
    labels={
        Audience.CHILDREN.value: "어린이",
        Audience.GENERAL.value: "어린이로 분류되지 않음",
    },
    assign=_assign,
)


ADMIN_PROMPT_NOTE = """\
어린이 도서
- 아동, 어린이, 아이, 유아, 초등, 그림책, 동화 책을 물으면 audience=children으로 거르거나 묶는다. \
어른 책, 일반 책을 물으면 audience=general이다.
- children은 이 도서관에서 어린이 도서로 분류한 책이다. 답에 "이 도서관의 어린이 도서 분류 \
기준"임을 밝힌다. general은 어린이로 분류되지 않은 책이고, 분류가 확실하지 않은 책도 들어간다.
- "아동 과학책"은 audience=children과 fields=[자연과학]이다.
- 어린이 책 큐레이션("어린이 책으로 큐레이션 만들어 줘", "그림책 묶어 줘")은 search_collection \
대신 search_children_books로 찾는다. 주제가 있으면 그 핵심 낱말로, 없으면 낱말 없이 부른다. \
draft_curation에는 search_children_books 결과에 나온 책만 넣는다. 일반 도서를 넣지 않는다. \
어린이 도서가 딱 3권이어도 그 3권으로 초안을 만든다. 3권보다 적을 때만 초안을 만들지 말고 \
어린이 도서가 모자란다고 말한다.
"""


def admin_extension() -> AdminExtension:
    return AdminExtension(
        axes=(AUDIENCE_AXIS,), tools=(SEARCH_CHILDREN_BOOKS,), prompt_note=ADMIN_PROMPT_NOTE
    )
