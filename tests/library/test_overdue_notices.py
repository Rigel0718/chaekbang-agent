"""[library/overdue-notices] 연체 안내 양식(기본·바꾸기·되돌리기), 연체 안내 목록, 기관 분리."""

from datetime import date, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.library.overdue_template import DEFAULT_BODY, check_body
from tests.conftest import Tenant
from tests.helpers import add_held_book, add_loan, add_member, fetch, insert

TODAY = date(2026, 11, 21)
BODY = "{이름}님, '{서명}'의 반납 예정일({반납예정일})이 {연체일수}일 지났어요. {도서관}"
DEFAULT = (
    "{이름}님, {도서관}에서 빌린 『{서명}』의 반납 예정일({반납예정일})이 {연체일수}일 지났어요. "
    "편하실 때 반납해 주세요."
)
URL = "/overdue-notice-template"


@pytest.fixture(autouse=True)
def _today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, "today", lambda: TODAY)


async def _save(client: AsyncClient, body: str = BODY) -> dict[str, Any]:
    response = await client.put(URL, json={"body": body})
    assert response.status_code == 200, response.text
    return response.json()


async def _overdue(
    session: AsyncSession,
    library_id: int,
    number: str,
    name: str,
    title: str,
    due_on: date,
    *,
    phone: str | None = None,
    accession: str | None = None,
) -> Any:
    book = await add_held_book(session, library_id, title=title)
    holding = await session.execute(
        text("SELECT * FROM holdings WHERE library_book_id = :id"), {"id": book["id"]}
    )
    holding_row = holding.mappings().one()
    if accession:
        await session.execute(
            text("UPDATE holdings SET accession_number = :a WHERE id = :id"),
            {"a": accession, "id": holding_row["id"]},
        )
        holding_row = await fetch(session, "holdings", holding_row["id"])
    existing = await session.execute(
        text("SELECT * FROM members WHERE library_id = :lib AND member_number = :n"),
        {"lib": library_id, "n": number},
    )
    member = existing.mappings().one_or_none()
    if member is None:
        member = await insert(
            session, "members", library_id=library_id, member_number=number, name=name, phone=phone
        )
    return await add_loan(
        session, holding_row, member, loaned_on=due_on - timedelta(days=14), due_on=due_on
    )


# --- 기본 양식 ---


async def test_default_template(admin_client: AsyncClient) -> None:
    """[library/overdue-notices] 기본 연체 안내 양식 / 저장한 양식이 없는 기관"""
    response = await admin_client.get(URL)
    assert response.status_code == 200
    assert response.json() == {"body": DEFAULT, "is_default": True, "default_body": DEFAULT}


def test_default_body_follows_rules() -> None:
    """[library/overdue-notices] 기본 연체 안내 양식 / 기본 양식은 규칙을 지킴"""
    assert DEFAULT_BODY == DEFAULT
    assert len(DEFAULT_BODY) <= 300
    check_body(DEFAULT_BODY)


# --- 양식 내용 ---


async def test_save_template(admin_client: AsyncClient) -> None:
    """[library/overdue-notices] 연체 안내 양식 내용 / 정상 양식"""
    saved = await _save(admin_client)
    assert saved == {"body": BODY, "is_default": False, "default_body": DEFAULT}


@pytest.mark.parametrize(
    ("body", "words"),
    [
        ("{이름}님 {서명} {반납예정일} {전화번호}", "쓸 수 없는 자리표시"),
        ("{이름}님 {서명} 반납 예정일이 지났어요", "꼭 들어가야 하는 자리표시"),
        ("{이름}님 {반납예정일}까지 반납해 주세요", "꼭 들어가야 하는 자리표시"),
    ],
)
async def test_invalid_placeholders_rejected(
    admin_client: AsyncClient, body: str, words: str
) -> None:
    """[library/overdue-notices] 연체 안내 양식 내용 / 모르는 자리표시, 필수 자리표시 빠짐"""
    await _save(admin_client)
    response = await admin_client.put(URL, json={"body": body})
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert isinstance(detail, str) and words in detail and detail.endswith(").")
    assert "니다" not in detail
    assert (await admin_client.get(URL)).json()["body"] == BODY


