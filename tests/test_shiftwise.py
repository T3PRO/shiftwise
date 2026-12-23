import itertools
import random
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from shiftwise import Assignment, Impossible, Problem, load_problem, problems, solve
from shiftwise.cli import main
from shiftwise.render import as_html, as_text, changes, summary
from shiftwise.solver import MISSED_WISH, with_absence

CAFE = Path(__file__).parent.parent / "examples" / "cafe.yaml"
MONDAY = "2027-03-01"


def make(
    people: list[dict[str, Any]], shifts: list[dict[str, Any]] | None = None, **more: Any
) -> Problem:
    base = {"roles": ["cook"], "hours": 40, "max_hours": 56}
    day = {"name": "day", "start": "08:00", "end": "16:00", "needs": {"cook": 1}}
    return Problem.model_validate(
        {
            "start": MONDAY,
            "people": [{**base, **person} for person in people],
            "shifts": [{**day, **shift} for shift in shifts or [{}]],
            **more,
        }
    )


@pytest.fixture(scope="module")
def cafe() -> Problem:
    return load_problem(CAFE)


def test_the_example(cafe: Problem) -> None:
    rota = solve(cafe)
    assert rota.is_best
    assert len(rota.assignments) == 2 * (7 * 4 + 2)
    assert problems(cafe, rota.assignments) == []
    assert "Ada" in as_text(cafe, rota)
    assert "<b" in as_html(cafe, rota)


def test_the_checker_finds_each_kind_of_mistake(cafe: Problem) -> None:
    good = list(solve(cafe).assignments)
    first = good[0]

    def broken(change: Assignment, instead_of: Assignment | None = None) -> str:
        return "; ".join(problems(cafe, [*(i for i in good if i != instead_of), change]))

    monday = date(2027, 3, 1)
    assert "is not a cook" in broken(Assignment(monday, "early", "cook", "Dan"))
    assert "Gus is away" in broken(Assignment(monday, "early", "service", "Gus"))
    assert "has two shifts" in broken(Assignment(monday, "late", first.role, first.person))
    assert "has 2 of 1" in broken(Assignment(monday, "early", "service", "Eli"))
    assert "has 0 of 1" in "; ".join(problems(cafe, good[1:]))
    assert "nobody is needed" in broken(Assignment(monday, "brunch", "service", "Eli"))
    every_day = [Assignment(day, "late", "cook", "Ada") for day in cafe.days]
    text = "; ".join(problems(cafe, every_day))
    assert "Ada works 52.5 hours" in text
    assert "too many days in a row" in text
    mixed = [
        Assignment(monday, "late", "cook", "Ada"),
        Assignment(date(2027, 3, 2), "early", "cook", "Ada"),
    ]
    assert "Ada had only 8.5 hours of rest" in "; ".join(problems(cafe, mixed))


