"""벤치 평가: uv run python -m evals.bench_eval search|admin|chat [--library-code 코드] [--dry-run]

벤치용 DB(`chaekbang_bench`)의 평가 기관 둘(일원1동 `11134717`, 글혜윰 `148075`)로 돈다.
- search: 도서명·저자 찾기 평가(LLM 없음). `--sample N`(기본 100)
- admin: 운영 분석 평가(LLM 호출). 질문 13개 × 기관
- chat: 대화 추천 규칙 검사(LLM 호출, 임베딩 서버 필요). 약 20개 × 기관

LLM을 부르는 둘은 `--dry-run`으로 턴 수를 먼저 센다(LLM client를 만들지 않고 결과도 쓰지 않는다).
평가 하나는 한 트랜잭션 안에서 돌고 되돌린다. 끝나면 새 연결로 평가 기관의 실행 기록·대화 세션·
큐레이션·구매 요청서·희망도서 행을 다시 센다. 결과는 `evals/bench_eval/data/runs/`(저장소에서 뺀
폴더)다. 종료 코드: 0 완료, 1 전제 조건·남은 행·틀린 항목(admin)·규칙 위반(chat).
"""

import argparse
import asyncio
import json
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import httpx
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from evals.admin_agent.__main__ import rollback_session
from evals.bench.load import BENCH_DATABASE, DB_HINT, WrongDatabaseError, bench_url
from evals.bench_eval import admin, chat, search
from evals.bench_eval.common import (
    EVAL_CODES,
    EXIT_FAILED,
    EXIT_OK,
    Basis,
    BenchEvalError,
    check_codes,
    check_loan_dates,
    count_fresh,
    eval_libraries,
    fixed_clock,
    leftover_line,
    read_basis,
    run_dir,
)

QUERY_VECTORS = Path(__file__).parent / "data" / "query_vectors.json"


