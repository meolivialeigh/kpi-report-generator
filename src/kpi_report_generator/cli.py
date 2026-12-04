from __future__ import annotations

import argparse
import csv
import re
import sys
import unicodedata
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Sequence

from .metrics import KpiConfigError, evaluate_kpis, load_kpi_definitions

# ---------------------------------------------------------------------------
# Validation rules and fixed content
# ---------------------------------------------------------------------------

REQUIRED_COLUMNS = ("month", "revenue", "cost")
MARKUP_SENSITIVE_TITLE_CHARACTERS = frozenset("<>[]()!*_`~\\")

# A calendar period: a four-digit year from 1900 to 2099, then a month from 01 to 12.
PERIOD_PATTERN = re.compile(r"(?:19|20)\d{2}-(?:0[1-9]|1[0-2])")

# Written by --init. Three consecutive periods, so a report can be generated from
# the result immediately and the required shape is apparent.
STARTER_CSV = (
    "month,revenue,cost\n"
    "2026-01,125000.00,78250.00\n"
    "2026-02,132500.00,80100.00\n"
    "2026-03,141000.00,86200.00\n"
)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class ValidationError(ValueError):
    """Raised when an input CSV cannot support a reliable KPI calculation."""


# ---------------------------------------------------------------------------
# Representing and comparing the period
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Record:
    month: str
    revenue: Decimal
    cost: Decimal

    @property
    def period_index(self) -> int:
        """The period as a count of months, so periods can be ordered and subtracted.

        ``2026-01`` and ``2025-12`` are adjacent, but comparing them as strings or
        as (year, month) pairs does not say so. Collapsing the period to a single
        integer makes "the next month" a difference of exactly one, across a year
        boundary as much as within a year.
        """
        year, month = self.month.split("-")
        return int(year) * 12 + int(month) - 1


def period_label(period_index: int) -> str:
    """Render a month count back as ``YYYY-MM``, for naming periods in error messages."""
    year, month = divmod(period_index, 12)
    return f"{year:04d}-{month + 1:02d}"


def format_period_list(periods: Sequence[str], limit: int = 6) -> str:
    """Join period labels, truncating a long run so the message stays readable."""
    if len(periods) <= limit:
        return ", ".join(periods)
    return f"{', '.join(periods[:limit])} and {len(periods) - limit} more"


# ---------------------------------------------------------------------------
# Input: reading and validating the CSV
# ---------------------------------------------------------------------------


def load_records(path: Path) -> list[Record]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        columns = reader.fieldnames or []
        missing = [column for column in REQUIRED_COLUMNS if column not in columns]
        if missing:
            raise ValidationError(f"missing required columns: {', '.join(missing)}")

        records: list[Record] = []
        for row_number, row in enumerate(reader, start=2):
            month = parse_period(row["month"], row_number)
            revenue = parse_amount(row["revenue"], "revenue", row_number)
            cost = parse_amount(row["cost"], "cost", row_number)
            records.append(Record(month=month, revenue=revenue, cost=cost))

    if not records:
        raise ValidationError("input CSV must contain at least one data row")
    return order_periods(records)


def parse_period(value: str | None, row_number: int) -> str:
    """Require a real calendar period, so the month can be compared rather than only displayed."""
    month = (value or "").strip()
    if not month:
        raise ValidationError(f"row {row_number}: month must not be blank")
    if not PERIOD_PATTERN.fullmatch(month):
        raise ValidationError(
            f"row {row_number}: month must be a calendar period in YYYY-MM form "
            f"between 1900-01 and 2099-12, not {month!r}"
        )
    return month


def order_periods(records: list[Record]) -> list[Record]:
    """Sort records by period, refusing a repeated period or a hole in the series.

    Input order carries no meaning: a ledger exported one month at a time arrives
    unsorted, and that file is sound, so it is sorted rather than refused. The other
    two cases are not sound. A repeated period doubles every total it touches, and a
    missing period makes growth measured across the hole a wrong figure rather than a
    smaller one, so both are refused and the message names the remedy.
    """
    ordered = sorted(records, key=lambda record: record.period_index)
    for previous, current in zip(ordered, ordered[1:]):
        distance = current.period_index - previous.period_index
        if distance == 0:
            raise ValidationError(
                f"duplicate period: {current.month} appears more than once; "
                "combine the rows into one"
            )
        if distance > 1:
            missing = [
                period_label(index)
                for index in range(previous.period_index + 1, current.period_index)
            ]
            raise ValidationError(
                f"missing period(s) between {previous.month} and {current.month}: "
                f"{format_period_list(missing)}; add each as a row with 0 revenue "
                "and 0 cost if there was no activity"
            )
    return ordered


