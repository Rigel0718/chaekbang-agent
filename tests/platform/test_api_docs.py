"""[platform/app-settings] API 설명서 켜기: 켠·끈 설정으로 만든 서버의 설명서 경로."""

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.library.api import auth
from app.main import api_docs_paths

DOC_PATHS = ["/docs", "/redoc", "/openapi.json"]


def _client(enabled: bool) -> AsyncClient:
    settings = Settings(_env_file=None, database_url="postgresql+asyncpg://unused")
    settings.api_docs_enabled = enabled
    server = FastAPI(**api_docs_paths(settings))
    server.include_router(auth.router)
    return AsyncClient(transport=ASGITransport(app=server), base_url="http://test")


@pytest.mark.parametrize("path", DOC_PATHS)
async def test_docs_open_when_enabled(path: str) -> None:
    """[platform/app-settings] API 설명서 켜기 / 켠 설정"""
    async with _client(True) as client:
        assert (await client.get(path)).status_code == 200


@pytest.mark.parametrize("path", DOC_PATHS)
async def test_docs_closed_when_disabled(path: str) -> None:
    """[platform/app-settings] API 설명서 켜기 / 끈 설정"""
    async with _client(False) as client:
        assert (await client.get(path)).status_code == 404
        assert (await client.get("/auth/me")).status_code == 401
