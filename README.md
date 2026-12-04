# KPI Report Generator

A small, dependency-free Python CLI that turns a monthly financial CSV into a clear Markdown KPI report. It is designed as a focused portfolio example of input validation, deterministic calculations, automated tests, and CI—not as a production finance system.

Forked from [bastiendfd/kpi-report-generator](https://github.com/bastiendfd/kpi-report-generator) for BAN 701. The original validated the money columns and wrote a Markdown table of total revenue, cost, profit and margin; it checked that `month` was non-empty and then never read it again, and its four KPIs were hard-coded.

## What it does

- Reads CSV records with `month`, `revenue`, and `cost` columns.
- Requires `month` in `YYYY-MM` form, and refuses a repeated period or a gap in the series.
- Validates required columns, numeric finite values, and non-negative revenue/cost.
- Calculates the KPIs declared in [`kpis.toml`](src/kpi_report_generator/kpis.toml) — revenue, cost, profit and profit margin by default.
- Writes a portable Markdown report: the totals, then each period, the month-over-month move, and variance against any target declared.
- Includes only synthetic sample data; no real customer, employer, or personal data is included.

## Improvements in this fork

Each was built on its own branch and merged by pull request; the pull requests carry the full reasoning.

**1. A real period** — `feature/period-validation`. `month` was validated as non-empty and then never read, so a repeated month doubled every total and a missing month passed unnoticed. Months are now `YYYY-MM` bounded to 1900–2099. An out-of-order file is sorted, a duplicate or a gap is refused with a message naming the remedy, and `--init` writes a correctly-shaped starter CSV.

*Changed from the proposal:* `--allow-gaps` was dropped. It would have admitted a file with a hole, and growth measured across a hole is a wrong figure rather than a smaller one.

**2. Declarative KPIs** — `feature/declarative-kpis`. Adding a KPI meant editing the arithmetic, the table row and the tests. A KPI is now a `[[kpi]]` block in `kpis.toml`, and `--kpis PATH` swaps in a different set without touching code. Formulas are evaluated by walking Python's parse tree and permitting only arithmetic over names and numbers, never `eval`; a formula may reference only the base values and a KPI defined above it, so a circular definition cannot be written.

*Changed from the proposal:* `requires-python` moved from 3.10 to 3.11, where `tomllib` entered the standard library. A 3.10 floor would mean adding the TOML dependency that TOML was chosen to avoid.

**3. Per-period metrics** — `feature/period-metrics`. With the period real and the KPIs declarative, the report gains figures that could not exist before. Three sections sit below the totals: **By period**, each KPI against one period's own revenue and cost; **Month over month**, the move from each period to the next; and **Against target**, with variance and a Green, Amber or Red status. A percentage KPI moves in percentage *points* rather than percent — a margin going 38.6% to 40.0% rose 1.4 points — and the move is computed from the values, not from the rounded display. Grading a target needs a direction, so `kpis.toml` gained one field, `goal`, defaulting to `"higher"`.

*Changed from the proposal:* cumulative totals and best and worst month were proposed and are not here. The three sections above change what a reader can conclude; those two restate figures already on the page.

## Quick start

Requires Python 3.11+.

```bash
python -m pip install -e ".[dev]"
python -m kpi_report_generator.cli \
  --input data/sample_monthly_financials.csv \
  --output reports/q1-2026.md \
  --title "Q1 2026 KPI Snapshot"
```

The same functionality is available after installation as `kpi-report`. To see the expected input shape, write a starter CSV with `kpi-report --init data/my-ledger.csv`.

Example output:

```markdown
# Q1 2026 KPI Snapshot

Source rows: 3

| KPI | Value |
| --- | ---: |
| Revenue | $398,500.00 |
| Cost | $244,550.00 |
| Profit | $153,950.00 |
| Profit margin | 38.6% |

## By period

| Period | Revenue | Cost | Profit | Profit margin |
| --- | ---: | ---: | ---: | ---: |
| 2026-01 | $125,000.00 | $78,250.00 | $46,750.00 | 37.4% |
| 2026-02 | $132,500.00 | $80,100.00 | $52,400.00 | 39.5% |
| 2026-03 | $141,000.00 | $86,200.00 | $54,800.00 | 38.9% |

## Month over month

| Period | Revenue | Cost | Profit | Profit margin |
| --- | ---: | ---: | ---: | ---: |
| 2026-02 | +6.0% | +2.4% | +12.1% | +2.1 pp |
| 2026-03 | +6.4% | +7.6% | +4.6% | -0.7 pp |

## Against target

| KPI | Value | Target | Variance | Status |
| --- | ---: | ---: | ---: | --- |
| Profit margin | 38.6% | 35.0% | +3.6 pp | Green |
```

A percentage KPI moves in percentage points, not percent: the margin rising 37.4% to 39.5% is `+2.1 pp`. Currency and plain numbers move by percentage.

## Input format

```csv
month,revenue,cost
2026-01,125000.00,78250.00
2026-02,132500.00,80100.00
```

The CLI returns exit code `2` and prints a useful error message when the CSV has missing columns, a month that is not a calendar period, a repeated period, a gap in the series, invalid numeric values, negative amounts, or no data rows. Report titles must be single-line plain text: HTML and Markdown formatting syntax are rejected so the title cannot alter the report structure.

## Defining KPIs

Each `[[kpi]]` block in [`kpis.toml`](src/kpi_report_generator/kpis.toml) is one row of the report:

```toml
[[kpi]]
key = "profit_margin"
name = "Profit margin"
formula = "profit / revenue * 100"
format = "percent"
target = 35.0
```

A formula may use `+ - * /` and numbers over `revenue`, `cost`, and the key of any KPI defined above it. `format` is `currency`, `percent` or `number`, and fixes the decimal places. `--kpis PATH` replaces the bundled set rather than adding to it.

## Testing

```bash
python -m pytest
```

- `tests/test_cli.py` — the original project's suite, unchanged.
- `tests/test_periods.py` — period format, ordering, duplicates, gaps, and `--init`.
- `tests/test_metrics.py` — KPI declaration, formula evaluation, and the refusals that keep a formula arithmetic.
- `tests/test_period_metrics.py` — the per-period, month-over-month and target sections.

The declarative refactor was also checked by running the pre-fork version and the current one against the sample CSV and diffing the reports: identical, so the KPIs became declarations without the output moving.

## Limitations

This project deliberately keeps the reporting scope small. It does not provide accounting controls, currency conversion, period reconciliation, tax treatment, authentication, multi-tenant storage, audit trails, or regulatory compliance. Review source data and outputs before using them for decisions.

Targets grade the total, not each period. Formulas are arithmetic only — no functions, conditionals or comparisons — so a KPI needing one of those still needs code.

## Use of generative AI

Claude (Anthropic) was used to explore the original codebase and to draft the implementation, tests and documentation for each improvement. Every file was read and approved before it was committed, each improvement was verified by running the full test suite, and the declarative refactor was diffed against the pre-fork output rather than assumed equivalent. The decisions recorded above — dropping `--allow-gaps`, raising the Python floor, refusing `**` in formulas — were reviewed and accepted individually.

## Security

See [SECURITY.md](SECURITY.md) for vulnerability reporting guidance.

## License

This repository is available under the [MIT License](LICENSE).
