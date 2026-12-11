"""연체 문자 service (library/overdue-messages)."""

import asyncio
import json
import logging
import socket
from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.errors import ConflictError, NotFoundError
from app.library.approval import ApprovalStatus
from app.library.messaging import FakeSender, current_sender
from app.library.schemas.overdue_notice import TemplateWrite
from app.library.services import loans as loans_svc
from app.library.services import members as members_svc
from app.library.services import overdue_messages as svc
from app.library.services import overdue_notices as notices_svc
from tests.conftest import Tenant
from tests.helpers import fetch
from tests.library.message_helpers import (
    ACCEPTED,
    REJECTED,
    TODAY,
    ScriptedSender,
    add_overdue,
    messages,
    phone,
    statuses,
    unavailable,
)

BODY = "{이름}님 {서명} {반납예정일}"
CANARY = {"name": "카나리아회원", "member_number": "CANARY0001", "phone_number": "01099990000"}


@pytest.fixture(autouse=True)
def today(monkeypatch: pytest.MonkeyPatch):
    """오늘을 바꾸는 함수. 처음은 TODAY다."""

    def set_day(day) -> None:
        monkeypatch.setattr(clock, "today", lambda: day)

    set_day(TODAY)
    return set_day


async def _create(session: AsyncSession, tenant: Tenant, sender=None):
    # service가 되돌릴 때 준비한 행까지 사라지지 않게 먼저 커밋한다
    await session.commit()
    return await svc.create_batch(session, tenant.id, sender or ScriptedSender())


async def _approve(session: AsyncSession, tenant: Tenant, batch, sender):
    return await svc.approve_batch(session, tenant.id, batch.id, tenant.admin["id"], sender)


async def _batches(session: AsyncSession) -> int:
    return await session.scalar(text("SELECT count(*) FROM overdue_message_batches"))


# --- 묶음 만들기 ---


