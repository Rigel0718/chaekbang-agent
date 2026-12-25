"""기관 도서 벡터의 텍스트. 공식 서지에 연결되지 않은 책과 기관 소개가 있는 책에 쓴다.

표시 값(`LibraryBook.shown`)을 쓴다. 연결되지 않은 책은 기관 값이 곧 표시 값이고, 연결된 책은 공식
서지의 도서명·부제·분류에 기관 소개가 붙는다. 나머지 연결된 책은 공식 서지 벡터를 쓴다
(`app/central/embedding_text.py`). 조립 규칙은 `app/core/embedding_text.py` 한 곳에 있다.
"""

from app.core.embedding_text import TextKind, compose
from app.core.kdc import kdc_class_name
from app.library.models.catalog import LibraryBook


def library_embedding_text(book: LibraryBook, kind: TextKind = TextKind.FULL) -> str:
    official = book.book  # 부제와 외부 분류 원문은 공식 서지에만 있다
    return compose(
        kind,
        title=book.shown("title"),
        subtitle=official.subtitle if official else None,
        categories=[
            official.external_category if official else None,
            kdc_class_name(book.shown("kdc")),
        ],
        description=book.shown("description"),
        author=book.shown("author"),
    )