@pytest.mark.parametrize("body", ["{서명} {반납예정일} " + "가" * 300, ""])
async def test_length_and_empty_rejected(admin_client: AsyncClient, body: str) -> None:
    """[library/overdue-notices] 연체 안내 양식 내용 / 길이 초과와 빈 양식"""
    response = await admin_client.put(URL, json={"body": body})
    assert response.status_code == 422
    assert (await admin_client.get(URL)).json()["is_default"] is True


async def test_body_at_limit_is_accepted(admin_client: AsyncClient) -> None:
    """[library/overdue-notices] 연체 안내 양식 내용 / 정상 양식 (300자 경계)"""
    body = "{서명} {반납예정일} " + "가" * (300 - len("{서명} {반납예정일} "))
    assert len(body) == 300
    await _save(admin_client, body)


async def test_other_braces_are_not_code(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[library/overdue-notices] 연체 안내 양식 내용 / 채우기는 정해진 자리표시만 바꾼다"""
    await _save(admin_client, "{서명} {반납예정일} ({도서관}.__class__)")
    await _overdue(session, library_a.id, "M0001", "김이용", "공룡", date(2026, 11, 10))
    lines = (await admin_client.get("/overdue-notices/today")).json()["lines"]
    assert lines[0]["message"].endswith(".__class__)")


# --- 개인정보 ---


@pytest.mark.parametrize("value", ["010-1234-5678", "01012345678", "mail@example.com"])
async def test_personal_value_in_body_rejected(admin_client: AsyncClient, value: str) -> None:
    """[library/overdue-notices] 양식의 개인정보 거부 / 전화번호가 든 양식"""
    response = await admin_client.put(URL, json={"body": f"{{서명}} {{반납예정일}} 문의 {value}"})
    assert response.status_code == 422
    assert value not in response.text
    assert (await admin_client.get(URL)).json()["is_default"] is True


async def test_member_number_in_body_rejected(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[library/overdue-notices] 양식의 개인정보 거부 / 회원번호가 든 양식"""
    await add_member(session, library_a.id, "M7788", "김이용")
    await _save(admin_client)
    response = await admin_client.put(URL, json={"body": "M7788님 {서명} {반납예정일}"})
    assert response.status_code == 422
    assert "M7788" not in response.text
    assert (await admin_client.get(URL)).json()["body"] == BODY


async def test_short_member_number_is_not_matched(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[library/overdue-notices] 양식의 개인정보 거부 / 4자보다 짧은 회원번호는 맞춰 보지 않음"""
    await add_member(session, library_a.id, "M77", "김이용")
    await _save(admin_client, "{서명} {반납예정일} M77")


# --- 양식 API ---


async def test_read_after_save(admin_client: AsyncClient) -> None:
    """[library/overdue-notices] 연체 안내 양식 API / 바꾼 뒤 읽기"""
    await _save(admin_client)
    assert (await admin_client.get(URL)).json() == {
        "body": BODY,
        "is_default": False,
        "default_body": DEFAULT,
    }


async def test_reset_to_default(admin_client: AsyncClient) -> None:
    """[library/overdue-notices] 연체 안내 양식 API / 기본 양식으로 되돌리기"""
    await _save(admin_client)
    assert (await admin_client.delete(URL)).status_code == 204
    read = (await admin_client.get(URL)).json()
    assert (read["body"], read["is_default"]) == (DEFAULT, True)


async def test_reset_when_default(admin_client: AsyncClient) -> None:
    """[library/overdue-notices] 연체 안내 양식 API / 기본 양식에서 되돌리기"""
    assert (await admin_client.delete(URL)).status_code == 204
    assert (await admin_client.get(URL)).json()["is_default"] is True


async def test_old_paths_gone(admin_client: AsyncClient) -> None:
    """[library/overdue-notices] 연체 안내 양식 API / 예전 경로"""
    from app.main import app

    paths = set(app.openapi()["paths"])
    assert "/overdue-notice-template" in paths
    assert not any(path.startswith("/overdue-notice-templates") for path in paths)
    assert (await admin_client.get("/overdue-notice-templates")).status_code in (404, 405)
    assert (await admin_client.post("/overdue-notice-templates/1/approve")).status_code in (
        404,
        405,
    )


# --- 연체 안내 목록 ---


async def test_filled_message(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[library/overdue-notices] 연체 안내 목록 / 채운 문안"""
    await session.execute(
        text("UPDATE libraries SET name = '햇살작은도서관' WHERE id = :id"), {"id": library_a.id}
    )
    await _overdue(
        session, library_a.id, "M0001", "김이용", "공룡 대백과", date(2026, 11, 10),
        phone="01012345678", accession="A-1",
    )  # fmt: skip
    await _save(admin_client)
    body = (await admin_client.get("/overdue-notices/today")).json()
    assert (body["today"], body["total"], body["is_default"]) == ("2026-11-21", 1, False)
    assert "template_id" not in body
    line = body["lines"][0]
    assert line["message"] == (
        "김이용님, '공룡 대백과'의 반납 예정일(2026-11-10)이 11일 지났어요. 햇살작은도서관"
    )
    assert (line["member_number"], line["name"], line["phone"]) == (
        "M0001",
        "김이용",
        "01012345678",
    )
    assert (line["accession_number"], line["due_on"], line["overdue_days"]) == (
        "A-1",
        "2026-11-10",
        11,
    )


async def test_default_filled_message(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[library/overdue-notices] 연체 안내 목록 / 기본 양식으로 채운 문안"""
    await session.execute(
        text("UPDATE libraries SET name = '햇살작은도서관' WHERE id = :id"), {"id": library_a.id}
    )
    await _overdue(session, library_a.id, "M0001", "김이용", "공룡 대백과", date(2026, 11, 10))
    response = await admin_client.get("/overdue-notices/today")
    assert response.status_code == 200
    body = response.json()
    assert body["is_default"] is True
    assert body["lines"][0]["message"] == (
        "김이용님, 햇살작은도서관에서 빌린 『공룡 대백과』의 반납 예정일(2026-11-10)이 11일 "
        "지났어요. 편하실 때 반납해 주세요."
    )


async def test_saved_template_used_right_away(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[library/overdue-notices] 연체 안내 목록 / 저장한 양식이 바로 쓰임"""
    await _overdue(session, library_a.id, "M0001", "김이용", "공룡", date(2026, 11, 10))
    first = (await admin_client.get("/overdue-notices/today")).json()
    await _save(admin_client, "새 양식 {서명} {반납예정일}")
    second = (await admin_client.get("/overdue-notices/today")).json()
    assert first["lines"][0]["message"].startswith("김이용님")
    assert second["lines"][0]["message"] == "새 양식 공룡 2026-11-10"


async def test_official_title_is_preferred(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[library/overdue-notices] 연체 안내 목록 / 채운 문안 (공식 도서명 먼저)"""
    book = await add_held_book(
        session, library_a.id, title="기관 도서명", official={"title": "공식 도서명"}
    )
    holding = (
        (
            await session.execute(
                text("SELECT * FROM holdings WHERE library_book_id = :id"), {"id": book["id"]}
            )
        )
        .mappings()
        .one()
    )
    member = await add_member(session, library_a.id, "M0001")
    await add_loan(session, holding, member, loaned_on=date(2026, 10, 18), due_on=date(2026, 11, 1))
    await _save(admin_client)
    lines = (await admin_client.get("/overdue-notices/today")).json()["lines"]
    assert lines[0]["title"] == "공식 도서명"
    assert "'공식 도서명'" in lines[0]["message"]


async def test_returned_and_due_today_excluded(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[library/overdue-notices] 연체 안내 목록 / 반납했거나 아직 기한 안"""
    returned = await _overdue(session, library_a.id, "M0001", "김이용", "반납됨", date(2026, 11, 5))
    await session.execute(
        text("UPDATE loans SET returned_on = :d WHERE id = :id"),
        {"d": date(2026, 11, 20), "id": returned["id"]},
    )
    await _overdue(session, library_a.id, "M0002", "박이용", "오늘까지", TODAY)
    await _overdue(session, library_a.id, "M0003", "최이용", "하루 지남", TODAY - timedelta(days=1))
    body = (await admin_client.get("/overdue-notices/today")).json()
    assert [(line["title"], line["overdue_days"]) for line in body["lines"]] == [("하루 지남", 1)]
    assert body["total"] == 1


async def test_member_without_phone(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[library/overdue-notices] 연체 안내 목록 / 전화번호 없는 회원"""
    await _overdue(session, library_a.id, "M0001", "김이용", "공룡", date(2026, 11, 10))
    line = (await admin_client.get("/overdue-notices/today")).json()["lines"][0]
    assert line["phone"] is None
    assert "김이용" in line["message"]


async def test_lines_sorted_by_member_then_due_date(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[library/overdue-notices] 연체 안내 목록 순서 / 같은 회원의 두 권"""
    await _overdue(session, library_a.id, "M0002", "박이용", "둘의 늦은 책", date(2026, 11, 15))
    await _overdue(session, library_a.id, "M0001", "김이용", "하나의 책", date(2026, 11, 18))
    await _overdue(session, library_a.id, "M0002", "박이용", "둘의 이른 책", date(2026, 11, 3))
    lines = (await admin_client.get("/overdue-notices/today")).json()["lines"]
    assert [(line["member_number"], line["title"]) for line in lines] == [
        ("M0001", "하나의 책"),
        ("M0002", "둘의 이른 책"),
        ("M0002", "둘의 늦은 책"),
    ]


async def test_no_saved_template(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[library/overdue-notices] 목록은 저장하지 않음 / 틀 없음"""
    await _overdue(session, library_a.id, "M0001", "김이용", "공룡", date(2026, 11, 10))
    response = await admin_client.get("/overdue-notices/today")
    assert response.status_code == 200
    assert response.json()["lines"][0]["message"].endswith("편하실 때 반납해 주세요.")


async def test_no_overdue(admin_client: AsyncClient) -> None:
    """[library/overdue-notices] 목록은 저장하지 않음 / 연체 없음"""
    response = await admin_client.get("/overdue-notices/today")
    assert response.status_code == 200
    assert (response.json()["total"], response.json()["lines"]) == (0, [])


async def test_list_does_not_write(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[library/overdue-notices] 목록은 저장하지 않음 / 저장 없음"""
    await _overdue(session, library_a.id, "M0001", "김이용", "공룡", date(2026, 11, 10))
    await _save(admin_client)

    async def snapshot() -> list[tuple]:
        rows = []
        for table in ("libraries", "loans", "members", "holdings"):
            result = await session.execute(text(f"SELECT * FROM {table} ORDER BY id"))
            rows.append((table, [tuple(r) for r in result]))
        return rows

    before = await snapshot()
    assert (await admin_client.get("/overdue-notices/today")).status_code == 200
    assert (await admin_client.get("/overdue-notices/today")).status_code == 200
    assert await snapshot() == before


# --- 권한 ---


async def test_kiosk_forbidden(kiosk_client: AsyncClient) -> None:
    """[library/overdue-notices] 연체 안내 권한 / 키오스크의 목록 요청"""
    assert (await kiosk_client.get("/overdue-notices/today")).status_code == 403


async def test_kiosk_template_forbidden(
    kiosk_client: AsyncClient, admin_client: AsyncClient
) -> None:
    """[library/overdue-notices] 연체 안내 권한 / 키오스크의 양식 요청"""
    assert (await kiosk_client.get(URL)).status_code == 403
    assert (await kiosk_client.put(URL, json={"body": BODY})).status_code == 403
    assert (await kiosk_client.delete(URL)).status_code == 403
    assert (await admin_client.get(URL)).json()["is_default"] is True


async def test_no_token(_app: None) -> None:
    """[library/overdue-notices] 연체 안내 권한 / 토큰 없이 목록 요청"""
    from tests.conftest import make_client

    async with make_client(None) as client:
        assert (await client.get("/overdue-notices/today")).status_code == 401
        assert (await client.get(URL)).status_code == 401
        assert (await client.put(URL, json={"body": BODY})).status_code == 401


async def test_library_info_has_no_template(
    admin_client: AsyncClient, kiosk_client: AsyncClient
) -> None:
    """[library/overdue-notices] 연체 안내 권한 / 기관 정보에 양식 없음"""
    await _save(admin_client, "고친 양식 {서명} {반납예정일}")
    for client in (kiosk_client, admin_client):
        response = await client.get("/library")
        assert response.status_code == 200
        assert "고친 양식" not in response.text
        assert not any("overdue" in key for key in response.json())


# --- 기관 분리 ---


async def test_other_library_template(
    admin_client: AsyncClient,
    admin_client_b: AsyncClient,
    session: AsyncSession,
    library_a: Tenant,
    library_b: Tenant,
) -> None:
    """[library/overdue-notices] 연체 안내 양식과 목록의 기관 분리 / 다른 기관의 양식"""
    await _save(admin_client_b, "나기관 양식 {서명} {반납예정일}")
    await _overdue(session, library_a.id, "M0001", "김이용", "공룡", date(2026, 11, 10))
    assert (await admin_client.get(URL)).json()["is_default"] is True
    body = (await admin_client.get("/overdue-notices/today")).json()
    assert body["is_default"] is True
    assert "나기관 양식" not in str(body)


async def test_reset_only_own_library(
    admin_client: AsyncClient,
    admin_client_b: AsyncClient,
    session: AsyncSession,
    library_b: Tenant,
) -> None:
    """[library/overdue-notices] 연체 안내 양식과 목록의 기관 분리 / 되돌리기는 내 기관만"""
    await _save(admin_client)
    await _save(admin_client_b, "나기관 양식 {서명} {반납예정일}")
    assert (await admin_client.delete(URL)).status_code == 204
    assert (await admin_client.get(URL)).json()["is_default"] is True
    assert (await admin_client_b.get(URL)).json()["body"] == "나기관 양식 {서명} {반납예정일}"


async def test_other_library_overdue_not_listed(
    admin_client: AsyncClient,
    session: AsyncSession,
    library_a: Tenant,
    library_b: Tenant,
) -> None:
    """[library/overdue-notices] 연체 안내 양식과 목록의 기관 분리 / 다른 기관의 연체"""
    await _overdue(session, library_a.id, "M0001", "가기관회원", "A의 책", date(2026, 11, 10))
    await _overdue(session, library_b.id, "M0001", "나기관회원", "B의 책", date(2026, 11, 10))
    body = (await admin_client.get("/overdue-notices/today")).json()
    assert [line["title"] for line in body["lines"]] == ["A의 책"]
    assert "나기관회원" not in str(body)


# --- 연체 문자 표시(add-overdue-message-send) ---


async def test_line_exclusion(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[library/overdue-notices] 연체 안내 목록 / 빠지는 까닭"""
    due = date(2026, 11, 10)
    await _overdue(session, library_a.id, "M0001", "김이용", "공룡", due)
    await _overdue(session, library_a.id, "M0002", "이이용", "우주", due, phone="01012345678")
    lines = (await admin_client.get("/overdue-notices/today")).json()["lines"]
    assert [line["exclusion"] for line in lines] == ["no_phone", None]
    assert [line["last_message"] for line in lines] == [None, None]


async def test_line_after_send(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant
) -> None:
    """[library/overdue-notices] 연체 안내 목록 / 보낸 뒤의 줄"""
    due = date(2026, 11, 10)
    await _overdue(session, library_a.id, "M0001", "김이용", "공룡", due, phone="01012345678")
    batch = (await admin_client.post("/overdue-messages")).json()
    waiting = (await admin_client.get("/overdue-notices/today")).json()["lines"]
    assert waiting[0]["last_message"] is None  # 아직 보내지 않은 묶음은 보이지 않는다
    await admin_client.post(f"/overdue-messages/{batch['id']}/approve")
    [line] = (await admin_client.get("/overdue-notices/today")).json()["lines"]
    assert line["last_message"] == {"sent_on": TODAY.isoformat(), "status": "sent"}
    assert line["exclusion"] == "recently_sent"
