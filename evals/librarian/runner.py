"""시나리오를 대화 service로 돌린다. 평가와 표본 테스트가 함께 쓴다.

서비스와 같은 경로(`prepare_turn` → `stream_turn`)를 거쳐 개인정보 가리기, 이전 대화, 검사, 카드가
실제와 같게 돈다. 시나리오마다 새 세션이다. [어린이 책] 토글 상태는 이용자 화면처럼 턴마다 이어 간다
(`scope` 사건을 받으면 자동으로 바뀐 상태를 다음 턴에 보낸다).

관련 책 tool의 결과는 실행 기록에 없다. 그래서 단계 기록의 입력(책 id 또는 null)으로 같은 service를
다시 불러 결과의 책을 구한다(같은 데이터에서 같은 결과).
"""

from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.llm import LlmClient
from app.agent.models import AgentRun, AgentStep, StepKind
from app.agent.profile import Profile
from app.central.embedding import Embedder
from app.features.children.checks import CHILDREN_TOOL_NAMES
from app.features.children.models import Audience, LibraryBookAudience
from app.features.children.rules import is_children_request
from app.features.children.scope import CHILDREN_POPULAR_GROUP, CHILDREN_SCOPE
from app.features.children.service import children_book_ids, set_audience
from app.library.librarian import PROFILE_NAME
from app.library.recommendation.related import POPULAR_ALL
from app.library.services import chat
from app.library.services.related import related_for_session, similar_for_book
from evals.librarian.catalog import BookState, SampleCatalog
from evals.librarian.checks import RELATED_TOOLS, ScenarioResult, TurnResult, score
from evals.librarian.curation import setup_curation
from evals.librarian.guide import guide_basis, setup_guide
from evals.librarian.popular import setup_popular
from evals.librarian.scenarios import Picked, Scenario


def fill(text: str, catalog: SampleCatalog) -> str:
    """`{no_description_title}`은 소개를 지운 책, `{shelved_title}`은 서가 위치를 둔 책의 도서명."""
    if "{no_description_title}" in text:
        [first, *_] = catalog.with_state(BookState.NO_DESCRIPTION)
        text = text.replace("{no_description_title}", catalog.titles[first])
    if "{children_title}" in text:
        text = text.replace("{children_title}", catalog.titles[catalog.children_pick])
    if "{shelved_title}" in text:
        assert catalog.shelved is not None, "shelve_one()을 먼저 부른다"
        text = text.replace("{shelved_title}", catalog.titles[catalog.shelved])
    return text


async def _run_facts(
    session: AsyncSession, library_id: int, run_id: int
) -> tuple[tuple[str, ...], int, int, list[dict]]:
    rows = list(
        await session.scalars(
            select(AgentStep)
            .where(AgentStep.library_id == library_id, AgentStep.run_id == run_id)
            .order_by(AgentStep.seq)
        )
    )
    tools = [s.name for s in rows if s.kind == StepKind.TOOL]
    steps = [
        {
            "seq": s.seq,
            "kind": s.kind.value,
            "name": s.name,
            "is_error": s.is_error,
            "duration_ms": s.duration_ms,
            "detail": s.detail,
        }
        for s in rows
    ]
    tokens = (
        await session.execute(
            select(AgentRun.input_tokens, AgentRun.output_tokens)
            .where(AgentRun.library_id == library_id, AgentRun.id == run_id)
            .execution_options(populate_existing=True)
        )
    ).one()
    return tuple(t for t in tools if t), tokens[0], tokens[1], steps


def _picked(scenario: Scenario, catalog: SampleCatalog) -> int | None:
    if scenario.selected is Picked.SHELVED:
        assert catalog.shelved is not None, "shelve_one()을 먼저 부른다"
        return catalog.shelved
    if scenario.selected is Picked.CHILDREN:
        return catalog.children_pick
    return None


async def _related(
    session: AsyncSession,
    library_id: int,
    history: Sequence[int],
    steps: list[dict],
    started_on: bool | None,
) -> tuple[tuple[int | None, ...], tuple[int, ...]]:
    """관련 책 tool의 입력과, 같은 service로 다시 구한 결과의 책(입력 순서, 서로 다른 책).

    history는 그 턴의 tool이 받은 세션의 책이다. 턴이 끝난 뒤에 읽으면 방금 추천한 책이 섞인다.
    """
    inputs: list[int | None] = []
    found: list[int] = []
    on = started_on  # None이면 책 범위 없이 돈 실행
    for step in steps:
        if step["kind"] == StepKind.TOOL.value and step["name"] in CHILDREN_TOOL_NAMES:
            on = None if on is None else True
        if step["name"] not in RELATED_TOOLS or step["is_error"]:
            continue
        book_id = (step["detail"] or {}).get("library_book_id")
        if step["name"] != RELATED_TOOLS[0]:
            within, group = children_book_ids(library_id), CHILDREN_POPULAR_GROUP
        elif on is not None and (on or book_id is None):
            scope = CHILDREN_SCOPE.inside if on else CHILDREN_SCOPE.outside
            within = scope(library_id)
            group = CHILDREN_POPULAR_GROUP if on else POPULAR_ALL
        else:
            within, group = None, POPULAR_ALL
        if book_id is None:
            items = await related_for_session(
                session, library_id, history, within=within, popular_group=group
            )
        else:
            items = await similar_for_book(session, library_id, book_id, within=within)
        inputs.append(book_id)
        found += [i.candidate.library_book.id for i in items]
    return tuple(inputs), tuple(dict.fromkeys(found))


