"""어린이 기능이 AI 사서에 끼우는 값: 어린이 도서 검색·관련 책 tool, 어린이 검사, 프롬프트 문구.

`app/main.py`가 `children_extension()`을 AI 사서 프로필 조립에 넘긴다. 기능을 빼면 함께 빠진다.
"""

from pathlib import Path

from app.features.children.checks import (
    CHILDREN_RELATED_TOOL_NAME,
    CHILDREN_TOOL_NAME,
    ChildrenCheck,
)
from app.features.children.scope import CHILDREN_POPULAR_GROUP
from app.features.children.service import children_book_ids
from app.library.librarian import LibrarianExtension
from app.library.tools import related_tool, search_tool

SEARCH_CHILDREN_BOOKS = search_tool(
    CHILDREN_TOOL_NAME,
    "이 도서관에서 어린이 도서(영유아·초등)로 분류된 소장 도서만 찾는다. 찾는 방식은 "
    "search_collection과 같다. 어린이 요청에만 쓴다.",
    "어린이 도서를 찾고 있어요",
    within=children_book_ids,
)

FIND_RELATED_CHILDREN_BOOKS = related_tool(
    CHILDREN_RELATED_TOOL_NAME,
    "이 도서관에서 어린이 도서로 분류된 소장 도서 중 관련 책만 찾는다. 입력과 방식은 "
    "find_related_books와 같다. 어린이 요청에만 쓴다.",
    "어린이 도서 중 비슷한 책을 찾고 있어요",
    within=children_book_ids,
    popular_group=CHILDREN_POPULAR_GROUP,
)

PROMPT_NOTE = (Path(__file__).parent / "prompts" / "librarian.md").read_text(encoding="utf-8")


def children_extension() -> LibrarianExtension:
    return LibrarianExtension(
        tools=(SEARCH_CHILDREN_BOOKS, FIND_RELATED_CHILDREN_BOOKS),
        final_checks=(ChildrenCheck(),),
        prompt_note=PROMPT_NOTE,
    )
