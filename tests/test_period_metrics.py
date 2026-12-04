from __future__ import annotations

from pathlib import Path

from kpi_report_generator.cli import main

# Totals: revenue 2000, cost 1200, profit 800, margin 40.0%.
# 2026-01 margin is 500/1200 = 41.7%; 2026-02 is 300/800 = 37.5%.
TWO_PERIODS = "month,revenue,cost\n2026-01,1200,700\n2026-02,800,500\n"
ONE_PERIOD = "month,revenue,cost\n2026-01,1200,700\n"

CURRENCY_ONLY = """
[[kpi]]
key = "revenue_total"
name = "Revenue"
formula = "revenue"
format = "currency"

[[kpi]]
key = "profit"
name = "Profit"
formula = "revenue - cost"
format = "currency"
"""


def margin_kpis(target: float, goal: str = "higher") -> str:
    return f"""
[[kpi]]
key = "profit_margin"
name = "Profit margin"
formula = "(revenue - cost) / revenue * 100"
format = "percent"
target = {target}
goal = "{goal}"
"""


def run(tmp_path: Path, *, csv_text: str = TWO_PERIODS, kpis: str | None = None) -> tuple[int, str]:
    source = tmp_path / "input.csv"
    source.write_text(csv_text, encoding="utf-8")
    output = tmp_path / "report.md"
    argv = ["--input", str(source), "--output", str(output)]
    if kpis is not None:
        path = tmp_path / "kpis.toml"
        path.write_text(kpis, encoding="utf-8")
        argv += ["--kpis", str(path)]
    exit_code = main(argv)
    return exit_code, output.read_text(encoding="utf-8") if output.exists() else ""


def section(report: str, heading: str) -> str:
    """The lines under one `## heading`, so a test cannot match the wrong table."""
    assert f"## {heading}" in report, f"no '## {heading}' section in report"
    body = report.split(f"## {heading}\n", 1)[1]
    return body.split("\n## ", 1)[0]


# ---------------------------------------------------------------------------
# The totals table is unchanged
# ---------------------------------------------------------------------------


def test_the_totals_table_still_leads_the_report(tmp_path: Path) -> None:
    exit_code, report = run(tmp_path)

    assert exit_code == 0
    assert report.startswith("# KPI Report\n\nSource rows: 2\n\n| KPI | Value |\n| --- | ---: |\n")
    assert "| Revenue | $2,000.00 |" in report
    assert "| Profit margin | 40.0% |" in report


# ---------------------------------------------------------------------------
# By period
# ---------------------------------------------------------------------------


def test_each_period_gets_its_own_row(tmp_path: Path) -> None:
    exit_code, report = run(tmp_path)
    table = section(report, "By period")

    assert exit_code == 0
    assert "| 2026-01 | $1,200.00 | $700.00 | $500.00 | 41.7% |" in table
    assert "| 2026-02 | $800.00 | $500.00 | $300.00 | 37.5% |" in table


def test_period_columns_are_the_declared_kpis(tmp_path: Path) -> None:
    _, report = run(tmp_path, kpis=CURRENCY_ONLY)
    table = section(report, "By period")

    assert table.splitlines()[1] == "| Period | Revenue | Profit |"


def test_a_period_margin_is_its_own_not_the_total(tmp_path: Path) -> None:
    """The point of the per-period table: 41.7% and 37.5% average to 40.0%, and all three appear."""
    _, report = run(tmp_path)

    assert "| Profit margin | 40.0% |" in report
    assert "41.7%" in section(report, "By period")
    assert "37.5%" in section(report, "By period")


def test_a_single_period_still_gets_a_period_table(tmp_path: Path) -> None:
    _, report = run(tmp_path, csv_text=ONE_PERIOD)

    assert "| 2026-01 | $1,200.00 | $700.00 | $500.00 | 41.7% |" in section(report, "By period")


# ---------------------------------------------------------------------------
# Month over month
# ---------------------------------------------------------------------------


def test_a_single_period_has_no_month_over_month_section(tmp_path: Path) -> None:
    _, report = run(tmp_path, csv_text=ONE_PERIOD)

    assert "## Month over month" not in report


def test_the_first_period_has_no_change_row(tmp_path: Path) -> None:
    _, report = run(tmp_path)
    table = section(report, "Month over month")

    assert "2026-02" in table
    assert "2026-01" not in table


