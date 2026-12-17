"""어린이 책 범위: 이용자 화면의 [어린이 책] 토글. `app/main.py`와 평가가 등록한다.

문장 판단은 `rules.classify_request`(이번 문장만)이고, 어린이 tool을 쓰면 공통 코드가 켠다.
"""

from app.central.external.data4library.definitions import AGE_CHILDREN
from app.features.children.rules import classify_request
from app.features.children.service import children_book_ids
from app.library.hooks import BookScope

CHILDREN_SCOPE_NAME = "children"
# 전국 인기의 어린이 묶음. 순서만 주고, 어린이 책인지는 그 기관의 구분(`inside`)이 정한다
CHILDREN_POPULAR_GROUP = AGE_CHILDREN.key

ON_NOTE = (
    "[어린이 책 보기 켜짐] 이 턴은 어린이 요청이다. 두 어린이 tool로 찾고 그 결과의 책만 추천한다."
)
OFF_NOTE = "[어린이 책 보기 꺼짐] 이용자가 어른이 읽을 책을 찾는다. 어린이 tool을 쓰지 않는다."
HINT_NOTE = (
    "낱말이 맞는 책이 거의 없다. 결과 중 요청과 정말 맞는 책만 추천하고, 없으면 recommendations를 "
    "비우고 맞는 책이 없다는 말까지만 한다. 희망도서는 말하지 않고 어린이 tool도 부르지 않는다. "
    "화면이 답 아래에 어린이 책에서 찾는 버튼을 붙인다."
)

CHILDREN_SCOPE = BookScope(
    name=CHILDREN_SCOPE_NAME,
    inside=children_book_ids,
    judge=classify_request,
    on_note=ON_NOTE,
    off_note=OFF_NOTE,
    hint_note=HINT_NOTE,
    popular_group=CHILDREN_POPULAR_GROUP,
)