def parse_amount(value: str | None, name: str, row_number: int) -> Decimal:
    try:
        amount = Decimal((value or "").strip())
    except InvalidOperation as error:
        raise ValidationError(f"row {row_number}: {name} must be a number") from error
    if not amount.is_finite() or amount < 0:
        raise ValidationError(f"row {row_number}: {name} must be non-negative")
    return amount


# ---------------------------------------------------------------------------
# The report title
# ---------------------------------------------------------------------------


def validate_title(title: str) -> None:
    """Require a single-line plain-text title so it cannot inject Markdown or HTML."""
    if chr(13) in title or chr(10) in title or any(
        character in MARKUP_SENSITIVE_TITLE_CHARACTERS for character in title
    ):
        raise ValidationError("title contains Markdown or HTML syntax")


# ---------------------------------------------------------------------------
# The starter CSV written by --init
# ---------------------------------------------------------------------------


def write_starter_csv(path: Path) -> None:
    """Write a correctly shaped starter CSV, refusing to overwrite an existing file.

    --init is run while exploring the tool, which is exactly when the file it points
    at may be a ledger somebody has just typed up, so an existing path is an error
    rather than a target.
    """
    if path.exists():
        raise ValidationError(f"refusing to overwrite existing file: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(STARTER_CSV, encoding="utf-8")


# ---------------------------------------------------------------------------
# Command-line entry point
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate a Markdown KPI report from a CSV file.")
    parser.add_argument("--input", type=Path, help="CSV input file")
    parser.add_argument("--output", type=Path, help="Markdown report path")
    parser.add_argument("--title", default="KPI Report", help="Report title")
    parser.add_argument(
        "--init",
        type=Path,
        metavar="PATH",
        help="Write a starter CSV to PATH and exit without generating a report",
    )
    parser.add_argument(
        "--kpis",
        type=Path,
        metavar="PATH",
        help="TOML file of KPI definitions (default: the bundled kpis.toml)",
    )
    args = parser.parse_args(argv)

    if args.init is not None:
        try:
            write_starter_csv(args.init)
        except (OSError, ValidationError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        print(f"wrote starter CSV to {args.init}")
        return 0

    # --input and --output are required for a report but meaningless alongside --init,
    # so the requirement is enforced here rather than declared on the arguments.
    omitted = [
        name
        for name, value in (("--input", args.input), ("--output", args.output))
        if value is None
    ]
    if omitted:
        print(
            f"error: the following arguments are required: {', '.join(omitted)}",
            file=sys.stderr,
        )
        return 2

    if any(unicodedata.category(character) == "Cc" for character in args.title):
        print("error: title must not contain control characters", file=sys.stderr)
        return 2

    # The definitions are read before the CSV so a broken KPI file fails immediately
    # rather than after the input has been parsed.
    try:
        validate_title(args.title)
        definitions = load_kpi_definitions(args.kpis)
        records = load_records(args.input)
    except UnicodeDecodeError:
        print("error: invalid UTF-8 input", file=sys.stderr)
        return 2
    except (OSError, ValidationError, KpiConfigError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    base_values = {
        "revenue": sum((record.revenue for record in records), Decimal()),
        "cost": sum((record.cost for record in records), Decimal()),
    }
    try:
        results = evaluate_kpis(definitions, base_values)
    except KpiConfigError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    report = "\n".join(
        [
            f"# {args.title}",
            "",
            f"Source rows: {len(records)}",
            "",
            "| KPI | Value |",
            "| --- | ---: |",
            *(f"| {result.definition.name} | {result.formatted} |" for result in results),
            "",
        ]
    )
    try:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report, encoding="utf-8")
    except OSError:
        print("error: unable to write output", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
