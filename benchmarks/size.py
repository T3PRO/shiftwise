"""How long bigger rotas take. About a minute.

uv run python benchmarks/size.py
"""

from __future__ import annotations

import random
import time

from shiftwise import Problem, problems, solve

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def team(people: int, weeks: int, rng: random.Random) -> Problem:
    """A place that is open all day. About 85% of the wanted hours are needed."""
    places = people * 5 * 85 // 100 // 21
    staff = [
        {
            "name": f"P{n:02}",
            "roles": ["nurse", "lead"] if n % 2 == 0 else ["nurse"],
            "hours": 37.5,
            "max_hours": 45,
            "away": [rng.choice(DAYS)] if rng.random() < 0.3 else [],
            "wishes_off": rng.sample(DAYS, rng.randint(0, 2)),
        }
        for n in range(people)
    ]
    needs = {"nurse": places - 1, "lead": 1}
    times = {
        "early": ("06:00", "14:00"),
        "late": ("14:00", "22:00"),
        "night": ("22:00", "06:00"),
    }
    shifts = [
        {"name": name, "start": start, "end": end, "pause_minutes": 30, "needs": needs}
        for name, (start, end) in times.items()
    ]
    return Problem.model_validate(
        {"start": "2027-03-01", "weeks": weeks, "people": staff, "shifts": shifts}
    )


def main() -> None:
    print("| People | Weeks | Places | Seconds | Proved best | Missed wishes |")
    print("|---|---|---|---|---|---|")
    for people, weeks in ((10, 1), (10, 4), (25, 2), (25, 4), (50, 4)):
        problem = team(people, weeks, random.Random(people + weeks))
        started = time.perf_counter()
        rota = solve(problem, seconds=12)
        spent = time.perf_counter() - started
        assert problems(problem, rota.assignments) == []
        best = "yes" if rota.is_best else "no"
        count = len(rota.assignments)
        wishes = len(rota.missed_wishes)
        print(f"| {people} | {weeks} | {count} | {spent:.1f} | {best} | {wishes} |", flush=True)


if __name__ == "__main__":
    main()
