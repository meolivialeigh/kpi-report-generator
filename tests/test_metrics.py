from __future__ import annotations

from pathlib import Path

import pytest

from kpi_report_generator.cli import main
from kpi_report_generator.metrics import load_kpi_definitions

BASE_CSV = "month,revenue,cost\n2026-01,1200,700\n2026-02,800,500\n"

# A complete definition file: --kpis replaces the bundled set rather than adding to it.
FIVE_KPIS = """
[[kpi]]
key = "revenue_total"
name = "Revenue"
formula = "revenue"
format = "currency"

[[kpi]]
key = "cost_total"
name = "Cost"
formula = "cost"
format = "currency"

[[kpi]]
key = "profit"
name = "Profit"
formula = "revenue - cost"
format = "currency"

[[kpi]]
key = "profit_margin"
name = "Profit margin"
formula = "profit / revenue * 100"
format = "percent"

[[kpi]]
key = "cost_ratio"
name = "Cost ratio"
formula = "cost / revenue * 100"
format = "percent"
target = 60.0
"""

ONE_KPI = """
[[kpi]]
key = "profit"
name = "Profit"
formula = "revenue - cost"
format = "currency"
"""


def write_csv(tmp_path: Path, text: str = BASE_CSV) -> Path:
    source = tmp_path / "input.csv"
    source.write_text(text, encoding="utf-8")
    return source


def write_kpis(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "kpis.toml"
    path.write_text(text, encoding="utf-8")
    return path


def run(tmp_path: Path, *, csv_text: str = BASE_CSV, kpis: str | None = None) -> tuple[int, str]:
    """Generate a report and return the exit code and the report text."""
    source = write_csv(tmp_path, csv_text)
    output = tmp_path / "report.md"
    argv = ["--input", str(source), "--output", str(output)]
    if kpis is not None:
        argv += ["--kpis", str(write_kpis(tmp_path, kpis))]
    exit_code = main(argv)
    return exit_code, output.read_text(encoding="utf-8") if output.exists() else ""


def run_bad_kpis(tmp_path: Path, kpis: str, capsys) -> str:
    """Run with a definition file expected to be refused, and return the error text."""
    exit_code, report = run(tmp_path, kpis=kpis)
    assert exit_code == 2
    assert report == ""
    return capsys.readouterr().err


# ---------------------------------------------------------------------------
# The refactor preserves the existing report
# ---------------------------------------------------------------------------


def test_bundled_definitions_produce_the_original_four_rows(tmp_path: Path) -> None:
    exit_code, report = run(tmp_path)

    assert exit_code == 0
    assert "| Revenue | $2,000.00 |" in report
    assert "| Cost | $1,200.00 |" in report
    assert "| Profit | $800.00 |" in report
    assert "| Profit margin | 40.0% |" in report


def test_bundled_file_declares_four_kpis_and_a_margin_target() -> None:
    definitions = load_kpi_definitions()

    assert [definition.key for definition in definitions] == [
        "revenue_total",
        "cost_total",
        "profit",
        "profit_margin",
    ]
    assert float(definitions[-1].target) == pytest.approx(35.0)


# ---------------------------------------------------------------------------
# A KPI can be added, renamed and reordered without touching Python
# ---------------------------------------------------------------------------


def test_a_fifth_kpi_needs_no_code_change(tmp_path: Path) -> None:
    exit_code, report = run(tmp_path, kpis=FIVE_KPIS)

    assert exit_code == 0
    assert "| Cost ratio | 60.0% |" in report


def test_a_definition_file_may_declare_a_single_kpi(tmp_path: Path) -> None:
    exit_code, report = run(tmp_path, kpis=ONE_KPI)

    assert exit_code == 0
    assert "| Profit | $800.00 |" in report
    assert "Revenue" not in report


def test_rows_appear_in_file_order(tmp_path: Path) -> None:
    reordered = """
[[kpi]]
key = "profit"
name = "Profit"
formula = "revenue - cost"
format = "currency"

[[kpi]]
key = "revenue_total"
name = "Revenue"
formula = "revenue"
format = "currency"
"""
    exit_code, report = run(tmp_path, kpis=reordered)

    assert exit_code == 0
    assert report.index("| Profit |") < report.index("| Revenue |")


def test_a_formula_may_reference_a_kpi_defined_above_it(tmp_path: Path) -> None:
    chained = """
[[kpi]]
key = "profit"
name = "Profit"
formula = "revenue - cost"
format = "currency"

[[kpi]]
key = "half_profit"
name = "Half of profit"
formula = "profit / 2"
format = "currency"
"""
    exit_code, report = run(tmp_path, kpis=chained)

    assert exit_code == 0
    assert "| Half of profit | $400.00 |" in report


def test_number_format_omits_the_currency_symbol(tmp_path: Path) -> None:
    plain = """
[[kpi]]
key = "revenue_total"
name = "Revenue"
formula = "revenue"
format = "number"
"""
    exit_code, report = run(tmp_path, kpis=plain)

    assert exit_code == 0
    assert "| Revenue | 2,000.00 |" in report


def test_unary_minus_is_arithmetic(tmp_path: Path) -> None:
    negated = """
[[kpi]]
key = "net_outflow"
name = "Net outflow"
formula = "-(revenue - cost)"
format = "currency"
"""
    exit_code, report = run(tmp_path, kpis=negated)

    assert exit_code == 0
    assert "| Net outflow | $-800.00 |" in report


# ---------------------------------------------------------------------------
# A formula is arithmetic and nothing else
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "formula",
    [
        "__import__('os').system('echo hurt')",
        "open('secret.txt').read()",
        "revenue.real",
        "lambda: revenue",
        "revenue > cost",
        "[revenue, cost]",
    ],
)
def test_refuses_a_formula_that_is_not_arithmetic(tmp_path: Path, capsys, formula: str) -> None:
    definition = f"""
[[kpi]]
key = "exploit"
name = "Exploit"
formula = "{formula}"
format = "number"
"""
    error = run_bad_kpis(tmp_path, definition, capsys)

    assert "exploit" in error
    assert "not allowed" in error or "only use" in error or "only contain" in error


