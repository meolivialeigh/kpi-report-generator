"""KPI definitions read from TOML, and the arithmetic evaluator that resolves them.

A KPI used to be three edits in Python: the arithmetic, the table row, and the tests.
Here a KPI is a declaration -- a key, a display name, a formula, a format and an
optional target -- and the code resolves names and evaluates arithmetic without
knowing what any particular KPI means.

Formulas are evaluated by walking Python's own parse tree and permitting only
arithmetic nodes. ``eval`` would run whatever the file contained, and a KPI
definition file is exactly the kind of file that gets passed around and edited by
someone who is not thinking about code execution.
"""

from __future__ import annotations

import ast
import math
import re
import tomllib
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Mapping, Sequence

# ---------------------------------------------------------------------------
# What a definition file may contain
# ---------------------------------------------------------------------------

#: The bundled definitions, used when --kpis is not given.
DEFAULT_KPI_PATH = Path(__file__).with_name("kpis.toml")

#: The array-of-tables name: each KPI is a [[kpi]] block.
KPI_ARRAY = "kpi"

REQUIRED_FIELDS = ("key", "name", "formula", "format")

#: The values a formula can read before any KPI has been evaluated.
BASE_VALUE_NAMES = ("revenue", "cost")

#: A key is referenced from later formulas, so it has to be a bare lower-case
#: identifier rather than free text.
KEY_PATTERN = re.compile(r"[a-z][a-z0-9_]*")

#: A name is written into a Markdown table cell. A pipe would close the cell early
#: and turn the remainder into columns nobody declared; the rest would render as
#: markup. This is the title rule from ``cli`` with the pipe and newlines added --
#: duplicated rather than imported, because ``cli`` imports this module.
NAME_FORBIDDEN_CHARACTERS = frozenset("|<>[]()!*_`~\\\r\n\t")

#: The format decides both the symbol and the number of decimals. These values are
#: the ones the hard-coded KPIs used, so the report does not move.
FORMAT_DECIMALS = {"currency": 2, "percent": 1, "number": 2}

#: Which direction counts as good. Revenue wants to be high and cost wants to be low,
#: and without knowing which, a target cannot be graded at all.
GOALS = ("higher", "lower")
DEFAULT_GOAL = "higher"

#: How far short of target still counts as Amber rather than Red. This is a reporting
#: convention, not a measurement -- it is here so the rule is written down in one place
#: rather than implied by the colours.
AMBER_BAND = Decimal("0.10")


class KpiConfigError(ValueError):
    """Raised when a KPI definition file cannot be used as written."""


# ---------------------------------------------------------------------------
# The permitted arithmetic
# ---------------------------------------------------------------------------


def _divide(left: Decimal, right: Decimal) -> Decimal:
    """Divide, reporting a zero denominator as zero rather than raising.

    A month with no revenue is a real input, and the margin of nothing is nothing.
    This is the behaviour the hard-coded margin already had.
    """
    return Decimal(0) if right == 0 else left / right


#: The whole of the permitted arithmetic. The validator checks membership of these
#: two tables and the evaluator looks its function up in them, so there is one list
#: of what is allowed rather than two that can drift apart.
#:
#: ``**`` is absent deliberately: ``9 ** 9 ** 9`` is a short formula that exhausts
#: memory, so there is no safe form of it to allow.
BINARY_OPERATORS = {
    ast.Add: lambda left, right: left + right,
    ast.Sub: lambda left, right: left - right,
    ast.Mult: lambda left, right: left * right,
    ast.Div: _divide,
}
UNARY_OPERATORS = {
    ast.UAdd: lambda value: value,
    ast.USub: lambda value: -value,
}
ALLOWED_OPERATORS = "+ - * /"


def parse_formula(formula: str, key: str, available: set[str]) -> ast.Expression:
    """Parse a formula and refuse anything that is not arithmetic over known names.

    Both checks run while the file is being read, so a bad formula fails then rather
    than part-way through building a report.
    """
    try:
        tree = ast.parse(formula, mode="eval")
    except SyntaxError as error:
        raise KpiConfigError(
            f"kpi {key!r}: formula is not valid arithmetic: {formula!r}"
        ) from error
    _check(tree.body, key, available)
    return tree


