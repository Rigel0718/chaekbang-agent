"""파일로 도서를 등록하는 테스트 도우미."""

import csv
import io

from httpx import AsyncClient

URL = "/registration-candidates"


def csv_bytes(*rows: list, encoding: str = "utf-8") -> bytes:
    buffer = io.StringIO()
    csv.writer(buffer).writerows(rows)
    return buffer.getvalue().encode(encoding)


async def import_file(client: AsyncClient, *rows: list) -> dict:
    """파일을 올리고 외부 확인 없이 입력한 정보로 모두 등록한다. 올린 결과의 수를 돌려준다."""
    files = {"file": ("books.csv", csv_bytes(*rows), "text/csv")}
    added = await client.post(f"{URL}/file", files=files)
    assert added.status_code == 201, added.text
    waiting = await client.get(URL, params={"group": "waiting", "limit": 100})
    for candidate in waiting.json()["items"]:
        chosen = await client.post(f"{URL}/{candidate['id']}/choice", json={"isbn": None})
        assert chosen.status_code == 200, chosen.text
    registered = await client.post(f"{URL}/register")
    assert registered.status_code == 200, registered.text
    assert registered.json()["registered"] == added.json()["added"]
    return added.json()
