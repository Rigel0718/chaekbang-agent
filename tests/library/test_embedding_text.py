"""[catalog/book-embeddings] 임베딩 텍스트 구성. DB 없이 모델 객체만으로 확인한다."""

from app.central.embedding_text import official_embedding_text
from app.central.models import Book
from app.core.embedding_text import TextKind, content_hash
from app.library.models.catalog import LibraryBook
from app.library.recommendation.embedding_text import library_embedding_text


def _own(**values) -> LibraryBook:
    return LibraryBook(**{"title": "기관 도서명", "author": "기관 저자", **values})


def test_official_values_first() -> None:
    """[catalog/book-embeddings] 임베딩 텍스트 구성 / 공식 값 먼저"""
    official = Book(
        title="공식 도서명",
        author="공식 저자",
        subtitle="부제",
        external_category="국내도서>어린이>과학",
        kdc="813.7",
        description="공룡을  좋아하는\n아이의 이야기",
    )
    _own(book=official, title="기관 도서명", description="기관 소개")
    text = official_embedding_text(official)
    assert text == "공식 도서명: 부제\n국내도서>어린이>과학 문학\n공룡을 좋아하는 아이의 이야기"
    assert "기관" not in text


def test_official_without_description_stays_official() -> None:
    """[catalog/book-embeddings] 공식 서지 벡터에 기관 값 없음 / 공식 서지에 없는 소개"""
    official = Book(title="공식 도서명", author="공식 저자", description=None)
    _own(book=official, description="기관 소개")
    assert official_embedding_text(official) == "공식 도서명"


def test_blank_fields_are_skipped() -> None:
    """[catalog/book-embeddings] 임베딩 텍스트 구성 / 빈 값 건너뛰기"""
    assert library_embedding_text(_own(description="  ", kdc=None)) == "기관 도서명"
    assert official_embedding_text(Book(title="공식 도서명", author="공식 저자")) == "공식 도서명"


def test_author_is_left_out() -> None:
    """[catalog/book-embeddings] 임베딩 텍스트 구성 / 저자 미포함"""
    official = Book(
        title="별을 세는 밤",
        author="칼 멜링 글/브라이트 스타 그림",
        external_category="국내도서>유아",
        description="밤하늘 이야기",
    )
    own = _own(isbn=None, author="칼 멜링 글/브라이트 스타 그림", description="밤하늘 이야기")
    for text in (official_embedding_text(official), library_embedding_text(own)):
        assert "멜링" not in text
        assert "브라이트" not in text
        assert "그림" not in text


def test_book_without_isbn_uses_own_values() -> None:
    """[catalog/book-embeddings] 임베딩 텍스트 구성 / ISBN 없는 책"""
    text = library_embedding_text(_own(isbn=None, kdc="490", description="동물 도감"))
    assert text == "기관 도서명\n자연과학\n동물 도감"


def test_linked_book_with_library_description() -> None:
    """[catalog/book-embeddings] 임베딩 텍스트 구성 / 연결됐고 기관 소개가 있는 책"""
    official = Book(
        title="공식 도서명",
        author="공식 저자",
        subtitle="부제",
        external_category="국내도서>어린이",
        kdc="813.7",
        description="공식 소개",
    )
    text = library_embedding_text(_own(book=official, kdc="490", description="고친 소개"))
    assert text == "공식 도서명: 부제\n국내도서>어린이 문학\n고친 소개"


def test_unlinked_text_hash_is_fixed() -> None:
    """[catalog/book-embeddings] 임베딩 텍스트 구성 (연결되지 않은 책의 글과 해시는 그대로다)

    달라지면 저장된 벡터를 모두 다시 만들어야 하고 `TEXT_VERSION`을 올려야 한다.
    """
    # 고정 해시를 만든 글이라 예시 제목을 바꾸지 않는다
    own = _own(isbn=None, title="기관 서명", kdc="490", description="동물 도감")
    text = library_embedding_text(own)
    assert content_hash(text) == "2258a4ff91e2deb8c9cfbbb2c7f389fa14526955d0d538beacc71fb4bef29108"


def test_same_values_same_text() -> None:
    """[catalog/book-embeddings] 임베딩 텍스트 구성 / 같은 값 같은 텍스트"""
    assert library_embedding_text(_own(description="소개")) == library_embedding_text(
        _own(description="소개")
    )


def test_both_layers_use_the_same_rule() -> None:
    """[catalog/book-embeddings] 임베딩 텍스트 구성 / 두 층의 같은 조립 규칙"""
    official = Book(title="같은 도서명", author="같은 저자", kdc="911", description="같은 소개")
    own = _own(
        isbn=None, title="같은 도서명", author="같은 저자", kdc="911", description="같은 소개"
    )
    assert official_embedding_text(official) == library_embedding_text(own)
    assert official_embedding_text(official) == "같은 도서명\n역사\n같은 소개"


def test_official_author_text_has_no_library_author() -> None:
    """[catalog/book-embeddings] 비교용 텍스트 종류 / 공식 서지 텍스트에 기관 저자 없음"""
    official = Book(title="공식 도서명", author="공식 저자", description="소개")
    _own(book=official, author="기관 저자")
    text = official_embedding_text(official, TextKind.WITH_AUTHOR)
    assert text == "공식 도서명\n공식 저자\n소개"


def test_both_layers_use_the_same_kind_rule() -> None:
    """[catalog/book-embeddings] 비교용 텍스트 종류 / 두 층의 같은 종류 규칙"""
    official = Book(title="같은 도서명", author="같은 저자", kdc="911", description="같은 소개")
    own = _own(
        isbn=None, title="같은 도서명", author="같은 저자", kdc="911", description="같은 소개"
    )
    for kind in TextKind:
        assert official_embedding_text(official, kind) == library_embedding_text(own, kind)
    assert official_embedding_text(official, TextKind.WITH_AUTHOR) == (
        "같은 도서명\n같은 저자\n역사\n같은 소개"
    )
    assert official_embedding_text(official, TextKind.TITLE) == "같은 도서명"
    assert official_embedding_text(official, TextKind.CATEGORY) == "역사"