def test_a_currency_kpi_changes_by_a_percentage(tmp_path: Path) -> None:
    _, report = run(tmp_path)
    table = section(report, "Month over month")

    # Revenue 1200 -> 800 is -33.3%; cost 700 -> 500 is -28.6%; profit 500 -> 300 is -40.0%.
    assert "| 2026-02 | -33.3% | -28.6% | -40.0% | -4.2 pp |" in table


def test_a_percentage_kpi_changes_by_percentage_points(tmp_path: Path) -> None:
    """A margin falling 41.7% to 37.5% has lost 4.2 points, not 4.2 percent."""
    _, report = run(tmp_path, kpis=margin_kpis(35.0))
    table = section(report, "Month over month")

    assert "| 2026-02 | -4.2 pp |" in table


def test_the_change_is_computed_from_values_not_from_the_rounded_display(tmp_path: Path) -> None:
    """Margins display as 33.3% and 42.9%, whose difference looks like 9.6 points.

    The real difference is 9.5238..., so the change must come from the values rather
    than from what the table printed.
    """
    awkward = "month,revenue,cost\n2026-01,3,2\n2026-02,7,4\n"
    _, report = run(tmp_path, csv_text=awkward, kpis=margin_kpis(35.0))

    assert "| 2026-01 | 33.3% |" in section(report, "By period")
    assert "| 2026-02 | 42.9% |" in section(report, "By period")
    assert "| 2026-02 | +9.5 pp |" in section(report, "Month over month")


def test_growth_from_zero_is_reported_as_not_applicable(tmp_path: Path) -> None:
    """0 to 500 is not an increase of any percentage, so no figure is invented."""
    from_nothing = "month,revenue,cost\n2026-01,0,0\n2026-02,500,100\n"
    _, report = run(tmp_path, csv_text=from_nothing, kpis=CURRENCY_ONLY)
    table = section(report, "Month over month")

    assert "| 2026-02 | n/a | n/a |" in table


# ---------------------------------------------------------------------------
# Against target
# ---------------------------------------------------------------------------


def test_no_target_means_no_target_section(tmp_path: Path) -> None:
    _, report = run(tmp_path, kpis=CURRENCY_ONLY)

    assert "## Against target" not in report


def test_a_met_target_is_green_with_a_signed_variance(tmp_path: Path) -> None:
    _, report = run(tmp_path, kpis=margin_kpis(35.0))
    table = section(report, "Against target")

    assert "| Profit margin | 40.0% | 35.0% | +5.0 pp | Green |" in table


def test_a_near_miss_is_amber(tmp_path: Path) -> None:
    """40.0 against a target of 42.0 is 2.0 short, inside the 10% band of 4.2."""
    _, report = run(tmp_path, kpis=margin_kpis(42.0))

    assert "| -2.0 pp | Amber |" in section(report, "Against target")


def test_a_clear_miss_is_red(tmp_path: Path) -> None:
    """40.0 against a target of 60.0 is 20.0 short, well outside the band of 6.0."""
    _, report = run(tmp_path, kpis=margin_kpis(60.0))

    assert "| -20.0 pp | Red |" in section(report, "Against target")


def test_a_lower_is_better_target_is_met_by_being_under_it(tmp_path: Path) -> None:
    _, report = run(tmp_path, kpis=margin_kpis(45.0, goal="lower"))

    assert "| -5.0 pp | Green |" in section(report, "Against target")


def test_a_lower_is_better_target_is_missed_by_being_over_it(tmp_path: Path) -> None:
    """The same value and the same direction of variance, graded the other way."""
    _, report = run(tmp_path, kpis=margin_kpis(30.0, goal="lower"))

    assert "| +10.0 pp | Red |" in section(report, "Against target")


def test_refuses_an_unknown_goal(tmp_path: Path, capsys) -> None:
    exit_code, report = run(tmp_path, kpis=margin_kpis(35.0, goal="sideways"))

    assert exit_code == 2
    assert report == ""
    assert "goal must be" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# All three sections follow the definition file
# ---------------------------------------------------------------------------


def test_a_custom_definition_set_drives_every_section(tmp_path: Path) -> None:
    single = """
[[kpi]]
key = "cost_ratio"
name = "Cost ratio"
formula = "cost / revenue * 100"
format = "percent"
target = 55.0
goal = "lower"
"""
    exit_code, report = run(tmp_path, kpis=single)

    assert exit_code == 0
    assert section(report, "By period").splitlines()[1] == "| Period | Cost ratio |"
    assert section(report, "Month over month").splitlines()[1] == "| Period | Cost ratio |"
    assert "| Cost ratio |" in section(report, "Against target")
    assert "Revenue" not in report
