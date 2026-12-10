"""연체 문자 API (library/overdue-messages, library/approval-flow)."""

from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.library.messaging import current_sender
from app.library.schemas.overdue_notice import TemplateWrite
from app.library.services import overdue_notices as notices_svc
from app.main import app
from tests.conftest import Tenant, make_client
from tests.helpers import fetch
from tests.library.message_helpers import (
    ACCEPTED,
    TODAY,
    ScriptedSender,
    add_overdue,
    phone,
    unavailable,
)
from tests.operator.helpers import add_operator, add_operator_session

URL = "/overdue-messages"
READ_KEYS = {
    "id",
    "status",
    "target_date",
    "can_approve",
    "can_resume",
    "is_practice",
    "body",
    "recipient_count",
    "excluded",
    "counts",
    "created_at",
    "approved_at",
    "confirmed_at",
}


@pytest.fixture(autouse=True)
def _today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock, "today", lambda: TODAY)


@pytest.fixture
def sender(_app: None) -> ScriptedSender:
    """API가 쓰는 발송기를 시험용으로 바꾼다(`_app`이 끝날 때 되돌린다)."""
    scripted = ScriptedSender()
    app.dependency_overrides[current_sender] = lambda: scripted
    return scripted


async def _post(client: AsyncClient) -> dict:
    res = await client.post(URL)
    assert res.status_code == 201, res.text
    return res.json()


async def test_read_fields(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant, sender: ScriptedSender
) -> None:
    """[library/overdue-messages] 연체 문자 API / 응답 필드"""
    await add_overdue(session, library_a.id, 1)
    await add_overdue(session, library_a.id, 2, phone_number=None)
    created = await _post(admin_client)
    res = await admin_client.get(f"{URL}/{created['id']}")
    assert res.status_code == 200
    body = res.json()
    assert body == created
    assert set(body) == READ_KEYS
    assert set(body["excluded"]) == {"opted_out", "no_phone", "not_mobile", "recently_sent"}
    assert set(body["counts"]) == {"queued", "sending", "sent", "failed", "skipped", "unknown"}
    assert (body["recipient_count"], body["excluded"]["no_phone"]) == (1, 1)
    for value in ("김이용", "M0001", phone(1)):
        assert value not in res.text


async def test_approve_and_resume(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant, sender: ScriptedSender
) -> None:
    """[library/overdue-messages] 이어서 보내기 / 남은 건만(REST), 끝난 묶음(REST)"""
    for n in (1, 2):
        await add_overdue(session, library_a.id, n)
    batch = await _post(admin_client)
    sender.answers = [ACCEPTED, unavailable()]
    stopped = await admin_client.post(f"{URL}/{batch['id']}/approve")
    assert stopped.status_code == 200
    assert (stopped.json()["status"], stopped.json()["can_resume"]) == ("approved", True)
    assert stopped.json()["counts"]["queued"] == 1
    done = await admin_client.post(f"{URL}/{batch['id']}/resume")
    assert done.status_code == 200
    assert (done.json()["status"], done.json()["counts"]["sent"]) == ("confirmed", 2)
    assert (await admin_client.post(f"{URL}/{batch['id']}/resume")).status_code == 409
    assert (await admin_client.post(f"{URL}/{batch['id']}/approve")).status_code == 409


