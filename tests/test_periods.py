"""Tests for the calendar period: its format, its ordering, and the starter CSV."""

from __future__ import annotations

from pathlib import Path

import pytest

from kpi_report_generator.cli import main

HEADER = "month,revenue,cost\n"


def write_csv(path: Path, rows: str) -> Path:
    path.write_text(HEADER + rows, encoding="utf-8")
    return path


@pytest.mark.parametrize(
    "month",
    [
        "banana",
        "!!!",
        "1999-13",
        "2026-00",
        "2026-1",
        "202601",
        "2026/01",
        "0226-01",
        "2100-01",
        "2026-01-15",
    ],
)
def test_rejects_month_that_is_not_a_calendar_period(tmp_path: Path, capsys, month: str) -> None:
    source = write_csv(tmp_path / "input.csv", f"{month},100,50\n")
    output = tmp_path / "report.md"

    exit_code = main(["--input", str(source), "--output", str(output)])

    assert exit_code == 2
    assert "month must be a calendar period in YYYY-MM form" in capsys.readouterr().err
    assert not output.exists()


def test_rejects_blank_month(tmp_path: Path, capsys) -> None:
    source = write_csv(tmp_path / "input.csv", "   ,100,50\n")
    output = tmp_path / "report.md"

    exit_code = main(["--input", str(source), "--output", str(output)])

    assert exit_code == 2
    assert "row 2: month must not be blank" in capsys.readouterr().err


def test_rejects_duplicate_period(tmp_path: Path, capsys) -> None:
    source = write_csv(tmp_path / "input.csv", "2026-01,100,50\n2026-01,100,50\n")
    output = tmp_path / "report.md"

    exit_code = main(["--input", str(source), "--output", str(output)])

    assert exit_code == 2
    assert "duplicate period: 2026-01 appears more than once" in capsys.readouterr().err
    assert not output.exists()


def test_rejects_gap_and_names_the_missing_periods(tmp_path: Path, capsys) -> None:
    source = write_csv(tmp_path / "input.csv", "2026-01,100,50\n2026-04,100,50\n")
    output = tmp_path / "report.md"

    exit_code = main(["--input", str(source), "--output", str(output)])

    assert exit_code == 2
    error = capsys.readouterr().err
    assert "missing period(s) between 2026-01 and 2026-04: 2026-02, 2026-03" in error
    assert "0 revenue and 0 cost" in error
    assert not output.exists()


def test_detects_gap_across_a_year_boundary(tmp_path: Path, capsys) -> None:
    """2025-12 and 2026-01 are adjacent; 2025-12 and 2026-02 are not."""
    source = write_csv(tmp_path / "input.csv", "2025-12,100,50\n2026-02,100,50\n")
    output = tmp_path / "report.md"

    exit_code = main(["--input", str(source), "--output", str(output)])

    assert exit_code == 2
    assert "missing period(s) between 2025-12 and 2026-02: 2026-01" in capsys.readouterr().err


def test_accepts_consecutive_periods_across_a_year_boundary(tmp_path: Path) -> None:
    source = write_csv(tmp_path / "input.csv", "2025-12,100,50\n2026-01,100,50\n")
    output = tmp_path / "report.md"

    assert main(["--input", str(source), "--output", str(output)]) == 0
    assert "| Revenue | $200.00 |" in output.read_text(encoding="utf-8")


def test_truncates_a_long_run_of_missing_periods(tmp_path: Path, capsys) -> None:
    source = write_csv(tmp_path / "input.csv", "2026-01,100,50\n2027-01,100,50\n")
    output = tmp_path / "report.md"

    exit_code = main(["--input", str(source), "--output", str(output)])

    assert exit_code == 2
    error = capsys.readouterr().err
    assert "2026-02, 2026-03, 2026-04, 2026-05, 2026-06, 2026-07 and 5 more" in error


def test_accepts_periods_supplied_out_of_order(tmp_path: Path) -> None:
    """An unsorted export is sound data, so it is sorted rather than refused."""
    source = write_csv(
        tmp_path / "input.csv",
        "2026-03,300,100\n2026-01,100,50\n2026-02,200,75\n",
    )
    output = tmp_path / "report.md"

    exit_code = main(["--input", str(source), "--output", str(output)])

    assert exit_code == 0
    report = output.read_text(encoding="utf-8")
    assert "Source rows: 3" in report
    assert "| Revenue | $600.00 |" in report
    assert "| Cost | $225.00 |" in report


def test_accepts_a_single_period(tmp_path: Path) -> None:
    """One row has no neighbour to compare, so neither check applies."""
    source = write_csv(tmp_path / "input.csv", "2026-01,100,50\n")
    output = tmp_path / "report.md"

    assert main(["--input", str(source), "--output", str(output)]) == 0


def test_init_writes_a_starter_csv_that_produces_a_report(tmp_path: Path, capsys) -> None:
    starter = tmp_path / "nested" / "starter.csv"
    output = tmp_path / "report.md"

    assert main(["--init", str(starter)]) == 0
    assert "wrote starter CSV to" in capsys.readouterr().out
    assert starter.read_text(encoding="utf-8").startswith("month,revenue,cost\n")

    assert main(["--input", str(starter), "--output", str(output)]) == 0
    assert "Source rows: 3" in output.read_text(encoding="utf-8")


def test_init_refuses_to_overwrite_an_existing_file(tmp_path: Path, capsys) -> None:
    existing = write_csv(tmp_path / "ledger.csv", "2026-01,999,1\n")
    before = existing.read_text(encoding="utf-8")

    exit_code = main(["--init", str(existing)])

    assert exit_code == 2
    assert "refusing to overwrite existing file" in capsys.readouterr().err
    assert existing.read_text(encoding="utf-8") == before


def test_requires_input_and_output_when_not_initialising(capsys) -> None:
    exit_code = main(["--title", "No Files Given"])

    assert exit_code == 2
    assert (
        capsys.readouterr().err
        == "error: the following arguments are required: --input, --output\n"
    )
