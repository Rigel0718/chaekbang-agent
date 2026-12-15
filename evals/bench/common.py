"""벤치용 도서 실행들이 함께 쓰는 조각: 파일 위치, 종료 코드, 정보나루 client 만들기."""

import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx

from app.central.external.data4library.client import Data4LibraryClient
from app.central.external.data4library.definitions import REQUEST_TIMEOUT_SECONDS
from app.core.config import get_settings

DATA_DIR = Path(__file__).parent / "data"
LIBRARIES_NAME = "libraries.json"
ITEMS_NAME = "items"
DEFAULT_STAGE = "s"

EXIT_OK = 0
EXIT_PRECONDITION = 1
EXIT_STOPPED = 2

KEY_NAME = "LIBRARY_BIGDATA_KEY"


def plan_name(stage: str) -> str:
    return f"plan_{stage}.json"


def api_key() -> str:
    """정보나루 인증키. 없으면 빈 문자열이다. 값은 출력하지 않는다."""
    key = get_settings().library_bigdata_key
    return key.get_secret_value() if key else ""


@asynccontextmanager
async def data4library(key: str) -> AsyncIterator[Data4LibraryClient]:
    async with httpx.AsyncClient(
        base_url=get_settings().data4library_base_url, timeout=REQUEST_TIMEOUT_SECONDS
    ) as http:
        yield Data4LibraryClient(http, key)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, content: Any) -> None:
    """임시 파일에 쓴 뒤 바꿔 넣는다. 쓰다 멈춰도 반쯤 쓴 파일이 남지 않는다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(content, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temporary, path)