def _write_json(path: Path, body) -> None:
    path.write_text(json.dumps(body, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


async def prepare(url: str, codes: Sequence[str], basis: Basis) -> dict[str, int]:
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with AsyncSession(engine) as session:
            libraries = await eval_libraries(session, codes)
            await check_loan_dates(session, list(libraries.values()), basis.today)
            return libraries
    finally:
        await engine.dispose()


async def run_search(
    url: str, libraries: dict[str, int], basis: Basis, size: int
) -> tuple[int, list[str], Path | None]:
    started = time.monotonic()
    async with rollback_session(url) as session:
        reports = [
            await search.evaluate_library(session, code, i, size=size, seed=basis.seed)
            for code, i in libraries.items()
        ]
    out = run_dir("search")
    text = search.write_report(out, basis, reports, time.monotonic() - started)
    return EXIT_OK, [text, f"결과: {out}"], out


async def run_admin(
    url: str, libraries: dict[str, int], basis: Basis, model: str | None, dry_run: bool
) -> tuple[int, list[str], Path | None]:
    from app.features.children.analytics import admin_extension
    from app.library.admin_agent import PROFILE_VERSION, build_admin_profile
    from evals.admin_agent.fixture import EvalLibraries
    from evals.admin_agent.runner import run_scenario
    from evals.bench_eval.answers import compute

    if dry_run:
        return EXIT_OK, admin.preview(libraries), None
    from app.agent.openai_client import OpenAiClient

    settings = get_settings()
    llm = OpenAiClient(settings.model_copy(update={"llm_model": model}) if model else settings)
    out = run_dir("admin", llm.model)
    out.mkdir(parents=True, exist_ok=True)
    profile = build_admin_profile((admin_extension(),))  # 서버(`app/main.py`)와 같은 조립
    rows: list[admin.Row] = []
    async with rollback_session(url) as session:
        with fixed_clock(basis):
            for code, library_id in libraries.items():
                answers = await compute(session, library_id, basis.today)
                targets = EvalLibraries(analysis_id=library_id, titles={})
                for item in admin.build_scenarios(code, answers, basis.today):
                    turn = await run_scenario(session, llm, profile, targets, item.scenario)
                    result = admin.score_bench(item, turn)
                    row = admin.Row(item, turn, result, admin.mismatches(item, turn))
                    rows.append(row)
                    _write_json(
                        out / f"{len(rows):02d}-{item.scenario.id}.json",
                        admin.record(len(rows), row),
                    )
                    print(
                        f"[{len(rows)}] {admin.row_line(row)}\n    답: {turn.message}", flush=True
                    )
    text = (
        "\n".join(admin.summary_lines(admin.head_lines(basis, llm.model, PROFILE_VERSION), rows))
        + "\n"
    )
    (out / "summary.md").write_text(text, encoding="utf-8")
    code = EXIT_OK if all(r.result.passed for r in rows) else EXIT_FAILED
    return code, [text, f"결과: {out}"], out


async def run_chat(
    url: str, libraries: dict[str, int], basis: Basis, model: str | None, dry_run: bool
) -> tuple[int, list[str], Path | None]:
    if dry_run:
        async with rollback_session(url) as session:
            return EXIT_OK, await chat.preview(session, libraries, basis.seed), None

    from app.agent.openai_client import OpenAiClient
    from app.central.embedding import EmbeddingError, GuardedEmbedder
    from app.central.external.tei import TeiEmbedder
    from app.features.children.scope import CHILDREN_SCOPE
    from app.features.children.service import related_scope as children_related_scope
    from app.features.children.tools import children_extension
    from app.library.hooks import register_book_scope, register_related_scope
    from app.library.librarian import PROFILE_VERSION, build_librarian_profile
    from evals.bench.search import vector_count
    from evals.bench_eval.catalog import load_bench_catalog
    from evals.conversation.capture import Capture, capturing
    from evals.librarian.runner import run_scenario
    from evals.recommendation.cache import CachedEmbedder

    settings = get_settings()
    http = httpx.AsyncClient(
        base_url=settings.embedding_base_url, timeout=settings.embedding_timeout_seconds
    )
    try:
        encoder = CachedEmbedder(TeiEmbedder(http), QUERY_VECTORS)
        try:
            await encoder.check()
        except EmbeddingError as exc:
            return (
                EXIT_FAILED,
                [
                    f"임베딩 서버가 필요합니다({exc.failure.value}). "
                    "`docker compose --profile embedding up -d embedder`"
                ],
                None,
            )
        queries = GuardedEmbedder(
            encoder,
            timeout=settings.embedding_query_timeout_seconds,
            pause=settings.embedding_query_pause_seconds,
        )
        llm = OpenAiClient(settings.model_copy(update={"llm_model": model}) if model else settings)
        out = run_dir("chat", llm.model)
        register_related_scope(children_related_scope)  # 서버를 거치지 않는 진입점의 기능 등록
        register_book_scope(CHILDREN_SCOPE)
        capture = Capture()
        profile = capturing(build_librarian_profile((children_extension(),)), capture)
        runs: list[chat.ItemRun] = []
        async with rollback_session(url) as session:
            for code, library_id in libraries.items():
                if not await vector_count(session, library_id, settings.embedding_model):
                    missing = f"{code}: 설정 모델({settings.embedding_model})의 벡터가 없습니다"
                    return EXIT_FAILED, [missing], None
            out.mkdir(parents=True, exist_ok=True)
            with fixed_clock(basis):
                for code, library_id in libraries.items():
                    bench = await load_bench_catalog(session, library_id)
                    for item in chat.build_items(code, bench, basis.seed):
                        capture.take()
                        result = await run_scenario(
                            session,
                            llm,
                            profile,
                            bench.catalog,
                            item.scenario,
                            queries,
                            picks=list(item.picks),
                        )
                        run = chat.item_run(item, result, capture.take(), bench)
                        runs.append(run)
                        _write_json(out / f"{len(runs):02d}-{run.id}.json", chat.record(run))
                        print(
                            f"[{len(runs)}] {run.id}: {run.status}, 카드 {len(run.cards)}, "
                            f"tool {[c['name'] for c in run.calls]}, "
                            f"위반 {run.violations or '없음'}",
                            flush=True,
                        )
    finally:
        await http.aclose()
    head = [
        f"벤치 대화 추천 규칙 검사. {basis.head()}. 모델 {llm.model}, "
        f"프로필 librarian {PROFILE_VERSION}.",
        "어울림 라벨 없이 규칙 위반·말투·어린이 판단만 본다. 답 문장은 저장하지 않는다.",
        f"질의 새로 인코딩 {encoder.encoded}, 질의 인코딩 실패 {queries.failures}",
    ]
    text = "\n".join(chat.summary_lines(head, runs)) + "\n"
    (out / "summary.md").write_text(text, encoding="utf-8")
    return chat.exit_code(runs), [text, f"결과: {out}"], out


async def execute(args: argparse.Namespace) -> int:
    codes = tuple(args.library_code or EVAL_CODES)
    url = bench_url(get_settings().database_url)
    try:
        check_codes(codes)
        basis = read_basis()
        libraries = await prepare(url, codes, basis)
        before = await count_fresh(url, list(libraries.values()), BENCH_DATABASE)
        print(f"{args.command}: {basis.head()}, 기관 {', '.join(codes)}", flush=True)
        if args.command == "search":
            code, lines, out = await run_search(url, libraries, basis, args.sample)
        elif args.command == "admin":
            code, lines, out = await run_admin(url, libraries, basis, args.model, args.dry_run)
        else:
            code, lines, out = await run_chat(url, libraries, basis, args.model, args.dry_run)
        after = await count_fresh(url, list(libraries.values()), BENCH_DATABASE)
    except (BenchEvalError, WrongDatabaseError) as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_FAILED
    except (OSError, TimeoutError, DBAPIError) as exc:
        print(f"벤치용 DB에 연결할 수 없습니다 ({type(exc).__name__}). {DB_HINT}", file=sys.stderr)
        return EXIT_FAILED
    clean, line = leftover_line(before, after)
    if out is not None:
        with (out / "summary.md").open("a", encoding="utf-8") as summary:
            summary.write(f"\n{line}\n")
    print("\n".join(lines))
    print(line)
    return code if clean else EXIT_FAILED


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m evals.bench_eval")
    parser.add_argument("command", choices=("search", "admin", "chat"))
    parser.add_argument(
        "--library-code", action="append", help=f"평가 기관 코드(여러 번). 없으면 {EVAL_CODES}"
    )
    parser.add_argument("--dry-run", action="store_true", help="LLM 없이 턴 수만 센다(admin, chat)")
    parser.add_argument("--model", help="LLM 모델. 없으면 기본 모델")
    parser.add_argument(
        "--sample", type=int, default=search.DEFAULT_SAMPLE, help="검색 평가 표본 권수(기관마다)"
    )
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    return asyncio.run(execute(parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