async def test_yesterday_batch_reads(
    admin_client: AsyncClient,
    session: AsyncSession,
    library_a: Tenant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """[library/overdue-messages] 연체 문자 API / 지난 묶음 읽기"""
    await add_overdue(session, library_a.id, 1)
    batch = await _post(admin_client)
    assert batch["can_approve"] is True
    monkeypatch.setattr(clock, "today", lambda: TODAY + timedelta(days=1))
    res = await admin_client.get(f"{URL}/{batch['id']}")
    assert res.status_code == 200
    assert (res.json()["status"], res.json()["can_approve"]) == ("pending_approval", False)


async def test_recent_batch(
    admin_client: AsyncClient, session: AsyncSession, library_a: Tenant, sender: ScriptedSender
) -> None:
    """[library/overdue-messages] 연체 문자 API / 최근 묶음"""
    assert (await admin_client.get(URL)).json() == []
    await add_overdue(session, library_a.id, 1)
    first = await _post(admin_client)
    await admin_client.post(f"{URL}/{first['id']}/approve")
    await add_overdue(session, library_a.id, 2)
    second = await _post(admin_client)
    assert [b["id"] for b in (await admin_client.get(URL)).json()] == [second["id"]]
    both = await admin_client.get(URL, params={"limit": 20})
    assert [b["id"] for b in both.json()] == [second["id"], first["id"]]
    for limit in (0, 21):
        assert (await admin_client.get(URL, params={"limit": limit})).status_code == 422


async def test_routes() -> None:
    """[library/approval-flow] 상태 전이 / 연체 문자 묶음에는 반려 없음"""
    routes = {
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        if path.startswith(URL)
        for method in operations
    }
    assert routes == {
        ("GET", URL),
        ("POST", URL),
        ("GET", f"{URL}/{{batch_id}}"),
        ("POST", f"{URL}/{{batch_id}}/approve"),
        ("POST", f"{URL}/{{batch_id}}/resume"),
    }


# --- 권한과 기관 범위 ---


async def test_kiosk_forbidden(
    admin_client: AsyncClient,
    kiosk_client: AsyncClient,
    session: AsyncSession,
    library_a: Tenant,
    sender: ScriptedSender,
) -> None:
    """[library/overdue-messages] 연체 문자의 권한과 기관 범위 / 키오스크의 승인"""
    await add_overdue(session, library_a.id, 1)
    batch = await _post(admin_client)
    url = f"{URL}/{batch['id']}"
    for method, path in (
        ("POST", f"{url}/approve"),
        ("POST", f"{url}/resume"),
        ("POST", URL),
        ("GET", URL),
        ("GET", url),
    ):
        assert (await kiosk_client.request(method, path)).status_code == 403, path
    assert sender.calls == []
    assert (await fetch(session, "overdue_message_batches", batch["id"]))["status"] == (
        "pending_approval"
    )


async def test_no_token_and_operator(client: AsyncClient, session: AsyncSession) -> None:
    """[library/overdue-messages] 연체 문자의 권한과 기관 범위 / 토큰 없음·운영자 토큰 401"""
    operator = await add_operator(session, "ops")
    token = await add_operator_session(session, operator)
    async with make_client(token) as operator_client:
        for who in (client, operator_client):
            assert (await who.post(URL)).status_code == 401
            assert (await who.post(f"{URL}/1/approve")).status_code == 401


async def test_other_library_batch(
    admin_client: AsyncClient,
    admin_client_b: AsyncClient,
    session: AsyncSession,
    library_b: Tenant,
    sender: ScriptedSender,
) -> None:
    """[library/overdue-messages] 연체 문자의 권한과 기관 범위 / 다른 기관의 묶음"""
    await add_overdue(session, library_b.id, 1)
    batch = await _post(admin_client_b)
    url = f"{URL}/{batch['id']}"
    assert (await admin_client.get(url)).status_code == 404
    assert (await admin_client.post(f"{url}/approve")).status_code == 404
    assert (await admin_client.post(f"{url}/resume")).status_code == 404
    assert (await admin_client.get(URL)).json() == []
    assert sender.calls == []
    assert (await admin_client_b.get(url)).json() == batch


async def test_other_library_loans(
    admin_client: AsyncClient,
    session: AsyncSession,
    library_a: Tenant,
    library_b: Tenant,
    sender: ScriptedSender,
) -> None:
    """[library/overdue-messages] 연체 문자의 권한과 기관 범위 / 다른 기관의 연체"""
    await add_overdue(session, library_a.id, 1)
    await add_overdue(session, library_b.id, 2)
    for tenant, word in ((library_a, "A양식"), (library_b, "B양식")):
        await notices_svc.save_template(
            session, tenant.id, TemplateWrite(body=f"{word} {{서명}} {{반납예정일}} {{도서관}}")
        )
    batch = await _post(admin_client)
    assert (await admin_client.post(f"{URL}/{batch['id']}/approve")).status_code == 200
    [(number, body)] = sender.calls
    assert number == phone(1)
    assert body.startswith("A양식") and body.endswith("A 작은도서관")
    rows = await session.execute(text("SELECT DISTINCT library_id FROM overdue_messages"))
    assert rows.scalars().all() == [library_a.id]
