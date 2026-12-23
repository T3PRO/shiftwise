"""Plans staff rotas and explains in words why a plan is impossible."""

from .check import problems
from .plan import Problem, load_problem
from .solver import Assignment, Impossible, Rota, solve

__all__ = ["Assignment", "Impossible", "Problem", "Rota", "load_problem", "problems", "solve"]
