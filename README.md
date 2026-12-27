# ImportGuard

ImportGuard checks what actually happens when you import a CSV file. It runs
the reader you specify and compares the result with the source data.

A successful import can still drop records, strip leading zeros from an ID,
or convert a literal `NA` to a missing value. ImportGuard reports these
differences against the rules you set.

[Русский](https://github.com/companion-oss/ImportGuard/blob/main/README.ru.md)

## Installation

Requires Python 3.10 or later.

```sh
python -m pip install "companion-importguard[pandas]"
```

Choose the reader extra you need: `pandas`, `duckdb`, `polars`, or `arrow`.
Use `companion-importguard[all]` to install all four. See
[PyPI](https://pypi.org/project/companion-importguard/) for published versions.

To follow the examples below, clone the repository:

```sh
git clone https://github.com/companion-oss/ImportGuard.git
cd ImportGuard
```

## Example

Consider [this CSV](https://github.com/companion-oss/ImportGuard/blob/main/examples/customers.csv):

```csv
id,state,amount
0007,NA,1.50
0012,NULL,2.00
0020,"",3.25
```

The IDs and states are meant to remain strings. Amounts are numbers.

```sh
importguard audit examples/customers.csv --engine pandas \
  --text id --text state --numeric amount --max-findings 2
```

With pandas 3.1.2, ImportGuard reports (excerpt):

```text
ImportGuard 0.1.0 | FAIL
  Findings: text_type_changed=3, unexpected_null=3
  ERROR text_type_changed [record 1 (line 2), column 'id']: Column declared as text was imported with a non-text value.
    source_value: '0007'
    imported_value: '7'
  ERROR unexpected_null [record 1 (line 2), column 'state']: Non-null source value was imported as missing.
    source_value: 'NA'
    imported_value: None
```

Run the same audit with an [explicit reader profile](https://github.com/companion-oss/ImportGuard/blob/main/examples/pandas-safe.json):

```sh
importguard audit examples/customers.csv --profile examples/pandas-safe.json \
  --text id --text state --numeric amount
```

This passes. The source stays unchanged; only the reader configuration differs.

## What it checks

- Missing and extra records, including record reconciliation against DuckDB's reject log.
- Header changes and unknown columns referenced by reader options.
- Changes to text, numeric and null values.
- Record matching by unique key (`--key id`) or by position when counts agree.
- Multiple reader profiles against the same input.

Reports are available as text or JSON (`--format json`). The CLI returns a
nonzero exit code when a check fails, so it can run in CI. There is also a
[Python API](https://github.com/companion-oss/ImportGuard/blob/main/docs/usage.md#python-api).

## Documentation

- [Usage and configuration](https://github.com/companion-oss/ImportGuard/blob/main/docs/usage.md) — contracts, reader profiles, reports and CI.
- [Reproducible cases](https://github.com/companion-oss/ImportGuard/blob/main/docs/reproductions.md) — examples of real import problems.
- [Design and limitations](https://github.com/companion-oss/ImportGuard/blob/main/docs/limitations.md) — how comparisons work and what they cannot establish.

ImportGuard is an early alpha. It currently audits local, header-bearing CSV
files in memory; the default limits are 64 MiB and 250,000 records. It checks
the immediate reader result, not the rest of an ETL pipeline.

## Contributing

Bug reports with small, synthetic CSV reproductions are welcome. See
[CONTRIBUTING.md](https://github.com/companion-oss/ImportGuard/blob/main/CONTRIBUTING.md) for development instructions.

Licensed under [MIT](https://github.com/companion-oss/ImportGuard/blob/main/LICENSE).
