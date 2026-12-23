"""Shows a rota as text, JSON or one HTML file."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable
from datetime import date
from html import escape
from pathlib import Path

from .plan import Problem
from .solver import Assignment, Rota

COLORS = ("#c2410c", "#1d4ed8", "#15803d", "#7e22ce", "#be123c", "#0e7490")
STYLE = """
:root{--bg:#faf9f7;--card:#fff;--ink:#23211e;--soft:#77726a;--line:#e6e2db}
@media(prefers-color-scheme:dark){:root{--bg:#171614;--card:#211f1c;--ink:#ece9e4;--soft:#a39d93;
--line:#37332e}}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 system-ui,sans-serif}
main{max-width:1080px;margin:0 auto;padding:32px 20px}h1{font-size:22px;margin:0 0 4px}
h2{font-size:15px;margin:26px 0 8px}p{color:var(--soft);margin:0 0 8px}
.scroll{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:10px}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:8px 10px;border-top:1px solid var(--line);text-align:left;white-space:nowrap}
tr:first-child th{border-top:0;color:var(--soft);font-weight:600}
td b{display:block;font-size:13px;border-left:3px solid var(--c);padding-left:7px}
td small{display:block;color:var(--soft);padding-left:10px}td.off{color:var(--line)}
"""


def save(assignments: Iterable[Assignment], path: Path) -> None:
    rows = [{**vars(item), "day": item.day.isoformat()} for item in assignments]
    path.write_text(json.dumps(rows, indent=1), "utf-8")


def load(path: Path) -> list[Assignment]:
    return [
        Assignment(**{**row, "day": date.fromisoformat(row["day"])})
        for row in json.loads(path.read_text("utf-8"))
    ]


def _hours(problem: Problem, rota: Rota) -> dict[tuple[str, int], float]:
    paid = {shift.name: shift.paid / 60 for shift in problem.shifts}
    hours: dict[tuple[str, int], float] = defaultdict(float)
    for item in rota.assignments:
        hours[item.person, (item.day - problem.start).days // 7] += paid[item.shift]
    return hours


def as_text(problem: Problem, rota: Rota) -> str:
    cells = {(item.person, item.day): item.shift for item in rota.assignments}
    hours = _hours(problem, rota)
    width = max(len(person.name) for person in problem.people) + 1
    column = max(6, *(len(shift.name) + 1 for shift in problem.shifts))
    lines = []
    for week in range(problem.weeks):
        days = problem.days[7 * week : 7 * week + 7]
        lines.append(
            " " * width + "".join(f"{day:%a %d}".ljust(column + 1) for day in days) + "hours"
        )
        for person in problem.people:
            row = "".join(cells.get((person.name, day), ".").ljust(column + 1) for day in days)
            worked = f"{hours[person.name, week]:g} of {person.hours:g}"
            lines.append(person.name.ljust(width) + row + worked)
        lines.append("")
    for title, items in (("Open places", rota.open_places), ("Missed wishes", rota.missed_wishes)):
        if items:
            lines += [f"{title}:", *(f"  {item}" for item in items)]
    lines.append("This is the best possible rota." if rota.is_best else "A better rota may exist.")
    return "\n".join(lines)


def as_html(problem: Problem, rota: Rota) -> str:
    color = {s.name: COLORS[n % len(COLORS)] for n, s in enumerate(problem.shifts)}
    cells = {(item.person, item.day): item for item in rota.assignments}
    hours = _hours(problem, rota)
    parts = []
    for week in range(problem.weeks):
        days = problem.days[7 * week : 7 * week + 7]
        head = "".join(f"<th>{day:%a %d %b}</th>" for day in days)
        rows = []
        for person in problem.people:
            row = f"<th>{escape(person.name)}</th>"
            for day in days:
                item = cells.get((person.name, day))
                row += (
                    f'<td><b style="--c:{color[item.shift]}">{escape(item.shift)}</b>'
                    f"<small>{escape(item.role)}</small></td>"
                    if item
                    else '<td class="off">-</td>'
                )
            worked = f"{hours[person.name, week]:g} of {person.hours:g}"
            rows.append(f"<tr>{row}<td>{worked}</td></tr>")
        parts.append(
            f"<h2>Week {week + 1}</h2><div class=scroll><table>"
            f"<tr><th></th>{head}<th>Hours</th></tr>{''.join(rows)}</table></div>"
        )
    for title, items in (("Open places", rota.open_places), ("Missed wishes", rota.missed_wishes)):
        if items:
            parts.append(f"<h2>{title}</h2>" + "".join(f"<p>{escape(item)}</p>" for item in items))
    best = "The best possible rota." if rota.is_best else "A better rota may exist."
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport"'
        f' content="width=device-width"><title>Rota</title><style>{STYLE}</style><main>'
        f"<h1>Rota from {problem.start:%d %B %Y}</h1><p>{best}</p>{''.join(parts)}</main></html>"
    )


def changes(old: Iterable[Assignment], new: Iterable[Assignment]) -> list[str]:
    """What each person has to know after a new plan."""
    before = {(item.day, item.person): item for item in old}
    after = {(item.day, item.person): item for item in new}
    lines = []
    for day, person in sorted(before.keys() | after.keys()):
        a, b = before.get((day, person)), after.get((day, person))
        if a != b:
            texts = [f"{item.shift} ({item.role})" if item else "off" for item in (a, b)]
            lines.append(f"{day:%a %d %b}  {person}: {texts[0]} -> {texts[1]}")
    return lines


def summary(reasons: Iterable[str]) -> list[str]:
    """The reasons of an Impossible in fewer lines. Nothing is left out except single places."""
    places, away, rest = [], defaultdict(list), []
    for reason in reasons:
        if ", needs " in reason:
            places.append(reason)
        elif " is away: " in reason:
            name, when = reason.split(" is away: ")
            away[name].append(when)
        else:
            rest.append(reason)
    if len(places) > 4:
        first, last = (place.split(",")[0] for place in (places[0], places[-1]))
        places = [f"{len(places)} places between {first} and {last} need people"]
    return [*places, *(f"{name} is away: {', '.join(when)}" for name, when in away.items()), *rest]
