"""운영자 현황판의 전국 인기 도서: 저장된 상태와 갱신. 현황판에서 데이터를 바꾸는 것은 이것뿐이다.

순위 목록(도서명, ISBN, 순위)은 내지 않고 묶음마다 권수와 받은 날짜만 낸다. 갱신은 운영자 층의
`app/central/popular_loans.py`가 하고, 여기서는 하루 한 번 규칙과 이유마다의 문구만 정한다.
"""

from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.central import popular_loans
from app.central.external.data4library.client import Data4LibraryClient
from app.central.external.http import SourceStopped, StopReason
from app.core import clock
from app.core.errors import ConflictError, UnavailableError
from app.operator.schemas import PopularGroup

KEPT = "이전 순위를 그대로 써요."
STOP_MESSAGES = {
    StopReason.RATE_LIMITED: f"정보나루의 하루 호출 한도를 넘었어요. 내일 다시 눌러 주세요. {KEPT}",
    StopReason.AUTH_FAILED: f"정보나루가 인증키를 받아 주지 않아요. 키를 확인해 주세요. {KEPT}",
    StopReason.UPSTREAM_UNAVAILABLE: f"정보나루가 답하지 않아요. 잠시 뒤 다시 눌러 주세요. {KEPT}",
}
NO_KEY = f"서버에 정보나루 키(LIBRARY_BIGDATA_KEY)가 없어요. {KEPT}"
TOO_FEW = f"정보나루가 순위를 일부만 보냈어요. 잠시 뒤 다시 눌러 주세요. {KEPT}"
RUNNING = "이미 받는 중이에요. 잠시 뒤 [새로 고침]을 눌러 주세요."
RECEIVED_TODAY = "오늘 이미 받았어요. 내일부터 다시 받을 수 있어요."


def _groups(found: Sequence[popular_loans.GroupStatus]) -> list[PopularGroup]:
    today = clock.today()
    return [
        PopularGroup(
            age_group=group.age_group,
            count=group.count,
            received_on=group.received_on,
            days_since=(today - group.received_on).days,
        )
        for group in found
    ]


async def popular_status(session: AsyncSession) -> list[PopularGroup]:
    return _groups(await popular_loans.status(session))


async def refresh_popular(
    session: AsyncSession, client: Data4LibraryClient | None
) -> list[PopularGroup]:
    """순위를 한 번 갱신한다. client가 None이면 키가 없는 서버다."""
    if client is None:
        raise UnavailableError(NO_KEY)
    try:
        return _groups(await popular_loans.refresh(session, client, once_a_day=True))
    except popular_loans.RefreshRunning:
        raise ConflictError(RUNNING) from None
    except popular_loans.ReceivedToday:
        raise ConflictError(RECEIVED_TODAY) from None
    except SourceStopped as exc:
        raise UnavailableError(STOP_MESSAGES[exc.reason]) from None
    except popular_loans.TooFewBooks:
        raise UnavailableError(TOO_FEW) from None