def _check(node: ast.AST, key: str, available: set[str]) -> None:
    """Accept one node of a formula, or raise saying why it cannot be allowed."""
    if isinstance(node, ast.BinOp):
        if type(node.op) not in BINARY_OPERATORS:
            raise KpiConfigError(f"kpi {key!r}: formula may only use {ALLOWED_OPERATORS}")
        _check(node.left, key, available)
        _check(node.right, key, available)
        return
    if isinstance(node, ast.UnaryOp):
        if type(node.op) not in UNARY_OPERATORS:
            raise KpiConfigError(f"kpi {key!r}: formula may only use {ALLOWED_OPERATORS}")
        _check(node.operand, key, available)
        return
    if isinstance(node, ast.Constant):
        # bool is a subclass of int, so True would otherwise pass as the number 1.
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise KpiConfigError(
                f"kpi {key!r}: formula may only contain numbers, not {node.value!r}"
            )
        if not math.isfinite(node.value):
            raise KpiConfigError(f"kpi {key!r}: formula may not contain inf or nan")
        return
    if isinstance(node, ast.Name):
        if node.id not in available:
            raise KpiConfigError(
                f"kpi {key!r}: formula refers to unknown name {node.id!r}; a formula may "
                f"use {', '.join(sorted(available))} -- the base values and any KPI "
                "defined above it"
            )
        return
    raise KpiConfigError(
        f"kpi {key!r}: formula may only be arithmetic over names and numbers; "
        f"{type(node).__name__} is not allowed"
    )


def _evaluate(node: ast.AST, scope: Mapping[str, Decimal]) -> Decimal:
    """Evaluate a node that ``_check`` has already accepted, so no other kind exists."""
    if isinstance(node, ast.BinOp):
        return BINARY_OPERATORS[type(node.op)](
            _evaluate(node.left, scope), _evaluate(node.right, scope)
        )
    if isinstance(node, ast.UnaryOp):
        return UNARY_OPERATORS[type(node.op)](_evaluate(node.operand, scope))
    if isinstance(node, ast.Constant):
        return Decimal(str(node.value))
    return scope[node.id]


# ---------------------------------------------------------------------------
# A KPI definition and its result
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class KpiDefinition:
    key: str
    name: str
    formula: str
    value_format: str
    target: Decimal | None
    goal: str
    expression: ast.Expression

    def format(self, value: Decimal) -> str:
        """Render a value the way this KPI declares it should be read."""
        decimals = FORMAT_DECIMALS[self.value_format]
        if self.value_format == "currency":
            return f"${value:,.{decimals}f}"
        if self.value_format == "percent":
            return f"{value:.{decimals}f}%"
        return f"{value:,.{decimals}f}"

    def format_difference(self, difference: Decimal) -> str:
        """Render a difference, always signed, so a column of them reads as movement.

        A percentage KPI differs in percentage POINTS, which is why this is not just
        ``format`` with a sign: a margin moving 38.6% to 40.0% rose 1.4 points, and
        writing that as a percentage invites the reader to confuse the two.
        """
        decimals = FORMAT_DECIMALS[self.value_format]
        size = abs(difference)
        if self.value_format == "currency":
            body = f"${size:,.{decimals}f}"
        elif self.value_format == "percent":
            body = f"{size:.{decimals}f} pp"
        else:
            body = f"{size:,.{decimals}f}"
        return f"{'-' if difference < 0 else '+'}{body}"


@dataclass(frozen=True)
class KpiResult:
    definition: KpiDefinition
    value: Decimal

    @property
    def formatted(self) -> str:
        return self.definition.format(self.value)


# ---------------------------------------------------------------------------
# Reading the definition file
# ---------------------------------------------------------------------------


def load_kpi_definitions(path: Path | None = None) -> list[KpiDefinition]:
    """Read and fully validate a KPI definition file.

    A formula may refer to the base values and to any KPI defined *above* it in the
    file. Restricting references to earlier definitions makes a dependency cycle
    impossible to write, so there is no cycle detection and the evaluation order is
    just the file order.
    """
    source = DEFAULT_KPI_PATH if path is None else path
    with source.open("rb") as handle:
        try:
            document = tomllib.load(handle)
        except tomllib.TOMLDecodeError as error:
            raise KpiConfigError(f"{source}: not valid TOML: {error}") from error
        except UnicodeDecodeError as error:
            # Named here rather than left to the caller's generic UTF-8 message, which
            # would blame the input CSV for a fault in the definition file.
            raise KpiConfigError(f"{source}: not valid UTF-8") from error

    entries = document.get(KPI_ARRAY)
    if not isinstance(entries, list) or not entries:
        raise KpiConfigError(
            f"{source}: must define at least one KPI as a [[{KPI_ARRAY}]] block"
        )

    definitions: list[KpiDefinition] = []
    available = set(BASE_VALUE_NAMES)
    for position, entry in enumerate(entries, start=1):
        definition = _build_definition(entry, position, available)
        if definition.key in available:
            raise KpiConfigError(
                f"kpi {definition.key!r}: key is already in use; every key must be "
                f"distinct and must not shadow {' or '.join(BASE_VALUE_NAMES)}"
            )
        definitions.append(definition)
        available.add(definition.key)
    return definitions


