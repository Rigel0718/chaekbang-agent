"""가상 파일을 해석해 지표를 계산한다. DB를 쓰지 않는다."""

from dataclasses import dataclass

from app.features.children.rules import has_children_label
from app.library.importing.columns import find_header
from app.library.importing.reader import read_table
from app.library.importing.rows import ParsedRow, parse_rows
from evals.holdings_import.files import EvalFile


@dataclass(frozen=True)
class FileScore:
    name: str
    rows: int
    skipped: int
    isbn_recognition: float | None  # 올바른 ISBN 중 맞게 인식한 비율
    invalid_blanked: float | None  # 틀린 ISBN 중 비워서 받은 비율
    children_precision: float | None  # 어린이로 분류한 책 중 실제 어린이 도서 비율
    children_recall: float | None  # 어린이 도서 중 어린이로 분류한 비율


def _ratio(hit: int, total: int) -> float | None:
    return hit / total if total else None


def _is_children(row: ParsedRow) -> bool:
    return has_children_label(row.separate_mark, row.shelf_location, row.addition_code)


def score_file(file: EvalFile) -> FileScore:
    table = read_table(file.filename, file.content)
    rows = parse_rows(table, find_header(table))
    parsed = {row.accession_number: row for row in rows}
    pairs = [(t, parsed[t.accession_number]) for t in file.truth]

    with_isbn = [(t, r) for t, r in pairs if t.isbn]
    invalid = [r for t, r in pairs if t.invalid_isbn]
    predicted = [(t, r) for t, r in pairs if _is_children(r)]
    actual = [(t, r) for t, r in pairs if t.children]
    return FileScore(
        name=file.name,
        rows=len(rows),
        skipped=sum(r.skip_reason is not None for r in rows),
        isbn_recognition=_ratio(sum(t.isbn == r.isbn for t, r in with_isbn), len(with_isbn)),
        invalid_blanked=_ratio(sum(r.isbn is None for r in invalid), len(invalid)),
        children_precision=_ratio(sum(t.children for t, _ in predicted), len(predicted)),
        children_recall=_ratio(sum(_is_children(r) for _, r in actual), len(actual)),
    )
