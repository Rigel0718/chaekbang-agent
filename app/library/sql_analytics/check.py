"""분석 SQL 검사(허용 목록). DB를 모르고 view 목록(`Catalog`)만 받는다.

순서와 거절 종류(`Reason`):

1. 파싱 실패 → `syntax`
2. 문장이 하나가 아님 → `multiple_statements`
3. 맨 위가 SELECT(WITH·UNION 포함)가 아니거나, 트리 어디든 쓰기·DDL·명령·`SELECT INTO`·
   `FOR UPDATE` → `not_select`
4. 읽는 표가 `analytics` 스키마의 view가 아님(스키마를 적지 않으면 `analytics`로 본다. CTE 이름은
   표가 아니다) → `table`
5. 허용 목록 밖의 함수 → `function`
6. 맨 바깥 결과에 회원 id가 집계 밖에서 나오거나 회원 id로 묶음 → `member_row`. 안쪽 질의에서는 된다

통과하면 실행할 SQL을 돌려준다. 검사한 트리에서 다시 만든 SQL이고 표마다 `analytics.`를 붙인다
(검사한 것과 실행하는 것이 같게). `current_date`는 코드가 정한 오늘(기관 시간대의 `clock.today()`)
날짜 값으로 바꾼다. DB의 `current_date`는 DB 시간대의 날짜라 기관의 오늘과 다를 수 있고, 평가는
오늘을 고정한다. 회원 id는 회원 view의 `id`와 대출 view의 `member_id`다. 열 이름이
바뀌어도 쫓아가도록 sqlglot의 `qualify`로 `*`와 별칭을 풀고 질의 범위마다 회원 id가 그대로 나가는
출력 열을 센다. `min(member_id)`처럼 집계 안의 값은 막지 않는다(design 위험 항목).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, build_scope

SCHEMA = "analytics"
DIALECT = "postgres"
SQL_LIMIT = 2000

# view 이름 → 칸 이름들. DB의 `analytics` 스키마에서 읽는다(`catalog.py`)
Catalog = Mapping[str, tuple[str, ...]]

# 회원 id인 칸: (view, 칸)
MEMBER_COLUMNS = {("loans", "member_id"), ("members", "id")}


class Reason(StrEnum):
    SYNTAX = "syntax"
    MULTIPLE_STATEMENTS = "multiple_statements"
    NOT_SELECT = "not_select"
    TABLE = "table"
    FUNCTION = "function"
    MEMBER_ROW = "member_row"


@dataclass(frozen=True)
class Rejected:
    reason: Reason
    message: str


@dataclass(frozen=True)
class Passed:
    sql: str


# 집계·날짜·문자·수·조건 함수. sqlglot이 이름 있는 식으로 푸는 것은 그 클래스로, 못 푸는 것은
# 이름(`exp.Anonymous`)으로 허용한다. `now()`(`CurrentTimestamp`)는 넣지 않는다(오늘은 current_date)
ALLOWED_FUNCTIONS: tuple[type[exp.Expression], ...] = (
    exp.Count,
    exp.Sum,
    exp.Avg,
    exp.Min,
    exp.Max,
    exp.Round,
    exp.Floor,
    exp.Ceil,
    exp.Abs,
    exp.Coalesce,
    exp.Nullif,
    exp.Greatest,
    exp.Least,
    exp.Extract,
    exp.DateTrunc,
    exp.TimestampTrunc,
    exp.TimeToStr,
    exp.ToChar,
    exp.Lower,
    exp.Upper,
    exp.Length,
    exp.Trim,
    exp.Substring,
    exp.Concat,
    exp.Cast,
    exp.TryCast,
    exp.Case,
    exp.If,
    exp.CurrentDate,
    exp.Exists,
)
ALLOWED_NAMES = frozenset(
    [
        "count",
        "sum",
        "avg",
        "min",
        "max",
        "round",
        "floor",
        "ceil",
        "ceiling",
        "abs",
        "coalesce",
        "nullif",
        "greatest",
        "least",
        "extract",
        "date_part",
        "date_trunc",
        "to_char",
        "lower",
        "upper",
        "length",
        "char_length",
        "trim",
        "substring",
        "substr",
        "concat",
    ]
)

# 트리 어디에 있어도 SELECT가 아니다. 읽기 전용 트랜잭션과 역할 권한이 한 번 더 막는다
WRITES: tuple[type[exp.Expression], ...] = (
    exp.DML,
    exp.DDL,
    exp.Command,
    exp.Set,
    exp.Copy,
    exp.Grant,
    exp.Revoke,
    exp.TruncateTable,
    exp.Merge,
    exp.Into,
    exp.Lock,
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
)


def check_sql(sql: str, catalog: Catalog, today: date) -> Passed | Rejected:
    """분석 SQL 하나를 검사한다. 통과하면 실행할 SQL, 아니면 거절 이유."""
    if len(sql) > SQL_LIMIT:
        return Rejected(Reason.SYNTAX, f"SQL은 {SQL_LIMIT}자까지예요.")
    try:
        statements = [s for s in sqlglot.parse(sql, read=DIALECT) if s is not None]
    except SqlglotError as exc:
        return Rejected(Reason.SYNTAX, f"문법 오류: {_first_line(exc)}")
    if len(statements) != 1:
        return Rejected(
            Reason.MULTIPLE_STATEMENTS,
            "SELECT 문장 하나만 보낼 수 있어요(세미콜론으로 나누지 않음).",
        )
    tree = statements[0]
    if not isinstance(tree, exp.Query) or any(isinstance(n, WRITES) for n in tree.walk()):
        return Rejected(Reason.NOT_SELECT, "읽기(SELECT)만 할 수 있어요.")
    if (problem := _check_tables(tree, catalog)) is not None:
        return problem
    if (problem := _check_functions(tree)) is not None:
        return problem
    try:
        qualified = qualify(
            tree.copy(),
            schema={SCHEMA: {name: dict.fromkeys(cols, "text") for name, cols in catalog.items()}},
            db=SCHEMA,
            dialect=DIALECT,
            quote_identifiers=False,
            validate_qualify_columns=True,
        )
    except SqlglotError as exc:
        return Rejected(Reason.SYNTAX, f"열을 확인할 수 없어요: {_first_line(exc)}")
    if _member_rows(qualified):
        return Rejected(
            Reason.MEMBER_ROW,
            "결과에 회원 한 명씩의 줄(회원 id)이 나올 수 없어요. 회원은 count 같은 집계로만 세요.",
        )
    for node in list(tree.find_all(exp.CurrentDate)):
        node.replace(exp.cast(exp.Literal.string(today.isoformat()), exp.DataType.Type.DATE))
    return Passed(tree.sql(dialect=DIALECT))


def _first_line(exc: Exception) -> str:
    return str(exc).strip().splitlines()[0][:200] if str(exc).strip() else type(exc).__name__


# --- 표 ---


def _cte_names_in_scope(table: exp.Table) -> set[str]:
    names: set[str] = set()
    node: exp.Expression | None = table
    while node is not None:
        with_ = node.args.get("with_") if isinstance(node, exp.Query) else None
        if isinstance(with_, exp.With):
            names.update(cte.alias_or_name for cte in with_.expressions)
        node = node.parent
    return names


def _check_tables(tree: exp.Expression, catalog: Catalog) -> Rejected | None:
    for table in list(tree.find_all(exp.Table)):
        if not isinstance(table.this, exp.Identifier):
            return Rejected(Reason.TABLE, "표 자리에는 analytics view만 쓸 수 있어요.")
        name, schema = table.name, table.db
        if not schema and not table.catalog and name in _cte_names_in_scope(table):
            continue
        if table.catalog or schema not in ("", SCHEMA) or name not in catalog:
            shown = ".".join(p for p in (table.catalog, schema, name) if p)
            return Rejected(
                Reason.TABLE,
                f"{shown}는 읽을 수 없어요. 읽을 수 있는 view: {', '.join(sorted(catalog))}.",
            )
        table.set("db", exp.to_identifier(SCHEMA))
    return None


# --- 함수 ---

_OPERATORS = (exp.Binary, exp.Unary, exp.Connector, exp.Predicate)


def _function_name(node: exp.Func) -> str:
    return node.name.lower() if isinstance(node, exp.Anonymous) else node.sql_name().lower()


def _check_functions(tree: exp.Expression) -> Rejected | None:
    for node in tree.walk():
        # sqlglot은 AND·OR 같은 연산자도 Func로 둔다. 연산자는 함수가 아니다
        if not isinstance(node, exp.Func) or isinstance(node, _OPERATORS):
            continue
        if isinstance(node, exp.Anonymous):
            if node.name.lower() in ALLOWED_NAMES:
                continue
        elif isinstance(node, ALLOWED_FUNCTIONS):
            continue
        return Rejected(
            Reason.FUNCTION,
            f"{_function_name(node)} 함수는 쓸 수 없어요. 집계·날짜·문자·수·조건 함수만 돼요"
            " (오늘은 current_date).",
        )
    return None


# --- 회원 한 명씩 ---

# 이 아래의 값은 회원 id 하나가 아니다(집계, 창 함수, 참·거짓)
_SAFE_PARENTS = (exp.AggFunc, exp.Window, exp.Exists, exp.In)


def _output_names(query: exp.Expression) -> list[str]:
    return [p.alias_or_name for p in query.selects]


def _scope_taint(scope: Scope, taint: dict[int, set[str]]) -> set[str]:
    """이 범위의 출력 열 중 회원 id가 그대로 나가는 열 이름."""
    expression = scope.expression
    if isinstance(expression, exp.SetOperation):
        branches = [taint.get(id(s.expression), set()) for s in scope.set_operation_scopes]
        names = _output_names(expression)
        flagged = set()
        for s, branch in zip(scope.set_operation_scopes, branches, strict=False):
            for i, name in enumerate(_output_names(s.expression)):
                if name in branch and i < len(names):
                    flagged.add(names[i])
        return flagged
    if not isinstance(expression, exp.Select):
        return set()
    return {p.alias_or_name for p in expression.selects if _has_member(p, scope, taint)}


def _under_safe(node: exp.Expression, stop: exp.Expression) -> bool:
    parent = node.parent
    while parent is not None and parent is not stop:
        if isinstance(parent, _SAFE_PARENTS):
            return True
        parent = parent.parent
    return isinstance(stop, _SAFE_PARENTS)


def _has_member(value: exp.Expression, scope: Scope, taint: dict[int, set[str]]) -> bool:
    for column in value.find_all(exp.Column):
        if _under_safe(column, value) or column.find_ancestor(exp.Subquery, exp.Select) not in (
            None,
            scope.expression,
        ):
            continue
        source = scope.sources.get(column.table)
        if isinstance(source, exp.Table):
            if (source.name, column.name) in MEMBER_COLUMNS:
                return True
        elif isinstance(source, Scope) and column.name in taint.get(id(source.expression), set()):
            return True
    for sub in scope.subquery_scopes:
        node = sub.expression
        inside = node is value or any(a is value for a in _ancestors(node))
        if inside and not _under_safe(node, value) and taint.get(id(node)):
            return True
    return False


def _ancestors(node: exp.Expression):
    parent = node.parent
    while parent is not None:
        yield parent
        parent = parent.parent


def _member_rows(tree: exp.Expression) -> bool:
    root = build_scope(tree)
    if root is None:
        return False
    taint: dict[int, set[str]] = {}
    for scope in root.traverse():
        taint[id(scope.expression)] = _scope_taint(scope, taint)
    outer = root.set_operation_scopes if isinstance(root.expression, exp.SetOperation) else [root]
    for scope in outer:
        if taint.get(id(scope.expression)):
            return True
        group = scope.expression.args.get("group")
        if group is not None and any(_has_member(g, scope, taint) for g in group.expressions):
            return True
    return False