@pytest.mark.parametrize("operator", ["**", "%", "//"])
def test_refuses_operators_outside_the_four(tmp_path: Path, capsys, operator: str) -> None:
    definition = f"""
[[kpi]]
key = "odd"
name = "Odd"
formula = "revenue {operator} cost"
format = "number"
"""
    error = run_bad_kpis(tmp_path, definition, capsys)

    assert "may only use + - * /" in error


def test_refuses_a_string_constant(tmp_path: Path, capsys) -> None:
    definition = """
[[kpi]]
key = "oops"
name = "Oops"
formula = "revenue + 'ten'"
format = "number"
"""
    error = run_bad_kpis(tmp_path, definition, capsys)

    assert "may only contain numbers" in error


def test_refuses_a_boolean_constant(tmp_path: Path, capsys) -> None:
    definition = """
[[kpi]]
key = "oops"
name = "Oops"
formula = "revenue + True"
format = "number"
"""
    error = run_bad_kpis(tmp_path, definition, capsys)

    assert "may only contain numbers" in error


def test_refuses_a_malformed_formula(tmp_path: Path, capsys) -> None:
    definition = """
[[kpi]]
key = "oops"
name = "Oops"
formula = "revenue +"
format = "number"
"""
    error = run_bad_kpis(tmp_path, definition, capsys)

    assert "not valid arithmetic" in error


# ---------------------------------------------------------------------------
# Names resolve when the file is read, not when the report is built
# ---------------------------------------------------------------------------


def test_refuses_an_unknown_name_and_lists_what_is_available(tmp_path: Path, capsys) -> None:
    definition = """
[[kpi]]
key = "oops"
name = "Oops"
formula = "revenue - overhead"
format = "currency"
"""
    error = run_bad_kpis(tmp_path, definition, capsys)

    assert "unknown name 'overhead'" in error
    assert "revenue" in error and "cost" in error


def test_refuses_a_formula_naming_a_kpi_defined_below_it(tmp_path: Path, capsys) -> None:
    forward = """
[[kpi]]
key = "margin"
name = "Margin"
formula = "profit / revenue * 100"
format = "percent"

[[kpi]]
key = "profit"
name = "Profit"
formula = "revenue - cost"
format = "currency"
"""
    error = run_bad_kpis(tmp_path, forward, capsys)

    assert "unknown name 'profit'" in error


def test_refuses_a_duplicate_key(tmp_path: Path, capsys) -> None:
    duplicate = """
[[kpi]]
key = "profit"
name = "Profit"
formula = "revenue - cost"
format = "currency"

[[kpi]]
key = "profit"
name = "Profit again"
formula = "revenue - cost"
format = "currency"
"""
    error = run_bad_kpis(tmp_path, duplicate, capsys)

    assert "already in use" in error


def test_refuses_a_key_that_shadows_a_base_value(tmp_path: Path, capsys) -> None:
    shadowing = """
[[kpi]]
key = "revenue"
name = "Revenue"
formula = "revenue"
format = "currency"
"""
    error = run_bad_kpis(tmp_path, shadowing, capsys)

    assert "already in use" in error


