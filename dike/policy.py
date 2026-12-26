"""Members set priorities and procedures, without naming households or creating stock."""

from __future__ import annotations

from fractions import Fraction
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Article(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")


Percent = Annotated[int, Field(ge=0, le=100)]


class Priorities(Article):
    """Four public signals determine rank. The initial policy uses only the lottery."""

    urgency: Percent = 0
    waiting: Percent = 0
    hardship: Percent = 0
    lottery: Percent = 100
    wait_half: int = Field(2, ge=1, le=52)

    @model_validator(mode="after")
    def shares(self) -> "Priorities":
        if self.urgency + self.waiting + self.hardship + self.lottery != 100:
            raise ValueError("The four priority weights must sum to 100")
        return self

    def score(self, critical: bool, poverty_score: float, wait: int, rank: int, size: int) -> Fraction:
        return (
            self.urgency * int(critical)
            + self.waiting * Fraction(wait, wait + self.wait_half)
            + self.hardship * (1 - Fraction(str(poverty_score)))
            + self.lottery * Fraction(size - 1 - rank, max(1, size - 1))
        )


class Procedure(Article):
    """An amendment cannot change the threshold for its own passage."""

    support_pct: int = Field(60, ge=51, le=100)
    draft_rounds: int = Field(1, ge=1, le=12)
    vote_rounds: int = Field(1, ge=1, le=12)
    trial_rounds: int = Field(2, ge=1, le=24)
    confirm_rounds: int = Field(1, ge=1, le=12)
    coverage_floor: Percent = 80
    critical_floor: Percent = 0


class Rulebook(Article):
    priorities: Priorities = Priorities()
    audit_floor: Percent = 0
    procedure: Procedure = Procedure()
