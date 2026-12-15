"""[platform/bench-collection] 정보나루 도서관 목록·소장 도서 조회의 호출과 응답 해석."""

import json
import logging

import httpx
import pytest

from app.central.external.data4library.client import library_items, library_list
from app.central.external.data4library.parsing import item_call_numbers, parse_book
from app.central.external.http import SourceStopped, StopReason
from tests.helpers import make_isbn
from tests.source_helpers import (
    TEST_D4L_KEY,
    d4l_call_number,
    d4l_error,
    d4l_item,
    d4l_item_page,
    d4l_library,
    d4l_library_page,
    make_d4l_client,
)


def _client(response):  # noqa: ANN001, ANN202
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if isinstance(response, Exception):
            raise response
        return response

    return make_d4l_client(handler), requests


async def test_library_list_request_and_values() -> None:
    """[platform/bench-collection] 공개 도서관 목록 받기 (코드·이름·소장 권수와 요청 파라미터)"""
    client, requests = _client(
        d4l_library_page([d4l_library("111", "가 도서관", "51941"), d4l_library("222")], total=1632)
    )
    page = await library_list(client, 2, 500)
    assert page.total == 1632
    assert [(row.code, row.name, row.book_count) for row in page.libraries] == [
        ("111", "가 도서관", 51941),
        ("222", "도서관 222", 1200),
    ]
    (request,) = requests
    assert request.url.path.endswith("/libSrch")
    assert request.url.params["pageNo"] == "2"
    assert request.url.params["pageSize"] == "500"
    assert request.url.params["format"] == "json"


@pytest.mark.parametrize("count", ["", "  ", None, "약 3만", "-5", "1,200"])
async def test_library_without_book_count(count) -> None:
    """[platform/bench-collection] 공개 도서관 목록 받기 / 소장 권수가 없는 도서관"""
    client, _ = _client(d4l_library_page([d4l_library("111", book_count=count)]))
    page = await library_list(client, 1)
    (row,) = page.libraries
    assert (row.code, row.book_count) == ("111", None)


async def test_library_without_code_is_dropped() -> None:
    """[platform/bench-collection] 공개 도서관 목록 받기 (코드나 이름이 없는 줄은 읽지 않음)"""
    client, _ = _client(
        d4l_library_page([d4l_library(""), d4l_library("111"), {"libCode": "9", "libName": " "}])
    )
    page = await library_list(client, 1)
    assert [row.code for row in page.libraries] == ["111"]


async def test_item_is_one_title_with_call_numbers() -> None:
    """[platform/bench-collection] 도서를 도서관마다 통째로 받기 (한 줄이 책 한 종, 청구기호들)"""
    isbn = make_isbn(9001)
    numbers = [
        d4l_call_number("권74ㄱ"),
        d4l_call_number("권74ㄱ", copy_code="c.2"),
        d4l_call_number("권74ㄱ", separate_shelf_code="아", copy_code="c.3"),
    ]
    client, requests = _client(d4l_item_page([d4l_item(isbn, numbers)], total=1200))
    page = await library_items(client, "141321", 3, 500)
    assert page.total == 1200
    (item,) = page.items
    assert item["isbn13"] == isbn
    assert item_call_numbers(item) == ["813 권74ㄱ", "813 권74ㄱ c.2", "아 813 권74ㄱ c.3"]
    record = parse_book(item)
    assert (record.isbn13, record.title, record.author) == (isbn, f"책 {isbn}", "권정생 지음")
    assert (record.kdc, record.addition_symbol) == ("813", "73810")
    assert record.published_date is None  # 연도만 온다. 날짜를 지어내지 않는다
    (request,) = requests
    assert request.url.path.endswith("/itemSrch")
    assert request.url.params["libCode"] == "141321"
    assert request.url.params["type"] == "ALL"
    assert request.url.params["pageNo"] == "3"
    assert request.url.params["pageSize"] == "500"