def cost(problem: Problem, assignments: tuple[Assignment, ...]) -> float:
    """The goal of the solver, computed again in another way."""
    total = 0.0
    weekends = []
    shifts = {shift.name: shift for shift in problem.shifts}
    for person in problem.people:
        mine = [a for a in assignments if a.person == person.name]
        minutes = sum(shifts[a.shift].paid for a in mine)
        total += 10 * -(-abs(minutes - round(person.hours * 60)) // 60)
        total += MISSED_WISH * sum(
            bool(problem.matches(person.wishes_off, a.day, shifts[a.shift])) for a in mine
        )
        weekends.append(sum(a.day.weekday() > 4 for a in mine))
    return total + 30 * (max(weekends) - min(weekends))


@pytest.mark.parametrize("seed", range(25))
def test_small_rotas_against_all_possibilities(seed: int) -> None:
    """Try every rota of a small problem. The solver must find the same best cost."""
    rng = random.Random(seed)
    days = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    open_days = rng.sample(days, 4)
    people = [
        {
            "name": f"P{n}",
            "hours": rng.choice([8, 16, 24]),
            "max_hours": rng.choice([24, 32]),
            "away": rng.sample(days, rng.randint(0, 4)),
            "wishes_off": rng.sample(days, rng.randint(0, 3)),
        }
        for n in range(3)
    ]
    shifts = [
        {"name": "day", "days": open_days},
        {"name": "night", "start": "22:00", "end": "06:00", "days": open_days[:2]},
    ]
    problem = make(people, shifts, rules={"rest_hours": 11, "max_days_in_a_row": rng.randint(2, 4)})
    places = [(day, shift.name) for day in problem.days for shift in problem.on(day)]
    best = None
    for names in itertools.product([p.name for p in problem.people], repeat=len(places)):
        rota = tuple(
            Assignment(d, s, "cook", name) for (d, s), name in zip(places, names, strict=True)
        )
        if not problems(problem, rota):
            value = cost(problem, rota)
            best = value if best is None else min(best, value)
    if best is None:
        with pytest.raises(Impossible):
            solve(problem)
    else:
        found = solve(problem)
        assert problems(problem, found.assignments) == []
        assert found.is_best
        assert cost(problem, found.assignments) == best


def test_the_reasons_are_real_and_none_is_too_much() -> None:
    problem = make(
        [
            {"name": "Ada", "max_hours": 40, "away": ["sat", "sun"]},
            {"name": "Ben", "max_hours": 40, "away": ["sat", "mon"]},
            {"name": "Cleo", "max_hours": 40, "away": ["tue"], "roles": ["service"]},
        ]
    )
    with pytest.raises(Impossible) as caught:
        solve(problem)
    assert caught.value.reasons == (
        "Sat 06 Mar, day, needs 1 cook",
        "Ada is away: sat",
        "Ben is away: sat",
    )
    fixed = make([{"name": "Ada", "away": ["sat", "sun"]}, {"name": "Ben", "away": ["mon"]}])
    assert problems(fixed, solve(fixed).assignments) == []


def test_reasons_with_hours_and_rest() -> None:
    tired = make([{"name": "Ada", "hours": 8, "max_hours": 48}], rules={"max_days_in_a_row": 7})
    with pytest.raises(Impossible) as caught:
        solve(tired)
    assert len(caught.value.reasons) == 8
    assert caught.value.reasons[-1] == "Ada works at most 48 hours in a week"
    shifts = [
        {"name": "late", "start": "14:00", "end": "22:00", "days": ["mon"]},
        {"name": "early", "start": "06:00", "end": "14:00", "days": ["tue"]},
    ]
    with pytest.raises(Impossible) as caught:
        solve(make([{"name": "Ada", "hours": 8}], shifts))
    assert "Ada needs 11 hours of rest" in caught.value.reasons


@pytest.mark.parametrize("seed", range(12))
def test_random_reasons_are_needed_one_by_one(seed: int) -> None:
    """Take away any one reason, and the other reasons can be kept together."""
    rng = random.Random(seed)
    days = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    away = {name: rng.sample(days, rng.randint(2, 4)) for name in ("Ada", "Ben", "Cleo")}
    needed = rng.sample(days, 5)

    def ask(away: dict[str, list[str]], needed: list[str]) -> Impossible | None:
        people = [{"name": n, "hours": 8, "max_hours": 56, "away": d} for n, d in away.items()]
        rules = {"max_days_in_a_row": 7}
        try:
            solve(make(people, [{"days": needed, "needs": {"cook": 2}}], rules=rules))
        except Impossible as error:
            return error
        return None

    error = ask(away, needed)
    # With 2 of 3 people needed, there is a clash exactly when two are away on the same day.
    clash = [day for day in needed if sum(day in off for off in away.values()) >= 2]
    assert (error is not None) == bool(clash)
    if error is None:
        return
    assert error.is_minimal
    assert len(error.reasons) == 3
    day = next(d for d in clash if error.reasons[0].lower().startswith(d))
    pair = [reason.removesuffix(f" is away: {day}") for reason in error.reasons[1:]]
    assert all(day in away[name] for name in pair)
    for name in pair:
        others = {who: [day] if who in pair and who != name else [] for who in away}
        assert ask(others, [day]) is None


def test_short_time_gives_a_true_but_longer_reason(cafe: Problem) -> None:
    sick = with_absence(cafe, "Ada", ["mon", "tue", "wed", "thu", "fri"])
    with pytest.raises(Impossible) as caught:
        solve(sick, seconds=1)
    lines = summary(caught.value.reasons)
    assert any(line.startswith("Ada is away: mon") for line in lines)
    assert any("need people" in line for line in lines)
    assert len(lines) < len(caught.value.reasons)


def test_gaps_only_where_needed() -> None:
    problem = make([{"name": "Ada", "away": ["wed"]}], rules={"max_days_in_a_row": 7})
    rota = solve(problem, allow_gaps=True)
    assert rota.open_places == ("Wed 03 Mar, day, cook: 1 open",)
    assert len(rota.assignments) == 6
    assert problems(problem, rota.assignments, allow_gaps=True) == []
    assert problems(problem, rota.assignments) == ["Wed 03 Mar: day has 0 of 1 cook"]


def test_wishes_are_kept_when_possible() -> None:
    people = [{"name": "Ada", "wishes_off": ["fri"]}, {"name": "Ben", "away": ["mon"]}]
    rota = solve(make(people))
    assert rota.missed_wishes == ()
    alone = solve(make([{"name": "Ada", "wishes_off": ["fri"]}], rules={"max_days_in_a_row": 7}))
    assert alone.missed_wishes == ("Ada works on Fri 05 Mar, day (wish: fri)",)


def test_replan_changes_little(cafe: Problem) -> None:
    old = solve(cafe).assignments
    victim = next(item for item in old if item.day == date(2027, 3, 10) and item.role == "cook")
    sick = with_absence(cafe, victim.person, ["2027-03-10"])
    new = solve(sick, old=old)
    assert problems(sick, new.assignments) == []
    kept = len(set(old) & set(new.assignments))
    fresh = len(set(old) & set(solve(sick).assignments))
    assert kept >= len(old) - 4
    assert kept >= fresh
    lines = changes(old, new.assignments)
    assert any(line.startswith(f"Wed 10 Mar  {victim.person}: ") for line in lines)
    assert solve(cafe, old=old).assignments == old


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"start": "2027-03-02"}, "Monday"),
        ({"people": [{"name": "A"}, {"name": "A"}]}, "same person name"),
        ({"people": [{"name": "A", "roles": ["x"]}]}, "nobody has the role 'cook'"),
        ({"people": [{"name": "A", "max_hours": 30}]}, "lower than hours"),
        ({"people": [{"name": "A", "away": ["someday"]}]}, "not a weekday"),
        ({"people": [{"name": "A", "away": ["fri dinner"]}]}, "no shift 'dinner'"),
        ({"shifts": [{"needs": {"cook": 0}}]}, "at least one person"),
        ({"rules": {"rest": 1}}, "Extra inputs"),
    ],
)
def test_bad_input(change: dict[str, Any], message: str) -> None:
    options: dict[str, Any] = {"people": [{"name": "A"}], **change}
    with pytest.raises(ValueError, match=message):
        make(options.pop("people"), options.pop("shifts", None), **options)