def _build_definition(entry: object, position: int, available: set[str]) -> KpiDefinition:
    if not isinstance(entry, dict):
        raise KpiConfigError(f"kpi #{position}: each [[{KPI_ARRAY}]] block must be a table")

    missing = [field for field in REQUIRED_FIELDS if field not in entry]
    if missing:
        raise KpiConfigError(f"kpi #{position}: missing required field(s): {', '.join(missing)}")

    key = entry["key"]
    if not isinstance(key, str) or not KEY_PATTERN.fullmatch(key):
        raise KpiConfigError(
            f"kpi #{position}: key must be a lower-case identifier such as "
            f"'profit_margin', not {key!r}"
        )

    name = entry["name"]
    if not isinstance(name, str) or not name.strip():
        raise KpiConfigError(f"kpi {key!r}: name must be a non-empty string")
    offending = sorted(set(name) & NAME_FORBIDDEN_CHARACTERS)
    if offending:
        raise KpiConfigError(
            f"kpi {key!r}: name must be plain text, so it cannot contain "
            f"{' '.join(repr(character) for character in offending)}"
        )

    value_format = entry["format"]
    if value_format not in FORMAT_DECIMALS:
        raise KpiConfigError(
            f"kpi {key!r}: format must be one of {', '.join(FORMAT_DECIMALS)}, "
            f"not {value_format!r}"
        )

    formula = entry["formula"]
    if not isinstance(formula, str) or not formula.strip():
        raise KpiConfigError(f"kpi {key!r}: formula must be a non-empty string")

    goal = entry.get("goal", DEFAULT_GOAL)
    if goal not in GOALS:
        raise KpiConfigError(
            f"kpi {key!r}: goal must be {' or '.join(repr(g) for g in GOALS)}, not {goal!r}"
        )

    return KpiDefinition(
        key=key,
        name=name,
        formula=formula,
        value_format=value_format,
        target=_parse_target(entry.get("target"), key),
        goal=goal,
        expression=parse_formula(formula, key, available),
    )


def _parse_target(value: object, key: str) -> Decimal | None:
    """The figure the KPI is graded against, read in the direction its ``goal`` names."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise KpiConfigError(f"kpi {key!r}: target must be a number")
    if not math.isfinite(value):
        raise KpiConfigError(f"kpi {key!r}: target must be a finite number")
    return Decimal(str(value))


# ---------------------------------------------------------------------------
# Evaluating a whole definition set
# ---------------------------------------------------------------------------


def evaluate_kpis(
    definitions: Sequence[KpiDefinition], base_values: Mapping[str, Decimal]
) -> list[KpiResult]:
    """Evaluate each KPI in file order, making each result available to the next."""
    scope: dict[str, Decimal] = dict(base_values)
    results: list[KpiResult] = []
    for definition in definitions:
        try:
            value = _evaluate(definition.expression.body, scope)
        except InvalidOperation as error:
            raise KpiConfigError(f"kpi {definition.key!r}: arithmetic overflowed") from error
        scope[definition.key] = value
        results.append(KpiResult(definition=definition, value=value))
    return results


# ---------------------------------------------------------------------------
# Comparing one period with the next, and a value with its target
# ---------------------------------------------------------------------------


def format_change(definition: KpiDefinition, current: Decimal, previous: Decimal) -> str:
    """Render the move from one period to the next, in the unit that KPI changes in.

    A currency or plain number moves by a percentage. A KPI that is already a
    percentage moves by percentage points, which ``format_difference`` renders.
    """
    if definition.value_format == "percent":
        return definition.format_difference(current - previous)
    if previous == 0:
        # Growth from nothing has no percentage: 0 to 500 is not an increase of any
        # proportion. Saying so is better than printing a figure nobody can act on.
        return "n/a"
    change = (current - previous) / previous * Decimal(100)
    return f"{'-' if change < 0 else '+'}{abs(change):.1f}%"


def target_status(definition: KpiDefinition, value: Decimal) -> str | None:
    """Grade a value against its target, or return None when none was declared.

    Green means the target is met in the direction the KPI's ``goal`` names. Amber
    means it is missed by no more than ``AMBER_BAND`` of the target. Red is everything
    further away.
    """
    target = definition.target
    if target is None:
        return None
    met = value >= target if definition.goal == "higher" else value <= target
    if met:
        return "Green"
    return "Amber" if abs(value - target) <= abs(target) * AMBER_BAND else "Red"
