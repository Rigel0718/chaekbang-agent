from typing import Annotated

from pydantic import Field

from app.core.schemas import NonEmpty, PatchModel, ReadModel
from app.library.models.library import LibraryType


class LibraryRead(ReadModel):
    id: int
    name: str
    type: LibraryType
    default_loan_days: int


class LibraryUpdate(PatchModel):
    NOT_NULL_FIELDS = ("name", "default_loan_days")

    name: NonEmpty | None = None
    default_loan_days: Annotated[int, Field(ge=1, strict=True)] | None = None
