"""표본으로 전국 인기 평가 시나리오의 준비를 본다(가짜 LLM)."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.children.scope import CHILDREN_POPULAR_GROUP, CHILDREN_SCOPE
from app.features.children.tools import children_extension
from app.library.librarian import build_librarian_profile
from app.library.recommendation.related import POPULAR_ALL
from app.library.services.related import related_for_session
from app.main import app  # noqa: F401 - 서버와 같은 책 범위를 등록한다
from evals.librarian.catalog import SampleCatalog
from evals.librarian.popular import setup_popular
from evals.librarian.runner import run_scenario
from evals.librarian.scenarios import SCENARIOS
from tests.agent.fakes import FakeLlm
from tests.library.librarian_helpers import submit
from tests.library.test_related_tool import related


@pytest.mark.parametrize("scenario_id", ["related-anything", "related-anything-children"])
async def test_popular_scenarios(
    session: AsyncSession, catalog: SampleCatalog, scenario_id: str
) -> None:
    """[agent/librarian] 관련 책 tool / 대출 기록이 없는 도서관 (평가 준비와 판정)"""
    [scenario] = [s for s in SCENARIOS if s.id == scenario_id]
    on = scenario.scope_on
    scope = CHILDREN_SCOPE.inside if on else CHILDREN_SCOPE.outside
    await setup_popular(session, catalog.library_id, stored=True)
    items = await related_for_session(
        session,
        catalog.library_id,
        [],
        within=scope(catalog.library_id),
        popular_group=CHILDREN_POPULAR_GROUP if on else POPULAR_ALL,
    )
    books = [item.candidate.library_book.id for item in items]
    assert len(books) == 5
    assert all((book_id in catalog.children) == on for book_id in books)
    llm = FakeLlm([related(None), submit("이 책들 어때요?", *books[:4])])
    profile = build_librarian_profile((children_extension(),))
    result = await run_scenario(session, llm, profile, catalog, scenario)
    assert result.expectation_met, result.last
    assert not any(result.violations.values())
    assert result.last.related_inputs == (None,)
    assert result.last.related == tuple(books)
