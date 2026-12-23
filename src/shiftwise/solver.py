"""The mathematical model, solved with CP-SAT from Google OR-Tools.

Every hard rule can be switched on and off by a variable of its own. When there is no solution,
the solver names a set of rules that cannot all be true. That set is then made smaller, and each
rule in it has a sentence for people.
"""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from ortools.sat.python import cp_model

from .plan import WEEKDAYS, Problem

# What the solver should avoid, from bad to less bad.
OPEN_PLACE, CHANGE, MISSED_WISH, UNEVEN, HOUR_OFF = 10_000_000, 1_000, 60, 30, 10


@dataclass(frozen=True, order=True)
class Assignment:
    day: date
    shift: str
    role: str
    person: str


@dataclass(frozen=True)
class Rota:
    assignments: tuple[Assignment, ...]
    missed_wishes: tuple[str, ...]
    open_places: tuple[str, ...]
    is_best: bool
    """True when the solver has proved that no better rota exists."""


class Impossible(Exception):
    """No rota can satisfy all rules. `reasons` are rules that clash.

    When `is_minimal` is true, every single one of them is needed for the clash: without it, the
    others could all be kept. It is false when the time was too short to prove that.
    """

    def __init__(self, reasons: Sequence[str], is_minimal: bool = True) -> None:
        super().__init__("these rules cannot all be true:\n  " + "\n  ".join(reasons))
        self.reasons = tuple(reasons)
        self.is_minimal = is_minimal


class NoAnswer(RuntimeError):
    """The time was too short to find a rota or to prove that there is none."""


class _Model:
    def __init__(self, problem: Problem, allow_gaps: bool) -> None:
        self.problem = problem
        self.model: Any = cp_model.CpModel()
        self.costs: list[Any] = []
        self.switches: dict[str, Any] = {}
        self.wishes: list[tuple[Any, str]] = []
        self.gaps: list[tuple[Any, str]] = []
        self.takes: dict[Assignment, Any] = {}
        self.works: dict[tuple[str, date, str], list[Any]] = defaultdict(list)
        for day in problem.days:
            for shift in problem.on(day):
                for person in problem.people:
                    for role in person.roles:
                        if role in shift.needs:
                            item = Assignment(day, shift.name, role, person.name)
                            taken = self.model.new_bool_var("")
                            self.takes[item] = taken
                            self.works[person.name, day, shift.name].append(taken)
        self._cover(allow_gaps)
        self._people()

    def _rule(self, text: str) -> Any:
        """The switch of a hard rule. Rules with the same text have the same switch."""
        if text not in self.switches:
            self.switches[text] = self.model.new_bool_var("")
        return self.switches[text]

    def _cover(self, allow_gaps: bool) -> None:
        for day in self.problem.days:
            for shift in self.problem.on(day):
                for role, need in shift.needs.items():
                    taken = [
                        self.takes[item]
                        for person in self.problem.people
                        if (item := Assignment(day, shift.name, role, person.name)) in self.takes
                    ]
                    text = f"{day:%a %d %b}, {shift.name}, needs {need} {role}"
                    if allow_gaps:
                        gap = self.model.new_int_var(0, need, "")
                        self.model.add(sum(taken) + gap == need)
                        self.costs.append(OPEN_PLACE * gap)
                        self.gaps.append((gap, f"{day:%a %d %b}, {shift.name}, {role}"))
                    else:
                        self.model.add(sum(taken) >= need).only_enforce_if(self._rule(text))
                        self.model.add(sum(taken) <= need)

    def _people(self) -> None:
        problem, model = self.problem, self.model
        rest = problem.rules.rest_hours
        most = problem.rules.max_days_in_a_row
        shifts = {shift.name: shift for shift in problem.shifts}
        weekends = []
        for person in problem.people:
            name = person.name
            day_sums = []
            for day in problem.days:
                today = [t for s in problem.on(day) for t in self.works[name, day, s.name]]
                model.add_at_most_one(today)
                day_sums.append(sum(today))
                for shift in problem.on(day):
                    taken = self.works[name, day, shift.name]
                    if not taken:
                        continue
                    if entry := problem.matches(person.away, day, shift):
                        off = self._rule(f"{name} is away: {entry}")
                        model.add(sum(taken) == 0).only_enforce_if(off)
                    elif wish := problem.matches(person.wishes_off, day, shift):
                        self.costs.append(MISSED_WISH * sum(taken))
                        text = f"{name} works on {day:%a %d %b}, {shift.name} (wish: {wish})"
                        self.wishes.append((sum(taken), text))
            for day, next_day in zip(problem.days, problem.days[1:], strict=False):
                for first in problem.on(day):
                    for second in problem.on(next_day):
                        if problem.rest_between(first, second) < rest:
                            model.add(
                                sum(self.works[name, day, first.name])
                                + sum(self.works[name, next_day, second.name])
                                <= 1
                            ).only_enforce_if(self._rule(f"{name} needs {rest:g} hours of rest"))
            for start in range(len(problem.days) - most):
                model.add(sum(day_sums[start : start + most + 1]) <= most).only_enforce_if(
                    self._rule(f"{name} works at most {most} days in a row")
                )
            for week in range(problem.weeks):
                minutes = sum(
                    shifts[shift].paid * sum(taken)
                    for (who, day, shift), taken in self.works.items()
                    if who == name and (day - problem.start).days // 7 == week
                )
                limit = round(person.max_hours * 60)
                model.add(minutes <= limit).only_enforce_if(
                    self._rule(f"{name} works at most {person.max_hours:g} hours in a week")
                )
                off = model.new_int_var(0, 7 * 1440, "")
                wanted = round(person.hours * 60)
                model.add(60 * off >= minutes - wanted)
                model.add(60 * off >= wanted - minutes)
                self.costs.append(HOUR_OFF * off)
            weekends.append(
                sum(s for d, s in zip(problem.days, day_sums, strict=True) if d.weekday() > 4)
            )
        high, low = model.new_int_var(0, 99, ""), model.new_int_var(0, 99, "")
        for count in weekends:
            model.add(high >= count)
            model.add(low <= count)
        self.costs.append(UNEVEN * (high - low))

    def stay_close_to(self, old: Iterable[Assignment]) -> None:
        before = set(old)
        for item, taken in self.takes.items():
            if item in before:
                self.costs.append(CHANGE * (1 - taken))
                self.model.add_hint(taken, 1)


