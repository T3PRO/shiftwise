"""Command line: plan, replan, check."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from .check import problems
from .plan import Problem, load_problem
from .render import as_html, as_text, changes, load, save, summary
from .solver import Impossible, NoAnswer, Rota, solve, with_absence


def _finish(problem: Problem, rota: Rota, args: argparse.Namespace) -> int:
    # Trust, but check: this code does not share anything with the solver.
    broken = problems(problem, rota.assignments, allow_gaps=args.allow_gaps)
    if broken:
        raise RuntimeError("the solver made an invalid rota: " + "; ".join(broken))
    if args.save:
        save(rota.assignments, args.save)
    if args.html:
        args.html.write_text(as_html(problem, rota), "utf-8")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("problem", type=Path, help="YAML file with people, shifts and rules")
    common.add_argument("--save", type=Path, help="write the rota as JSON")
    common.add_argument("--html", type=Path, help="write the rota as a web page")
    common.add_argument("--allow-gaps", action="store_true", help="leave places open if needed")
    common.add_argument("--seconds", type=float, default=10, help="time limit")
    parser = argparse.ArgumentParser(prog="shiftwise", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("plan", parents=[common], help="make a new rota")
    replan = commands.add_parser("replan", parents=[common], help="somebody is away")
    replan.add_argument("--from", dest="old", type=Path, required=True, help="the saved rota")
    replan.add_argument("--away", nargs="+", required=True, metavar=("NAME", "DAY"))
    check = commands.add_parser("check", help="check a saved rota, for example after an edit")
    check.add_argument("problem", type=Path)
    check.add_argument("rota", type=Path)
    args = parser.parse_args(argv)
    try:
        problem = load_problem(args.problem)
        if args.command == "check":
            broken = problems(problem, load(args.rota))
            print("\n".join(broken) or "all rules are kept")
            return int(bool(broken))
        options = {"allow_gaps": args.allow_gaps, "seconds": args.seconds}
        if args.command == "plan":
            rota = solve(problem, **options)
            print(as_text(problem, rota))
            return _finish(problem, rota, args)
        old = load(args.old)
        name, *days = args.away
        problem = with_absence(problem, name, days)
        rota = solve(problem, old=old, **options)
        print("\n".join([*changes(old, rota.assignments), *rota.open_places]) or "no changes")
        return _finish(problem, rota, args)
    except Impossible as error:
        print("There is no rota. These rules cannot all be true:", file=sys.stderr)
        print("\n".join(f"  - {reason}" for reason in summary(error.reasons)), file=sys.stderr)
        if not error.is_minimal:
            print("  (the clash may need only some of them)", file=sys.stderr)
        rota = solve(problem, allow_gaps=True, seconds=args.seconds)
        print("If everything else stays, these places have nobody:", file=sys.stderr)
        print("\n".join(f"  - {place}" for place in rota.open_places), file=sys.stderr)
        print("Change a rule, find help for them, or use --allow-gaps.", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, NoAnswer) as error:
        print(f"shiftwise: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
