"""벡터 준비의 응답."""

from pydantic import BaseModel

from app.library.services.book_vectors import BuildStop


class VectorStatus(BaseModel):
    remaining: int  # 벡터가 없는 추천 가능한 책의 수


class VectorBuildResult(VectorStatus):
    built: int
    stopped_reason: BuildStop | None = None