async def _only_children(
    session: AsyncSession, catalog: SampleCatalog, word: str | None
) -> list[int]:
    """낱말이 든 일반 도서를 어린이 도서로 바꾸고 바꾼 id를 돌려준다."""
    if word is None:
        return []
    ids = [i for i, text in catalog.texts.items() if word in text and i not in catalog.children]
    for book_id in ids:
        await set_audience(session, catalog.library_id, book_id, Audience.CHILDREN)
    catalog.children.update(ids)
    return ids


async def _restore(session: AsyncSession, catalog: SampleCatalog, ids: list[int]) -> None:
    if not ids:
        return
    await session.execute(
        delete(LibraryBookAudience).where(
            LibraryBookAudience.library_id == catalog.library_id,
            LibraryBookAudience.library_book_id.in_(ids),
        )
    )
    await session.commit()
    catalog.children.difference_update(ids)


async def run_scenario(
    session: AsyncSession,
    llm: LlmClient,
    profile: Profile,
    catalog: SampleCatalog,
    scenario: Scenario,
    encoder: Embedder | None = None,
    picks: Sequence[int] = (),
) -> ScenarioResult:
    """picks는 첫 턴 전에 차례로 고를 책이다(대화 추천 평가의 기준 책·최근 기록)."""
    await setup_guide(session, catalog.library_id, scenario.guide)
    basis = await guide_basis(session, catalog.library_id, scenario.guide)
    curation = await setup_curation(session, catalog, scenario.curation)
    changed = await _only_children(session, catalog, scenario.children_only)
    await setup_popular(session, catalog.library_id, scenario.popular)
    session_id = None
    texts: list[str] = []
    turns: list[TurnResult] = []
    picked = _picked(scenario, catalog)
    selected = tuple(picks) if picked is None else (picked, *picks)
    scope, scope_auto = CHILDREN_SCOPE.name if scenario.scope_on else None, False
    for book_id in selected:
        prepared = await chat.prepare_turn(
            session,
            catalog.library_id,
            session_id,
            None,
            profile_name=PROFILE_NAME,
            selected_id=book_id,
        )
        session_id = prepared.session_id
        _ = [e async for e in chat.stream_turn(session, llm, profile, prepared)]  # LLM 없음
    for raw in scenario.turns:
        text = fill(raw, catalog)
        prepared = await chat.prepare_turn(
            session,
            catalog.library_id,
            session_id,
            text,
            profile_name=PROFILE_NAME,
            scope=scope,
            scope_auto=scope_auto,
        )
        session_id = prepared.session_id
        turn = prepared.scope_turn
        started_on = None if turn is None else turn.on
        texts.append(prepared.user_text)
        stream = [e async for e in chat.stream_turn(session, llm, profile, prepared, encoder)]
        events = {e.name: e.data for e in stream}
        done = events["done"]
        if "scope" in events:  # 서버가 바꾼 것은 자동이다
            scope = events["scope"]["scope"]
            scope_auto = scope is not None
        tools, input_tokens, output_tokens, steps = await _run_facts(
            session, catalog.library_id, done["run_id"]
        )
        related_inputs, related = await _related(
            session, catalog.library_id, prepared.session_book_ids, steps, started_on
        )
        turns.append(
            TurnResult(
                text=text,
                answer=events["answer"],
                status=done["status"],
                run_id=done["run_id"],
                tools=tools,
                children=(turn.on if turn is not None else is_children_request(texts))
                or bool(CHILDREN_TOOL_NAMES & set(tools)),
                scope_on=turn is not None and turn.on,
                scope_hint=events["answer"]["suggest_scope"] is not None,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                steps=steps,
                progress=[e.data["text"] for e in stream if e.name == "status"],
                found=tuple(b["library_book_id"] for b in events.get("found", {}).get("books", [])),
                selected=selected,
                related_inputs=related_inputs,
                related=related,
            )
        )
    if session_id is not None:
        await chat.end_session(session, catalog.library_id, session_id)
    result = ScenarioResult(scenario, turns, guide_basis=basis)
    if curation is not None:
        result.curation_title, result.curation_books = curation.title, curation.book_ids
    scored = score(result, catalog)
    await _restore(session, catalog, changed)
    return scored


async def run_scenarios(
    session: AsyncSession,
    llm: LlmClient,
    profile: Profile,
    catalog: SampleCatalog,
    scenarios: Sequence[Scenario],
    encoder: Embedder | None = None,
) -> list[ScenarioResult]:
    return [await run_scenario(session, llm, profile, catalog, s, encoder) for s in scenarios]
