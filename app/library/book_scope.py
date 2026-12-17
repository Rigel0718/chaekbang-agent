"""한 턴의 책 범위 상태. 화면이 보낸 상태와 이번 문장으로 정하고, tool과 최종 검사가 읽는다.

| 보낸 상태 | 이번 문장 | 이 턴 |
| --- | --- | --- |
| 꺼짐 | 켜는 말 | 자동으로 켬 |
| 꺼짐 | 그 밖 | 꺼짐 |
| 자동으로 켜짐 | 끄는 말 | 끔 |
| 자동으로 켜짐 | 그 밖 | 켜짐 |
| 직접 켜짐 | 무엇이든 | 켜짐 |

상태는 서버에 저장하지 않는다. 앞 문장은 다시 보지 않고 화면이 보낸 상태가 이어 간다.
"""

from dataclasses import dataclass

from sqlalchemy import Select

from app.core.errors import InvalidRequestError
from app.library.hooks import BookScope, book_scope

SCOPE_TURN = "book_scope_turn"  # 대화가 tool과 최종 검사에 넘기는 실행 값의 이름
UNKNOWN_SCOPE = "알 수 없는 책 범위예요."


@dataclass
class ScopeTurn:
    scope: BookScope
    on: bool
    auto: bool  # 문장이나 LLM의 판단으로 켜짐
    hint: bool = False  # 범위를 켜 보라는 안내

    @classmethod
    def start(cls, scope: BookScope, *, on: bool, auto: bool, text: str) -> "ScopeTurn":
        judged = scope.judge(text)
        if not on:
            return cls(scope, on=judged is True, auto=judged is True)
        if auto and judged is False:
            return cls(scope, on=False, auto=False)
        return cls(scope, on=True, auto=auto)

    @property
    def name(self) -> str | None:
        """지금 상태: 켜졌으면 범위 이름, 아니면 None."""
        return self.scope.name if self.on else None

    @property
    def popular_group(self) -> str | None:
        """켜졌으면 범위가 정한 전국 인기 묶음. 꺼졌거나 정하지 않았으면 None(전체)."""
        return self.scope.popular_group if self.on else None

    def switch_on(self) -> None:
        if not self.on:
            self.on = self.auto = True

    def condition(self, library_id: int) -> Select:
        """지금 상태의 기관 도서 id 조건."""
        return self.scope.inside(library_id) if self.on else self.scope.outside(library_id)


def check_scope_name(name: str | None) -> None:
    """등록되지 않은 이름이면 InvalidRequestError(422)."""
    scope = book_scope()
    if name is not None and (scope is None or scope.name != name):
        raise InvalidRequestError(UNKNOWN_SCOPE)


def condition_for(library_id: int, name: str | None) -> Select | None:
    """대화 밖(주제로 찾기 REST)의 조건. 등록된 범위가 없으면 좁히지 않는다."""
    check_scope_name(name)
    scope = book_scope()
    if scope is None:
        return None
    return scope.inside(library_id) if name == scope.name else scope.outside(library_id)