def test_clock_times() -> None:
    problem = make([{"name": "A"}], [{"start": 22 * 60, "end": "06:30", "pause_minutes": 30}])
    night = problem.shifts[0]
    assert (night.start.hour, night.length, night.paid) == (22, 510, 480)
    assert problem.rest_between(night, night) == 15.5


def test_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    saved, page = tmp_path / "rota.json", tmp_path / "rota.html"
    assert main(["plan", str(CAFE), "--save", str(saved), "--html", str(page)]) == 0
    assert "This is the best possible rota." in capsys.readouterr().out
    assert main(["check", str(CAFE), str(saved)]) == 0
    replan = ["replan", str(CAFE), "--from", str(saved), "--seconds", "3", "--away", "Ada"]
    assert main([*replan, "2027-03-10"]) == 0
    capsys.readouterr()
    away = ["mon", "tue", "wed", "thu", "fri"]
    assert main([*replan, *away]) == 1
    errors = capsys.readouterr().err
    assert "Ada is away: mon, tue, wed, thu, fri" in errors
    assert "these places have nobody:\n  - " in errors
    assert main([*replan, *away, "--allow-gaps"]) == 0
    assert " open" in capsys.readouterr().out
    assert main(["replan", str(CAFE), "--from", str(saved), "--away", "Zoe", "mon"]) == 2
    saved.write_text(saved.read_text().replace('"Ada"', '"Dan"', 1))
    assert main(["check", str(CAFE), str(saved)]) == 1
