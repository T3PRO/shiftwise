"""Checks a finished rota with simple code that knows nothing about the solver."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import date, timedelta
from typing import TYPE_CHECKING

from .plan import Problem

if TYPE_CHECKING:
    from .solver import Assignment


def problems(
    problem: Problem, assignments: Iterable[Assignment], *, allow_gaps: bool = False
) -> list[str]:
    """Every broken rule in words. An empty list means that the rota is valid."""
    found = []
    people = {person.name: person for person in problem.people}
    shifts = {shift.name: shift for shift in problem.shifts}
    filled: Counter[tuple[date, str, str]] = Counter()
    work: dict[str, dict[date, str]] = defaultdict(dict)
    minutes: Counter[tuple[str, int]] = Counter()
    for item in sorted(assignments):
        person, shift = people[item.person], shifts[item.shift]
        when = f"{item.day:%a %d %b}"
        if item.role not in person.roles:
            found.append(f"{when}: {person.name} is not a {item.role}")
        if problem.matches(person.away, item.day, shift):
            found.append(f"{when}: {person.name} is away")
        if item.day in work[person.name]:
            found.append(f"{when}: {person.name} has two shifts")
        work[person.name][item.day] = shift.name
        filled[item.day, shift.name, item.role] += 1
        minutes[person.name, (item.day - problem.start).days // 7] += shift.paid
    for day in problem.days:
        for shift in problem.on(day):
            for role, need in shift.needs.items():
                have = filled.pop((day, shift.name, role), 0)
                if have > need or (have < need and not allow_gaps):
                    found.append(f"{day:%a %d %b}: {shift.name} has {have} of {need} {role}")
    found += [f"{day}: nobody is needed for {shift} {role}" for day, shift, role in filled]
    for (name, week), worked in minutes.items():
        if worked > people[name].max_hours * 60:
            found.append(f"week {week + 1}: {name} works {worked / 60:g} hours")
    for name, days in work.items():
        run = 0
        for day in problem.days:
            run = run + 1 if day in days else 0
            if run == problem.rules.max_days_in_a_row + 1:
                found.append(f"{day:%a %d %b}: {name} works too many days in a row")
            next_day = day + timedelta(days=1)
            if day in days and next_day in days:
                rest = problem.rest_between(shifts[days[day]], shifts[days[next_day]])
                if rest < problem.rules.rest_hours:
                    found.append(f"{next_day:%a %d %b}: {name} had only {rest:g} hours of rest")
    return found