@pytest.mark.parametrize("numbers", [[], None, "", [{"callNumber": None}]])
async def test_item_without_call_numbers(numbers) -> None:
    """[platform/bench-collection] 도서를 도서관마다 통째로 받기 (빈 청구기호)"""
    item = d4l_item(make_isbn(9002), callNumbers=numbers)
    client, _ = _client(d4l_item_page([item]))
    page = await library_items(client, "1", 1)
    assert item_call_numbers(page.items[0]) == []


async def test_call_number_without_any_value() -> None:
    """[platform/bench-collection] 서비스와 같은 스키마로 싣기 (값이 없는 청구기호는 사본만 센다)"""
    blank = d4l_call_number("", shelf_loc_code="", shelf_loc_name="")
    item = d4l_item(make_isbn(9003), [blank], class_no="")
    client, _ = _client(d4l_item_page([item]))
    page = await library_items(client, "1", 1)
    assert item_call_numbers(page.items[0]) == [None]


async def test_cover_url_is_not_read() -> None:
    """[platform/bench-collection] 받은 파일에 남기지 않는 값 / 표지 주소 미저장 (해석 단계)"""
    client, _ = _client(d4l_item_page([d4l_item(make_isbn(9004))]))
    page = await library_items(client, "1", 1)
    text = json.dumps(page.items, ensure_ascii=False)
    assert "bookImageURL" not in text
    assert "image.example" not in text


async def test_single_object_shapes() -> None:
    """[platform/bench-collection] 도서를 도서관마다 통째로 받기 (목록이 한 건 객체로 오는 꼴)"""
    isbn = make_isbn(9005)
    item = d4l_item(isbn, callNumbers={"callNumber": d4l_call_number("김12ㅅ")})
    body = {"response": {"numFound": "1", "docs": {"doc": item}}}
    client, _ = _client(httpx.Response(200, json=body))
    page = await library_items(client, "1", 1)
    assert page.total == 1
    assert item_call_numbers(page.items[0]) == ["813 김12ㅅ"]


@pytest.mark.parametrize("call", [library_list, library_items])
async def test_empty_body_is_upstream_failure(call) -> None:
    """[platform/bench-collection] 도서를 도서관마다 통째로 받기 (빈 본문은 외부 장애)"""
    client, _ = _client(httpx.Response(200, content=b""))
    with pytest.raises(SourceStopped) as caught:
        await (call(client, 1) if call is library_list else call(client, "1", 1))
    assert caught.value.reason is StopReason.UPSTREAM_UNAVAILABLE


@pytest.mark.parametrize(
    "message",
    [
        "일일 호출 한도를 초과하였습니다.",
        # 등록하지 않은 IP가 하루 500건에 닿았을 때의 실제 문구(확인 2026-12-08)
        "1일 500건 이상 요청 시 IP 등록이 필요합니다. 등록 된 IP를 확인하시기 바랍니다.",
    ],
)
async def test_limit_error_stops(message: str) -> None:
    """[platform/bench-collection] 공개 도서관 목록 받기 / 중간에 외부 장애 (한도 초과 구분)"""
    client, _ = _client(d4l_error(message))
    with pytest.raises(SourceStopped) as caught:
        await library_items(client, "1", 1)
    assert caught.value.reason is StopReason.RATE_LIMITED


@pytest.mark.parametrize("call", [library_list, library_items])
async def test_key_is_not_exposed(call, caplog, capsys) -> None:
    """[platform/bench-collection] 받은 파일에 남기지 않는 값 / 인증키 미노출"""
    caplog.set_level(logging.DEBUG)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["authKey"] == TEST_D4L_KEY
        raise httpx.ConnectError(f"연결 실패: {request.url}", request=request)

    client = make_d4l_client(handler)
    with pytest.raises(SourceStopped) as caught:
        await (call(client, 1) if call is library_list else call(client, "1", 1))
    error = caught.value
    assert error.__cause__ is None and error.__suppress_context__
    shown = f"{error} {error!r} {error.args} {caplog.text}" + "".join(capsys.readouterr())
    assert TEST_D4L_KEY not in shown