async def test_create_batch(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 연체 문자 묶음 만들기 / 묶음 만들기"""
    for n in (1, 2, 3):
        await add_overdue(session, library_a.id, n)
    sender = ScriptedSender()
    batch = await _create(session, library_a, sender)
    assert batch.status == ApprovalStatus.PENDING_APPROVAL
    assert batch.recipient_count == 3
    assert batch.target_date == TODAY
    assert batch.counts.queued == 3
    assert (batch.can_approve, batch.can_resume) == (True, False)
    assert sender.calls == []


async def test_body_is_frozen(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 연체 문자 묶음 만들기 / 만든 뒤 양식을 바꿈"""
    await add_overdue(session, library_a.id, 1, title="공룡")
    await notices_svc.save_template(session, library_a.id, TemplateWrite(body=BODY))
    batch = await _create(session, library_a)
    await notices_svc.save_template(
        session, library_a.id, TemplateWrite(body="새 양식 {서명} {반납예정일}")
    )
    sender = ScriptedSender()
    await _approve(session, library_a, batch, sender)
    assert batch.body == BODY
    assert sender.calls == [(phone(1), "김이용님 공룡 2026-11-26")]


async def test_no_overdue(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 연체 문자 묶음 만들기 / 연체 없음"""
    await add_overdue(session, library_a.id, 1, due_on=TODAY)
    with pytest.raises(ConflictError):
        await _create(session, library_a)
    assert await _batches(session) == 0


async def test_all_excluded(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 연체 문자 묶음 만들기 / 모두 빠짐"""
    for n in (1, 2):
        await add_overdue(session, library_a.id, n, phone_number=None)
    with pytest.raises(ConflictError, match="번호 없음 2건"):
        await _create(session, library_a)
    assert await _batches(session) == 0


# --- 빼는 대출 ---


async def test_each_exclusion(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 문자에서 빼는 대출 / 까닭마다 하나
    [circulation/members] 문자 수신 거부 / 켜기(묶음에서 빠짐)"""
    await add_overdue(session, library_a.id, 1, opt_out=True)
    await add_overdue(session, library_a.id, 2, phone_number=None)
    await add_overdue(session, library_a.id, 3, phone_number="0212345678")
    await add_overdue(session, library_a.id, 4, phone_number="01012345678")
    batch = await _create(session, library_a)
    assert batch.recipient_count == 1
    assert batch.excluded.model_dump() == {
        "opted_out": 1,
        "no_phone": 1,
        "not_mobile": 1,
        "recently_sent": 0,
    }


async def test_first_exclusion_wins(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 문자에서 빼는 대출 / 까닭이 겹침"""
    await add_overdue(session, library_a.id, 1, opt_out=True, phone_number=None)
    await add_overdue(session, library_a.id, 2)
    batch = await _create(session, library_a)
    assert (batch.excluded.opted_out, batch.excluded.no_phone) == (1, 0)


@pytest.mark.parametrize(
    ("number", "mobile"),
    [
        ("01012345678", True),
        ("0111234567", True),
        ("0191234567", True),
        ("0212345678", False),
        ("0311234567", False),
        ("07012345678", False),
        ("0121234567", False),
        ("010123456", False),
    ],
)
async def test_mobile_numbers(
    session: AsyncSession, library_a: Tenant, number: str, mobile: bool
) -> None:
    """[library/overdue-messages] 문자에서 빼는 대출 / 휴대폰 번호의 기준"""
    await add_overdue(session, library_a.id, 1, phone_number=number)
    await add_overdue(session, library_a.id, 2)
    batch = await _create(session, library_a)
    assert batch.excluded.not_mobile == (0 if mobile else 1)


# --- 최근에 보낸 대출 ---


async def _sent_today(session: AsyncSession, tenant: Tenant, *answers, name: str = "fake"):
    await add_overdue(session, tenant.id, 1)
    sender = ScriptedSender(*answers, name=name)
    batch = await _create(session, tenant, sender)
    return await _approve(session, tenant, batch, sender)


async def test_within_seven_days(session: AsyncSession, library_a: Tenant, today) -> None:
    """[library/overdue-messages] 최근에 보낸 대출 / 7일 안"""
    await _sent_today(session, library_a)
    today(TODAY + timedelta(days=6))
    with pytest.raises(ConflictError, match="최근에 보냄 1건"):
        await _create(session, library_a)


async def test_after_seven_days(session: AsyncSession, library_a: Tenant, today) -> None:
    """[library/overdue-messages] 최근에 보낸 대출 / 7일 뒤"""
    await _sent_today(session, library_a)
    today(TODAY + timedelta(days=7))
    assert (await _create(session, library_a)).recipient_count == 1


async def test_rejected_is_included_again(session: AsyncSession, library_a: Tenant, today) -> None:
    """[library/overdue-messages] 최근에 보낸 대출 / 거절된 대출"""
    done = await _sent_today(session, library_a, REJECTED)
    assert done.counts.failed == 1
    today(TODAY + timedelta(days=1))
    assert (await _create(session, library_a)).recipient_count == 1


async def test_unknown_counts_as_sent(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 최근에 보낸 대출 / 결과를 모르는 대출도 뺀다"""
    done = await _sent_today(session, library_a, RuntimeError("?"))
    assert done.status == ApprovalStatus.CONFIRMED and done.counts.unknown == 1
    with pytest.raises(ConflictError, match="최근에 보냄 1건"):
        await _create(session, library_a)


async def test_other_sender_records_do_not_count(
    session: AsyncSession, library_a: Tenant, today
) -> None:
    """[library/overdue-messages] 최근에 보낸 대출 / 다른 발송기의 기록"""
    await _sent_today(session, library_a)
    today(TODAY + timedelta(days=1))
    batch = await _create(session, library_a, ScriptedSender(name="real"))
    assert batch.recipient_count == 1
    assert batch.is_practice is False


# --- 진행 중인 묶음은 하나 ---


async def test_new_batch_replaces_pending(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 진행 중인 묶음은 하나 / 새 묶음이 대신함"""
    await add_overdue(session, library_a.id, 1)
    first = await _create(session, library_a)
    second = await _create(session, library_a)
    assert await _batches(session) == 1
    sender = ScriptedSender()
    with pytest.raises(NotFoundError):
        await _approve(session, library_a, first, sender)
    assert sender.calls == []
    assert (await svc.read_batch(session, library_a.id, second.id)).can_approve


async def test_failed_create_keeps_pending(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 연체 문자 묶음 만들기 / 만들지 못하면 있던 묶음은 그대로"""
    member, _ = await add_overdue(session, library_a.id, 1)
    first = await _create(session, library_a)
    await session.execute(
        text("UPDATE members SET message_opt_out = true WHERE id = :id"), {"id": member["id"]}
    )
    with pytest.raises(ConflictError):
        await _create(session, library_a)
    kept = await svc.read_batch(session, library_a.id, first.id)
    assert kept.status == ApprovalStatus.PENDING_APPROVAL


async def test_stopped_batch_blocks_create(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 진행 중인 묶음은 하나 / 멈춘 묶음이 있음"""
    for n in (1, 2):
        await add_overdue(session, library_a.id, n)
    batch = await _create(session, library_a)
    await _approve(session, library_a, batch, ScriptedSender(unavailable()))
    with pytest.raises(ConflictError):
        await _create(session, library_a)
    kept = await svc.read_batch(session, library_a.id, batch.id)
    assert (kept.status, kept.counts.queued) == (ApprovalStatus.APPROVED, 2)


# --- 그날만 승인 ---


async def test_approve_next_day(session: AsyncSession, library_a: Tenant, today) -> None:
    """[library/overdue-messages] 묶음은 그날만 승인 / 다음 날 승인"""
    await add_overdue(session, library_a.id, 1)
    batch = await _create(session, library_a)
    today(TODAY + timedelta(days=1))
    sender = ScriptedSender()
    with pytest.raises(ConflictError):
        await _approve(session, library_a, batch, sender)
    kept = await svc.read_batch(session, library_a.id, batch.id)
    assert kept.status == ApprovalStatus.PENDING_APPROVAL
    assert kept.can_approve is False
    assert sender.calls == []


# --- 보내기 ---


async def test_all_sent(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 승인 뒤 한 건씩 보내기 / 모두 보냄"""
    for n in (1, 2, 3):
        await add_overdue(session, library_a.id, n)
    sender = ScriptedSender()
    batch = await _create(session, library_a, sender)
    done = await _approve(session, library_a, batch, sender)
    assert len(sender.calls) == 3
    assert (done.status, done.counts.sent, done.counts.queued) == (ApprovalStatus.CONFIRMED, 3, 0)
    row = await fetch(session, "overdue_message_batches", batch.id)
    assert row["approved_by"] == library_a.admin["id"]
    assert row["approved_at"] is not None and row["executed_at"] is not None


async def test_approval_is_committed_before_sending(
    session: AsyncSession, library_a: Tenant
) -> None:
    """[library/overdue-messages] 승인 뒤 한 건씩 보내기 / 승인을 먼저 저장"""
    await add_overdue(session, library_a.id, 1)
    batch = await _create(session, library_a)
    seen = []

    class Peek(ScriptedSender):
        async def send(self, number, body):
            assert not session.in_transaction()  # 열린 트랜잭션 없이(승인은 이미 커밋) 부른다
            row = await fetch(session, "overdue_message_batches", batch.id)
            seen.append((row["status"], row["approved_by"], await statuses(session, batch.id)))
            await session.commit()
            return await super().send(number, body)

    await _approve(session, library_a, batch, Peek())
    assert seen == [("approved", library_a.admin["id"], ["sending"])]


async def test_message_matches_notice_list(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 승인 뒤 한 건씩 보내기 / 채운 문안"""
    await add_overdue(session, library_a.id, 1, title="공룡 대백과")
    [line] = (await notices_svc.notice_list(session, library_a.id, "fake")).lines
    sender = ScriptedSender()
    batch = await _create(session, library_a, sender)
    await _approve(session, library_a, batch, sender)
    assert sender.calls == [(line.phone, line.message)]
    assert "김이용" in line.message and "공룡 대백과" in line.message


async def test_two_books_two_messages(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 승인 뒤 한 건씩 보내기 / 한 회원의 두 권"""
    member, _ = await add_overdue(session, library_a.id, 1)
    await add_overdue(session, library_a.id, 2, member=member)
    sender = ScriptedSender()
    batch = await _create(session, library_a, sender)
    await _approve(session, library_a, batch, sender)
    assert sender.phones == [phone(1), phone(1)]


async def test_rejected_number(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 승인 뒤 한 건씩 보내기 / 번호 거절"""
    for n in (1, 2, 3):
        await add_overdue(session, library_a.id, n)
    sender = ScriptedSender(ACCEPTED, REJECTED)
    batch = await _create(session, library_a, sender)
    done = await _approve(session, library_a, batch, sender)
    assert done.status == ApprovalStatus.CONFIRMED
    assert await messages(session, batch.id) == [
        ("sent", None),
        ("failed", "rejected"),
        ("sent", None),
    ]


# --- 보내기 직전 확인 ---


async def test_returned_before_approve(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 보내기 직전 확인 / 만든 뒤 반납"""
    for n in (1, 2, 3):
        await add_overdue(session, library_a.id, n)
    batch = await _create(session, library_a)
    await loans_svc.return_loan(session, library_a.id, "S0002")
    sender = ScriptedSender()
    done = await _approve(session, library_a, batch, sender)
    assert sender.phones == [phone(1), phone(3)]
    assert (await messages(session, batch.id))[1] == ("skipped", "returned")
    assert done.status == ApprovalStatus.CONFIRMED


async def test_opted_out_before_approve(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 보내기 직전 확인 / 만든 뒤 수신 거부"""
    member, _ = await add_overdue(session, library_a.id, 1)
    await add_overdue(session, library_a.id, 2)
    batch = await _create(session, library_a)
    await session.execute(
        text("UPDATE members SET message_opt_out = true WHERE id = :id"), {"id": member["id"]}
    )
    sender = ScriptedSender()
    await _approve(session, library_a, batch, sender)
    assert sender.phones == [phone(2)]
    assert (await messages(session, batch.id))[0] == ("skipped", "opted_out")


async def test_new_overdue_is_not_added(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 보내기 직전 확인 / 만든 뒤 생긴 연체"""
    await add_overdue(session, library_a.id, 1)
    batch = await _create(session, library_a)
    await add_overdue(session, library_a.id, 2)
    sender = ScriptedSender()
    await _approve(session, library_a, batch, sender)
    assert sender.phones == [phone(1)]


# --- 멈춤과 이어서 보내기 ---


async def test_sender_unavailable(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 발송기 장애에서 멈춤 / 둘째 건에서 장애"""
    for n in (1, 2, 3):
        await add_overdue(session, library_a.id, n)
    sender = ScriptedSender(ACCEPTED, unavailable())
    batch = await _create(session, library_a, sender)
    stopped = await _approve(session, library_a, batch, sender)
    assert await statuses(session, batch.id) == ["sent", "queued", "queued"]
    assert stopped.status == ApprovalStatus.APPROVED
    assert (stopped.can_approve, stopped.can_resume) == (False, True)
    assert len(sender.calls) == 2


async def test_unknown_result(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 발송기 장애에서 멈춤 / 결과를 모름"""
    for n in (1, 2, 3):
        await add_overdue(session, library_a.id, n)
    sender = ScriptedSender(ACCEPTED, TimeoutError())
    batch = await _create(session, library_a, sender)
    stopped = await _approve(session, library_a, batch, sender)
    assert await statuses(session, batch.id) == ["sent", "unknown", "queued"]
    assert stopped.status == ApprovalStatus.APPROVED


async def test_first_failure_keeps_approval(session: AsyncSession, library_a: Tenant) -> None:
    """[library/approval-flow] 승인과 실행 / 밖으로 보내는 종류의 실행 실패"""
    await add_overdue(session, library_a.id, 1)
    sender = ScriptedSender(unavailable())
    batch = await _create(session, library_a, sender)
    await _approve(session, library_a, batch, sender)
    row = await fetch(session, "overdue_message_batches", batch.id)
    assert row["status"] == "approved"
    assert row["approved_by"] == library_a.admin["id"] and row["approved_at"] is not None
    assert row["executed_at"] is None


async def test_resume_sends_only_queued(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 이어서 보내기 / 남은 건만"""
    for n in (1, 2, 3):
        await add_overdue(session, library_a.id, n)
    batch = await _create(session, library_a)
    await _approve(session, library_a, batch, ScriptedSender(ACCEPTED, unavailable()))
    sender = ScriptedSender()
    done = await svc.resume_batch(session, library_a.id, batch.id, sender)
    assert sender.phones == [phone(2), phone(3)]
    assert (done.status, done.counts.sent) == (ApprovalStatus.CONFIRMED, 3)


async def test_resume_after_crash(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 이어서 보내기 / 보내다 꺼진 건"""
    for n in (1, 2):
        await add_overdue(session, library_a.id, n)
    batch = await _create(session, library_a)
    with pytest.raises(asyncio.CancelledError):  # 서버가 꺼지면 요청이 취소된다
        await _approve(session, library_a, batch, ScriptedSender(asyncio.CancelledError()))
    assert await statuses(session, batch.id) == ["sending", "queued"]
    sender = ScriptedSender()
    done = await svc.resume_batch(session, library_a.id, batch.id, sender)
    assert sender.phones == [phone(2)]
    assert await statuses(session, batch.id) == ["unknown", "sent"]
    assert done.status == ApprovalStatus.CONFIRMED


async def test_resume_finished_or_pending(session: AsyncSession, library_a: Tenant, today) -> None:
    """[library/overdue-messages] 이어서 보내기 / 끝난 묶음(승인 전, 날이 지난 묶음도)"""
    await add_overdue(session, library_a.id, 1)
    batch = await _create(session, library_a)
    sender = ScriptedSender()
    with pytest.raises(ConflictError):
        await svc.resume_batch(session, library_a.id, batch.id, sender)
    await _approve(session, library_a, batch, ScriptedSender(unavailable()))
    today(TODAY + timedelta(days=1))
    with pytest.raises(ConflictError):
        await svc.resume_batch(session, library_a.id, batch.id, sender)
    today(TODAY)
    await svc.resume_batch(session, library_a.id, batch.id, ScriptedSender())
    with pytest.raises(ConflictError):
        await svc.resume_batch(session, library_a.id, batch.id, sender)
    assert sender.calls == []


async def test_stale_batch_is_closed(session: AsyncSession, library_a: Tenant, today) -> None:
    """[library/overdue-messages] 지난 날의 멈춘 묶음 / 다음 날 새로 만들기"""
    for n in (1, 2, 3):
        await add_overdue(session, library_a.id, n)
    old = await _create(session, library_a)
    await _approve(session, library_a, old, ScriptedSender(ACCEPTED, unavailable()))
    today(TODAY + timedelta(days=1))
    new = await _create(session, library_a)
    closed = await svc.read_batch(session, library_a.id, old.id)
    assert closed.status == ApprovalStatus.CONFIRMED
    assert await messages(session, old.id) == [
        ("sent", None),
        ("skipped", "expired"),
        ("skipped", "expired"),
    ]
    assert (new.recipient_count, new.excluded.recently_sent) == (2, 1)


# --- 개인정보 ---


async def test_canary(
    session: AsyncSession,
    library_a: Tenant,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """[library/overdue-messages] 발송 기록의 개인정보 / 카나리아 회원"""
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(svc.logger, "disabled", False)  # 마이그레이션의 로그 설정이 꺼 둔 것
    member, _ = await add_overdue(session, library_a.id, 1, **CANARY)
    for n in (2, 3, 4):
        await add_overdue(session, library_a.id, n, member=member)
    values = (CANARY["name"], CANARY["member_number"], CANARY["phone_number"])
    noisy = f"{CANARY['phone_number']} {CANARY['name']}"  # 업체 오류 문구에 번호가 섞인 경우
    responses = [await _create(session, library_a)]
    batch = responses[0]
    sender = ScriptedSender(ACCEPTED, unavailable(noisy))
    responses.append(await _approve(session, library_a, batch, sender))
    for answers in ((REJECTED, RuntimeError(noisy)), ()):
        responses.append(
            await svc.resume_batch(session, library_a.id, batch.id, ScriptedSender(*answers))
        )
    assert await statuses(session, batch.id) == ["sent", "failed", "unknown", "sent"]
    assert CANARY["name"] in sender.calls[0][1]  # 검사가 헛돌지 않는지: 문안에는 있다

    dumped = [r.model_dump_json() for r in responses]
    for table in ("overdue_message_batches", "overdue_messages"):
        rows = await session.execute(text(f"SELECT row_to_json(t)::text FROM {table} t"))
        dumped.extend(row[0] for row in rows)
    blob = " ".join(dumped) + json.dumps([r.getMessage() for r in caplog.records]) + caplog.text
    assert "overdue message" in caplog.text  # 장애는 기록에 남는다
    for value in values:
        assert value not in blob, value


async def test_member_deleted_after_send(session: AsyncSession, library_a: Tenant) -> None:
    """[library/overdue-messages] 발송 기록의 개인정보 / 회원을 지움"""
    member, loan = await add_overdue(session, library_a.id, 1)
    sender = ScriptedSender()
    batch = await _create(session, library_a, sender)
    await _approve(session, library_a, batch, sender)
    await loans_svc.return_loan(session, library_a.id, "S0001")
    await members_svc.delete_member(session, library_a.id, member["id"])
    assert await statuses(session, batch.id) == ["sent"]
    assert (await fetch(session, "loans", loan["id"]))["member_id"] is None


# --- 연습용 발송기 ---


async def test_fake_sender_calls_nothing(
    session: AsyncSession, library_a: Tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """[library/overdue-messages] 연습용 발송기 / 바깥 호출 없음"""
    for n in (1, 2):
        await add_overdue(session, library_a.id, n)
    batch = await _create(session, library_a, FakeSender())

    def blocked(*args, **kwargs):
        raise AssertionError("바깥으로 나가는 연결")

    # DB 연결은 이미 열려 있다. 새 연결만 막는다
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(asyncio.get_running_loop(), "create_connection", blocked)
    done = await _approve(session, library_a, batch, FakeSender())
    assert (done.counts.sent, done.is_practice) == (2, True)
    assert isinstance(current_sender(), FakeSender)


# --- 겹침 (연결을 나눠 실제로 커밋한다) ---


async def _committed(engine, prefix: str, count: int):
    from tests.conftest import _tenant

    async with AsyncSession(engine, expire_on_commit=False) as setup:
        tenant = await _tenant(setup, f"{prefix} 도서관", prefix)
        for n in range(1, count + 1):
            await add_overdue(setup, tenant.id, n)
        await setup.commit()
    return tenant


async def _drop(engine, library_id: int) -> None:
    async with AsyncSession(engine) as cleanup:
        for table in (
            "overdue_message_batches",
            "loans",
            "members",
            "holdings",
            "library_books",
            "staff_sessions",
            "staff_users",
        ):
            await cleanup.execute(
                text(f"DELETE FROM {table} WHERE library_id = :id"), {"id": library_id}
            )
        await cleanup.execute(text("DELETE FROM libraries WHERE id = :id"), {"id": library_id})
        await cleanup.commit()


async def _race(engine, *calls):
    async def run(call):
        async with AsyncSession(engine, expire_on_commit=False) as s:
            return await call(s)

    return await asyncio.gather(*(run(c) for c in calls), return_exceptions=True)


async def test_concurrent_create(engine) -> None:
    """[library/overdue-messages] 진행 중인 묶음은 하나 / 동시에 만들기"""
    tenant = await _committed(engine, "race-create", 2)
    try:
        sender = ScriptedSender()
        results = await _race(
            engine, *[lambda s: svc.create_batch(s, tenant.id, sender) for _ in range(3)]
        )
        assert not [r for r in results if isinstance(r, Exception)]
        async with AsyncSession(engine) as s:
            count = await s.scalar(
                text("SELECT count(*) FROM overdue_message_batches WHERE library_id = :id"),
                {"id": tenant.id},
            )
        assert count == 1
    finally:
        await _drop(engine, tenant.id)


async def test_create_replaced_right_after_commit(engine) -> None:
    """[library/overdue-messages] 진행 중인 묶음은 하나 / 동시에 만들기

    커밋하자마자 다른 요청이 새 묶음으로 바꿔도 먼저 만든 쪽이 오류로 끝나지 않는다.
    """
    tenant = await _committed(engine, "race-replace", 2)
    sender = ScriptedSender()
    replaced: list[int] = []

    class ReplacedAfterCommit(AsyncSession):
        async def commit(self) -> None:
            await super().commit()
            async with AsyncSession(engine, expire_on_commit=False) as other:
                replaced.append((await svc.create_batch(other, tenant.id, sender)).id)

    try:
        async with ReplacedAfterCommit(engine, expire_on_commit=False) as s:
            first = await svc.create_batch(s, tenant.id, sender)
        assert (first.status, first.recipient_count) == (ApprovalStatus.PENDING_APPROVAL, 2)
        assert len(replaced) == 1 and replaced[0] != first.id
    finally:
        await _drop(engine, tenant.id)


async def test_approve_batch_replaced_while_reading(engine) -> None:
    """[library/overdue-messages] 진행 중인 묶음은 하나 / 새 묶음이 대신함 (승인이 읽는 사이)"""
    tenant = await _committed(engine, "race-read", 2)
    sender = ScriptedSender()

    class ReplacedAfterRead(AsyncSession):
        replaced = False

        async def scalar(self, *args, **kwargs):
            found = await super().scalar(*args, **kwargs)
            if not self.replaced:
                self.replaced = True
                async with AsyncSession(engine, expire_on_commit=False) as other:
                    await svc.create_batch(other, tenant.id, sender)
            return found

    try:
        async with AsyncSession(engine, expire_on_commit=False) as s:
            batch = await svc.create_batch(s, tenant.id, sender)
        async with ReplacedAfterRead(engine, expire_on_commit=False) as s:
            with pytest.raises(NotFoundError):
                await svc.approve_batch(s, tenant.id, batch.id, tenant.admin["id"], sender)
        assert sender.phones == []
    finally:
        await _drop(engine, tenant.id)


async def test_concurrent_approve(engine) -> None:
    """[library/overdue-messages] 한 건은 한 번만 / 겹친 승인"""
    tenant = await _committed(engine, "race-approve", 3)
    try:
        sender = ScriptedSender(delay=0.01)
        async with AsyncSession(engine, expire_on_commit=False) as s:
            batch = await svc.create_batch(s, tenant.id, sender)

        async def approve(s):
            return await svc.approve_batch(s, tenant.id, batch.id, tenant.admin["id"], sender)

        results = await _race(engine, approve, approve)
        assert sum(isinstance(r, ConflictError) for r in results) == 1, results
        assert sorted(sender.phones) == [phone(1), phone(2), phone(3)]
    finally:
        await _drop(engine, tenant.id)


async def test_resume_while_sending(engine) -> None:
    """[library/overdue-messages] 한 건은 한 번만 / 보내는 중 이어서 보내기"""
    tenant = await _committed(engine, "race-resume", 4)
    try:
        sender = ScriptedSender(delay=0.03)
        async with AsyncSession(engine, expire_on_commit=False) as s:
            batch = await svc.create_batch(s, tenant.id, sender)

        async def resume(s):
            await sender.started.wait()  # 첫 건을 보내는 중까지 기다린다
            return await svc.resume_batch(s, tenant.id, batch.id, sender)

        results = await _race(
            engine,
            lambda s: svc.approve_batch(s, tenant.id, batch.id, tenant.admin["id"], sender),
            resume,
        )
        assert not [r for r in results if isinstance(r, Exception)], results
        assert sorted(sender.phones) == [phone(n) for n in (1, 2, 3, 4)]
        async with AsyncSession(engine) as s:
            done = await svc.read_batch(s, tenant.id, batch.id)
            # 원래 보내기가 나중에 결과를 적어 unknown을 고친다
            assert (done.status, done.counts.sent) == (ApprovalStatus.CONFIRMED, 4)
    finally:
        await _drop(engine, tenant.id)
