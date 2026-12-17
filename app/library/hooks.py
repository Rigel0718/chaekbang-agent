"""기관 개별 기능의 접점. 공통 코드는 기능을 이름으로 부르지 않고 사건만 알린다.

기능은 app/main.py에서 등록한다. 등록된 기능이 없어도 공통은 그대로 동작한다.
운영자 실행의 연결은 기관의 요청이 아니므로 알리지 않는다.

관련 책 범위 제공자(`RelatedScope`)는 사건이 아니라 조건을 돌려준다. 기준 책(들)을 받아 결과를 좁힐
기관 도서 id 조건을 주거나 None을 준다. 공통 코드는 조건의 뜻을 모르고, 부르는 쪽이 조건을 넘기지
않았을 때만 건다.

책 범위(`BookScope`)는 AI 사서와 주제로 찾기에서 이용자가 켜고 끄는 범위 하나다. 켜지면 범위 안의
책만, 꺼지면 범위 밖의 책만 낸다. 공통 코드는 이름·조건·문장 판단·안내 문구·전국 인기 묶음을
받아 쓰고 뜻을 모른다.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.library.models.catalog import LibraryBook


class LibraryBookHook(Protocol):
    async def official_changed(self, session: AsyncSession, library_book: LibraryBook) -> None:
        """기관의 요청으로 공식 서지 연결이 정해졌다. 기관 도서는 저장돼 있다."""
        ...

    async def row_applied(
        self, session: AsyncSession, library_book: LibraryBook, row: dict[str, Any]
    ) -> None:
        """등록 후보의 행을 등록했다. 행에는 입력한 값(파일에서 인식한 값)이 들어 있다."""
        ...


_hooks: list[LibraryBookHook] = []


def register_hook(hook: LibraryBookHook) -> None:
    _hooks.append(hook)


async def notify_official_changed(session: AsyncSession, library_book: LibraryBook) -> None:
    for hook in _hooks:
        await hook.official_changed(session, library_book)


async def notify_row_applied(
    session: AsyncSession, library_book: LibraryBook, row: dict[str, Any]
) -> None:
    for hook in _hooks:
        await hook.row_applied(session, library_book, row)


class RelatedScope(Protocol):
    async def __call__(
        self, session: AsyncSession, library_id: int, base_ids: Sequence[int]
    ) -> Select | None:
        """기준 책(최근 기록이면 기록 책들)에 따라 관련 책 결과를 좁힐 기관 도서 id 조건."""
        ...


_related_scopes: list[RelatedScope] = []


def register_related_scope(scope: RelatedScope) -> None:
    """같은 제공자를 두 번 등록해도 한 번만 건다(서버와 평가 진입점이 함께 import될 때)."""
    if scope not in _related_scopes:
        _related_scopes.append(scope)


async def related_scope_conditions(
    session: AsyncSession, library_id: int, base_ids: Sequence[int]
) -> list[Select]:
    """등록된 제공자가 준 조건. 조건을 주지 않은 제공자는 빠진다."""
    conditions = []
    for scope in _related_scopes:
        condition = await scope(session, library_id, base_ids)
        if condition is not None:
            conditions.append(condition)
    return conditions


def books_outside(library_id: int, inside: Select) -> Select:
    """그 기관의 기관 도서 중 `inside`에 없는 것의 id."""
    return select(LibraryBook.id).where(
        LibraryBook.library_id == library_id, LibraryBook.id.not_in(inside)
    )


@dataclass(frozen=True)
class BookScope:
    name: str  # 요청과 사건에 쓰는 이름
    inside: Callable[[int], Select]  # 기관 id -> 범위 안의 기관 도서 id
    judge: Callable[[str], bool | None]  # 이용자 문장: True 켬, False 끔, None 그대로
    on_note: str  # 켜진 턴에 LLM에 주는 안내
    off_note: str  # 문장 때문에 꺼진 턴에 LLM에 주는 안내
    hint_note: str  # 범위를 켜 보라는 안내가 나가는 검색 결과의 표시
    popular_group: str | None = None  # 켜졌을 때 쓸 전국 인기 묶음의 이름. 없으면 전체

    def outside(self, library_id: int) -> Select:
        return books_outside(library_id, self.inside(library_id))


_book_scope: BookScope | None = None


def register_book_scope(scope: BookScope) -> None:
    """하나만 등록한다. 같은 것을 다시 등록하는 것은 괜찮다."""
    global _book_scope
    if _book_scope is not None and _book_scope != scope:
        raise ValueError(f"책 범위는 하나만 등록할 수 있다: {_book_scope.name}, {scope.name}")
    _book_scope = scope


def book_scope() -> BookScope | None:
    return _book_scope
