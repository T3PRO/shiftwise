"""The input file: people, shifts and rules."""

from __future__ import annotations

from datetime import date, time, timedelta
from functools import cached_property
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
WEEKDAYS: tuple[Weekday, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Shift(Strict):
    name: str
    start: time
    end: time
    pause_minutes: int = Field(default=0, ge=0)
    days: tuple[Weekday, ...] = WEEKDAYS
    needs: dict[str, int] = Field(min_length=1, description="How many people for each role")

    @field_validator("start", "end", mode="before")
    @classmethod
    def clock(cls, value: object) -> object:
        # YAML reads 14:30 as a number in base 60.
        return f"{value // 60:02}:{value % 60:02}" if isinstance(value, int) else value

    @field_validator("needs")
    @classmethod
    def positive(cls, needs: dict[str, int]) -> dict[str, int]:
        if any(count < 1 for count in needs.values()):
            raise ValueError("a role needs at least one person")
        return needs

    @property
    def length(self) -> int:
        """Minutes from start to end. A shift that ends before it starts goes over midnight."""
        minutes = _minutes(self.end) - _minutes(self.start)
        return minutes if minutes > 0 else minutes + 1440

    @property
    def paid(self) -> int:
        return self.length - self.pause_minutes


def _minutes(clock: time) -> int:
    return clock.hour * 60 + clock.minute


class Person(Strict):
    name: str
    roles: tuple[str, ...] = Field(min_length=1)
    hours: float = Field(gt=0, description="Wanted hours per week")
    max_hours: float = Field(gt=0, description="Never more than this in a week")
    away: tuple[str, ...] = Field(default=(), description="A weekday, a date, or 'fri late'")
    wishes_off: tuple[str, ...] = Field(default=(), description="The same forms, but only a wish")

    @field_validator("away", "wishes_off", mode="before")
    @classmethod
    def text(cls, value: object) -> object:
        # YAML reads 2027-03-04 as a date.
        return [str(item) for item in value] if isinstance(value, list | tuple) else value


class Rules(Strict):
    rest_hours: float = Field(default=11, ge=0, le=24)
    max_days_in_a_row: int = Field(default=6, ge=1)


class Problem(Strict):
    start: date
    weeks: int = Field(default=1, ge=1, le=8)
    shifts: tuple[Shift, ...] = Field(min_length=1)
    people: tuple[Person, ...] = Field(min_length=1)
    rules: Rules = Rules()

    @model_validator(mode="after")
    def consistent(self) -> Problem:
        if self.start.weekday() != 0:
            raise ValueError("start must be a Monday")
        for kind, items in (("shift", self.shifts), ("person", self.people)):
            names = [item.name for item in items]
            if len(set(names)) != len(names):
                raise ValueError(f"two entries have the same {kind} name")
        known = {role for person in self.people for role in person.roles}
        for shift in self.shifts:
            if missing := set(shift.needs) - known:
                raise ValueError(f"nobody has the role {sorted(missing)[0]!r} for {shift.name}")
        for person in self.people:
            if person.max_hours < person.hours:
                raise ValueError(f"{person.name}: max_hours is lower than hours")
            for text in (*person.away, *person.wishes_off):
                self._when(person.name, text)
        return self

    def _when(self, name: str, text: str) -> tuple[str, str | None]:
        day, _, shift = text.partition(" ")
        if day not in WEEKDAYS:
            try:
                date.fromisoformat(day)
            except ValueError as error:
                raise ValueError(f"{name}: {day!r} is not a weekday or a date") from error
        if shift and shift not in {s.name for s in self.shifts}:
            raise ValueError(f"{name}: there is no shift {shift!r}")
        return day, shift or None

    @cached_property
    def days(self) -> tuple[date, ...]:
        return tuple(self.start + timedelta(days=n) for n in range(7 * self.weeks))

    def on(self, day: date) -> list[Shift]:
        return [shift for shift in self.shifts if WEEKDAYS[day.weekday()] in shift.days]

    def matches(self, entries: tuple[str, ...], day: date, shift: Shift) -> str | None:
        """The first entry, such as 'fri late', that covers this shift."""
        for text in entries:
            when, _, name = text.partition(" ")
            if when in (WEEKDAYS[day.weekday()], day.isoformat()) and name in ("", shift.name):
                return text
        return None

    def rest_between(self, first: Shift, second: Shift) -> float:
        """Hours from the end of `first` to the start of `second` on the next day."""
        return (1440 + _minutes(second.start) - _minutes(first.start) - first.length) / 60


def load_problem(path: Path) -> Problem:
    return Problem.model_validate(yaml.safe_load(path.read_text("utf-8")))