def _solver(seconds: float) -> Any:
    solver: Any = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = seconds
    solver.parameters.num_workers = 8
    solver.parameters.random_seed = 1
    return solver


def _clash(made: _Model, seconds: float) -> Impossible:
    """Remove rules one by one. What cannot be removed is the reason."""
    end = time.monotonic() + seconds
    text_of = {switch.index: text for text, switch in made.switches.items()}

    def impossible(texts: Sequence[str]) -> list[str] | None:
        """A part of `texts` that clashes, or None if they can all be true."""
        left = end - time.monotonic()
        if left <= 0:
            raise NoAnswer
        # One hard question must not use up the time for all the others.
        solver = _solver(min(left, max(seconds / 5, 0.5)))
        made.model.clear_assumptions()
        made.model.add_assumptions([made.switches[text] for text in texts])
        status = solver.solve(made.model)
        if status == cp_model.INFEASIBLE:
            return [text_of[n] for n in solver.sufficient_assumptions_for_infeasibility()]
        if status == cp_model.UNKNOWN:
            raise NoAnswer
        return None

    core, is_minimal = list(made.switches), True
    try:
        core = impossible(core) or core
    except NoAnswer:
        is_minimal = False
    # A person can come on another day, but a law about rest cannot change. So the laws are tried
    # for removal first, and what stays is more often something that people can change.
    for text in sorted(
        core, key=lambda t: ("rest" in t or "in a row" in t, "needs" in t), reverse=True
    ):
        if text not in core:
            continue
        try:
            smaller = impossible([other for other in core if other != text])
        except NoAnswer:
            is_minimal = False
            continue
        if smaller is not None:
            core = [other for other in core if other in smaller]
    return Impossible([text for text in made.switches if text in core], is_minimal)


def solve(
    problem: Problem,
    *,
    old: Iterable[Assignment] = (),
    allow_gaps: bool = False,
    seconds: float = 10,
) -> Rota:
    """The best rota that can be found in time. Raises Impossible with the reasons.

    `old` is an earlier rota: then as few people as possible get another plan.
    """
    made = _Model(problem, allow_gaps)
    made.stay_close_to(old)
    made.model.minimize(sum(made.costs))
    # Switches that can be off would cost a lot of time: with assumptions, CP-SAT uses one thread
    # and simplifies less. So they are only used to find the reasons.
    for switch in made.switches.values():
        made.model.add(switch == 1)
    solver = _solver(seconds)
    status = solver.solve(made.model)
    if status == cp_model.INFEASIBLE:
        raise _clash(_Model(problem, allow_gaps), seconds)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise NoAnswer(f"no rota and no proof within {seconds:g} seconds")
    return Rota(
        assignments=tuple(sorted(i for i, taken in made.takes.items() if solver.value(taken))),
        missed_wishes=tuple(text for taken, text in made.wishes if solver.value(taken)),
        open_places=tuple(
            f"{text}: {solver.value(gap)} open" for gap, text in made.gaps if solver.value(gap)
        ),
        is_best=status == cp_model.OPTIMAL,
    )


def with_absence(problem: Problem, person: str, days: Sequence[str]) -> Problem:
    """The same problem, but `person` is away on more days."""
    if person not in {p.name for p in problem.people}:
        raise ValueError(f"there is no {person!r}")
    data = problem.model_dump()
    for entry in data["people"]:
        if entry["name"] == person:
            entry["away"] = [*entry["away"], *days]
    return Problem.model_validate(data)


__all__ = ["WEEKDAYS", "Assignment", "Impossible", "NoAnswer", "Rota", "solve", "with_absence"]
