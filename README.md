# shiftwise

Makes a staff rota. If there is no possible rota, it says **why in words**. If somebody gets sick, it
makes a new plan that changes as few shifts as possible.

![The rota as a web page](docs/rota.png)

The input is one readable file:

```yaml
shifts:
  - { name: early, start: "06:30", end: "14:30", pause_minutes: 30, needs: { cook: 1, service: 1 } }
people:
  - { name: Cleo, roles: [cook], hours: 30, max_hours: 37.5, wishes_off: [sun] }
  - { name: Dan, roles: [service], hours: 37.5, max_hours: 40, away: ["wed late"] }
```

```bash
uv sync
uv run shiftwise plan examples/cafe.yaml --save rota.json --html rota.html
```

## Ada is sick for two days

```
$ uv run shiftwise replan examples/cafe.yaml --from rota.json --away Ada 2027-03-10 2027-03-11
Tue 09 Mar  Ada: off -> late (cook)
Tue 09 Mar  Fay: late (cook) -> off
Thu 11 Mar  Ada: early (cook) -> off
Thu 11 Mar  Cleo: late (cook) -> early (cook)
Thu 11 Mar  Fay: off -> late (cook)
```

A new plan from zero would be just as valid, but everybody would have to change their week.

There are often several equally good rotas. So your output will not have the same names and days as this
example, and `plan` can give another rota in the next run. That is why `replan` starts from the saved
file and not from the input.

## When it is impossible

"Infeasible" is the usual answer of a solver, and it does not help anybody. shiftwise looks for a set
of rules that clash:

```
There is no rota. These rules cannot all be true:
  - Sat 06 Mar, day, needs 1 cook
  - Ada is away: sat
  - Ben is away: sat
```

Each line is needed for the clash: if you change any one of them, the other two are possible.

Sometimes the honest answer is long. If Ada is away for two whole weeks, no single day is the
problem. There are just not enough hours, and the first correct explanation had 44 rules. So
long lists are grouped, and you also see what the best rota with open places looks like:

```
If everything else stays, these places have nobody:
  - Wed 03 Mar, late, service: 1 open
  - Thu 04 Mar, early, cook: 1 open
  - Tue 09 Mar, late, cook: 1 open
  - Wed 10 Mar, late, cook: 1 open
```

In most cases that list is the more useful one: four shifts for which you need help.

## How it works

The rules become a mathematical model for CP-SAT, the solver in
[OR-Tools](https://developers.google.com/optimization).

- **Must:** enough people for each role, one shift per day, hours of rest, days in a row, maximum
  hours, days away.
- **Should:** few changes to the old plan, wishes, fair weekends, hours close to the contract.
- **Reasons:** every hard rule has a switch. The solver names switches that cannot all be on, and then
  shiftwise tries to remove them one by one.

## Can you trust it?

- `check.py` tests the finished rota with simple code that shares nothing with the solver. It runs
  after every plan, and you can use it after you edited a rota by hand: `shiftwise check`.
- In 25 small random cases, a test tries **every** possible rota. The solver has to find one with the
  same best score, or say that there is none.
- For random impossible cases, a test removes each reason and checks that the rest is possible.

## Speed

A place that is open day and night, on a laptop, with a time limit of 12 seconds:

| People | Weeks | Places | Seconds | Proved best | Missed wishes |
|---|---|---|---|---|---|
| 10 | 1 | 42 | 0.0 | yes | 0 |
| 10 | 4 | 168 | 4.2 | yes | 0 |
| 25 | 2 | 210 | 3.2 | yes | 0 |
| 25 | 4 | 420 | 12.1 | no | 0 |
| 50 | 4 | 840 | 12.2 | no | 0 |

Without proof, the rota still keeps all rules, but a better one may exist. For the first version, 50
people were too many: no answer in 12 seconds. The switches for the reasons were the cause, because
with them the solver uses only one thread. Now they are used only after a plan has failed.

## Limits

- It does not know the labor law of your country. The defaults (11 hours of rest, 6 days in a row)
  are examples. Check your own rules.
- One shift per person and day. A person works a whole shift or none.
- Finding the reasons for a big clash can reach the time limit. Then the list is correct but may be
  longer than needed, and the output says so.
- The names and the café are invented.

## Development

```bash
uv run pytest
uv run python benchmarks/size.py
```

55 tests, 99% line coverage, `mypy --strict`. MIT license.