def test_refuses_a_key_that_is_not_a_lower_case_identifier(tmp_path: Path, capsys) -> None:
    definition = """
[[kpi]]
key = "Profit Margin"
name = "Profit margin"
formula = "revenue"
format = "currency"
"""
    error = run_bad_kpis(tmp_path, definition, capsys)

    assert "lower-case identifier" in error


# ---------------------------------------------------------------------------
# A name is written into a Markdown table, so it has to be plain text
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["Profit | and more", "<b>Profit</b>", "**Profit**"])
def test_refuses_a_name_that_is_not_plain_text(tmp_path: Path, capsys, name: str) -> None:
    definition = f"""
[[kpi]]
key = "profit"
name = "{name}"
formula = "revenue - cost"
format = "currency"
"""
    error = run_bad_kpis(tmp_path, definition, capsys)

    assert "plain text" in error


def test_refuses_a_blank_name(tmp_path: Path, capsys) -> None:
    definition = """
[[kpi]]
key = "profit"
name = "   "
formula = "revenue - cost"
format = "currency"
"""
    error = run_bad_kpis(tmp_path, definition, capsys)

    assert "non-empty string" in error


# ---------------------------------------------------------------------------
# The shape of the file itself
# ---------------------------------------------------------------------------


def test_refuses_a_file_with_no_kpi_blocks(tmp_path: Path, capsys) -> None:
    error = run_bad_kpis(tmp_path, "title = 'nothing here'\n", capsys)

    assert "at least one KPI" in error


def test_refuses_invalid_toml(tmp_path: Path, capsys) -> None:
    error = run_bad_kpis(tmp_path, "[[kpi]\nkey = 'profit'\n", capsys)

    assert "not valid TOML" in error


def test_refuses_a_missing_required_field(tmp_path: Path, capsys) -> None:
    definition = """
[[kpi]]
key = "profit"
formula = "revenue - cost"
"""
    error = run_bad_kpis(tmp_path, definition, capsys)

    assert "missing required field(s)" in error
    assert "name" in error and "format" in error


def test_refuses_an_unknown_format(tmp_path: Path, capsys) -> None:
    definition = """
[[kpi]]
key = "profit"
name = "Profit"
formula = "revenue - cost"
format = "dollars"
"""
    error = run_bad_kpis(tmp_path, definition, capsys)

    assert "format must be one of" in error


def test_refuses_a_non_numeric_target(tmp_path: Path, capsys) -> None:
    definition = """
[[kpi]]
key = "profit"
name = "Profit"
formula = "revenue - cost"
format = "currency"
target = "high"
"""
    error = run_bad_kpis(tmp_path, definition, capsys)

    assert "target must be a number" in error


def test_refuses_a_definition_file_that_does_not_exist(tmp_path: Path, capsys) -> None:
    source = write_csv(tmp_path)
    output = tmp_path / "report.md"

    exit_code = main(
        [
            "--input",
            str(source),
            "--output",
            str(output),
            "--kpis",
            str(tmp_path / "absent.toml"),
        ]
    )

    assert exit_code == 2
    assert "absent.toml" in capsys.readouterr().err
    assert not output.exists()


def test_a_broken_definition_file_is_refused_before_the_csv_is_read(
    tmp_path: Path, capsys
) -> None:
    """The KPI file is validated first, so its error is the one reported."""
    source = tmp_path / "input.csv"
    source.write_text("month,revenue\n2026-01,1200\n", encoding="utf-8")
    output = tmp_path / "report.md"

    exit_code = main(
        [
            "--input",
            str(source),
            "--output",
            str(output),
            "--kpis",
            str(write_kpis(tmp_path, "title = 'nothing here'\n")),
        ]
    )

    assert exit_code == 2
    error = capsys.readouterr().err
    assert "at least one KPI" in error
    assert "missing required columns" not in error


# ---------------------------------------------------------------------------
# Arithmetic edge cases
# ---------------------------------------------------------------------------


def test_a_zero_denominator_reports_zero_rather_than_crashing(tmp_path: Path) -> None:
    exit_code, report = run(tmp_path, csv_text="month,revenue,cost\n2026-01,0,0\n")

    assert exit_code == 0
    assert "| Profit margin | 0.0% |" in report


def test_a_cost_above_revenue_renders_a_negative_profit(tmp_path: Path) -> None:
    exit_code, report = run(tmp_path, csv_text="month,revenue,cost\n2026-01,100,400\n")

    assert exit_code == 0
    assert "| Profit | $-300.00 |" in report
