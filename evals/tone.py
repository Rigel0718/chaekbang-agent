"""두 평가가 함께 쓰는 말투 판정. 코드로만 판정하고 LLM 채점은 없다.

- 해요체: 답에 "니다"로 끝나는 문장(뒤에 문장부호, 공백, 줄 끝, 문자열 끝)이 없다.
- 화면 말: 답에 부르는 쪽이 정한 금지 낱말이 없다(대화 평가는 "소장 도서").
"""

import re
from collections.abc import Sequence

FORMAL_END = "니다"
_FORMAL_END = re.compile(r"니다(?=[.!?…\s]|$)")


def haeyo_only(message: str) -> bool:
    """답에 "~니다"로 끝나는 문장이 없으면 참."""
    return not _FORMAL_END.search(message)


def tone_hits(message: str, banned: Sequence[str] = ()) -> list[str]:
    """걸린 표현 목록: 합쇼체 문장이 있으면 "니다", 그다음 답에 든 금지 낱말. 비면 말투가 맞다."""
    hits = [] if haeyo_only(message) else [FORMAL_END]
    return hits + [word for word in banned if word in message]
