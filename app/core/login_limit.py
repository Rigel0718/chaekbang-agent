"""로그인 연속 실패 제한. 직원 로그인과 운영자 로그인이 따로 하나씩 쓴다.

같은 로그인 아이디의 시도가 첫 시도부터 15분 안에 5번이 되면 15분 동안 막는다. 시도는
계정을 읽기 전에 세고(동시에 보낸 요청이 모두 검사를 지나가지 않게), 로그인에 성공하면 그
아이디의 기록을 지운다. 그래서 결과는 "실패만 센다"와 같다. 없는 아이디도 똑같이 세어
막힘으로 계정이 있는지 드러나지 않는다.

기록은 이 프로세스의 메모리에만 둔다(앱 워커는 하나다). 서버를 다시 켜면 사라진다. 워커를
늘리면 기록이 나뉘므로 DB로 옮겨야 한다. 기한이 지난 칸은 지우고, 칸 수에 상한을 둔다.
"""

from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.core import clock
from app.core.errors import LimitExceededError

LOCKED_MESSAGE = "로그인을 여러 번 실패해서 잠시 막았어요. 15분 뒤에 다시 해 주세요."

MAX_FAILURES = 5
WINDOW = timedelta(minutes=15)
LOCK = timedelta(minutes=15)
MAX_ENTRIES = 10_000


@dataclass
class _Entry:
    first_at: datetime
    count: int = 0
    locked_until: datetime | None = None


class LoginLimiter:
    def __init__(
        self,
        *,
        max_failures: int = MAX_FAILURES,
        window: timedelta = WINDOW,
        lock: timedelta = LOCK,
        max_entries: int = MAX_ENTRIES,
    ) -> None:
        self._max_failures = max_failures
        self._window = window
        self._lock = lock
        self._max_entries = max_entries
        # 손댄 순서대로 둔다. 앞쪽이 가장 오래 손대지 않은 칸이다.
        self._entries: OrderedDict[str, _Entry] = OrderedDict()

    def _expired(self, entry: _Entry, now: datetime) -> bool:
        if entry.locked_until is not None:
            return now >= entry.locked_until
        return now >= entry.first_at + self._window

    def _live(self, login_id: str, now: datetime) -> _Entry | None:
        entry = self._entries.get(login_id)
        if entry is not None and self._expired(entry, now):
            del self._entries[login_id]
            return None
        return entry

    def is_locked(self, login_id: str) -> bool:
        entry = self._live(login_id, clock.now())
        return entry is not None and entry.locked_until is not None

    def check(self, login_id: str) -> None:
        """막힌 아이디면 LimitExceededError. 기록을 늘리지 않는다."""
        if self.is_locked(login_id):
            raise LimitExceededError(LOCKED_MESSAGE)

    def record_attempt(self, login_id: str) -> None:
        """시도 하나를 센다. 횟수가 상한에 닿으면 지금부터 막는다."""
        now = clock.now()
        self._drop_expired(now)
        entry = self._live(login_id, now)
        if entry is None:
            entry = _Entry(first_at=now)
            self._entries[login_id] = entry
        entry.count += 1
        if entry.count >= self._max_failures and entry.locked_until is None:
            entry.locked_until = now + self._lock
        self._entries.move_to_end(login_id)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)

    def clear(self, login_id: str) -> None:
        self._entries.pop(login_id, None)

    def reset(self) -> None:
        """모든 기록을 지운다(테스트용)."""
        self._entries.clear()

    def ids(self) -> list[str]:
        """기록이 있는 아이디, 오래 손대지 않은 순서(테스트용)."""
        return list(self._entries)

    def __len__(self) -> int:
        return len(self._entries)

    def _drop_expired(self, now: datetime) -> None:
        while self._entries:
            login_id, entry = next(iter(self._entries.items()))
            if not self._expired(entry, now):
                break
            del self._entries[login_id]


STAFF_LOGIN_LIMITER = LoginLimiter()
OPERATOR_LOGIN_LIMITER = LoginLimiter()
