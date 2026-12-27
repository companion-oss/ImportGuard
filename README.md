# ImportGuard

**Audit what your CSV importer actually did.**

ImportGuard is a local command-line tool for detecting unexplained record-count
changes, rejected records that do not reconcile, and unexpected field
conversions in CSV ingestion. It runs the real pandas, DuckDB, Polars or PyArrow
reader on a snapshot of your file and compares its output with an independently
parsed reference and a contract you define.

It is not a new CSV parser, a general data-quality platform, or a guarantee of
losslessness. It is an experimental, focused import audit.

[Русский README](README.ru.md) · [MIT license](LICENSE)

## Quick start

Python 3.10+. Install only the engine you need from this source checkout:

```sh
python -m venv .venv
source .venv/bin/activate       # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install ".[pandas]"
importguard --version
```

Try a file containing text identifiers, literal NA/NULL values and amounts:

```csv
id,state,amount
0007,NA,1.50
0012,NULL,2.00
0020,"",3.25
```

```sh
importguard audit examples/customers.csv --engine pandas \
  --text id --text state --numeric amount
```

On pandas 3.1.2, this fails with `text_type_changed=3` and
`unexpected_null=3`: IDs lose leading zeroes and three different source strings
become missing values. The source file itself is valid CSV.

Now run with explicit import options:

```sh
importguard audit examples/customers.csv --profile examples/pandas-safe.json \
  --text id --text state --numeric amount
```

The corrected profile passes. To audit both profiles in the same run, pass
`--engine pandas --profile examples/pandas-safe.json`. Each profile is checked
against the same source contract, not against another engine's assumptions.

### Install all optional readers

```sh
python -m pip install ".[all]"
importguard audit examples/customers.csv \
  --engine pandas --engine duckdb --engine polars --engine arrow \
  --text id --text state --numeric amount --format json
```

Distribution name: `companion-importguard`; command/import name: `importguard`.
This source distribution is **not yet published on PyPI**.

## Why this exists

A successful parser call is not proof that all source records reached the
consumer. The initial research reproduced:

- DuckDB's missing-record/reject-log issue [#27906](https://github.com/duckdb/duckdb/issues/27906).
- DuckDB's late decimal rounding [#25824](https://github.com/duckdb/duckdb/issues/25824).
- Arrow's single-column null-row round-trip problem [#54535](https://github.com/apache/arrow/issues/54535).
- Incorrect or ignored type configuration in pandas [#72496](https://github.com/pandas-dev/pandas/issues/72496).
- Polars' differing interpretation of blank records [#30254](https://github.com/pola-rs/polars/issues/30254).

Many of these are preventable with explicit engine settings. ImportGuard is
designed to verify the settings on your input, not to replace upstream fixes.

### Reproduce the DuckDB accounting case

```sh
python -m pip install ".[duckdb]"
python examples/make_reject_fixture.py /tmp/payees.csv
importguard audit /tmp/payees.csv --profile examples/duckdb-rejects.json \
  --allow-rejected --key id --numeric id --numeric amount \
  --format json > report.json
```

The fixture uses synthetic data, takes about 23 MB on disk, and refuses to
overwrite an existing file. Choose a new local path on Windows.

Observed on DuckDB 2.0.1:

| Count | Result |
|---|---:|
| Source logical data records | 10,000 |
| Accepted | 3,526 |
| Observed rejected (distinct logical records) | 3,526 |
| Reference-skipped | 0 |
| Unaccounted count deficit | 2,948 |
| Missing keys | 2,948 |

Exit code 1, even when explicitly reported rejections are allowed. Results on
other engine versions may differ; an upstream fix should not be treated as a
test failure merely because it fixes the defect.

## How audits work

1. Read a bounded local byte snapshot and calculate its SHA-256.
2. Independently parse CSV records and source positions with Python's standard
   CSV reader, honoring the **reference** dialect.
3. Run each selected library with the actual specified options in an isolated
   temporary directory. DuckDB runs an in-memory connection with bound SQL
   parameters and can inspect its native rejection log.
4. Reconcile counts and column names; detect unknown explicit type/null rule
   column keys. Compare values by position when counts reconcile or by stable
   unique keys when specified.
5. Return an inspectable text or versioned JSON report and a CI-friendly exit
   code. The audit does not repair or modify the input.

ImportGuard never assumes one library's result is correct just because another
library agrees with it.

### Reference contract

| Option | Meaning |
|---|---|
| `--delimiter ,`, `--quotechar '"'`, `--encoding utf-8-sig` | Reference input dialect. These do **not** automatically override the engine profile. |
| `--text COLUMN` | Require the decoded field to become an equal string, without coercion. |
| `--numeric COLUMN` | Require a numeric scalar with equal finite decimal representation; allows e.g. `1.50` → `1.5`. Not an exact IEEE binary precision proof. |
| Unspecified column | Require the imported scalar's string representation to match the decoded field. An equal printed representation may hide type changes; use explicit text/numeric when type matters. |
| `--null-token TOKEN` | Treat exactly matching decoded field text as intended null, including `--null-token ""`. Repeatable and global across columns. No tokens are null by default. |
| `--blank-lines keep` (default) | Treat literal blank records as all-empty rows of the header's width. |
| `--blank-lines skip` | Exclude literal blank records from the expected accepted dataset; report the count separately. |
| `--key COLUMN` | Match records by stable, unique nonempty keys. Repeat for composite keys. Numeric keys use declared decimal equality. |
| `--allow-rejected` | Allow explicitly mapped reject records. Unaccounted records, malformed accepted rows, and missing reject logs still fail. |

Without a key, equal row counts allow an order-sensitive comparison. A count
mismatch disables positional comparison rather than producing misleading
per-cell diffs. Counts alone do not prove identity: balancing losses and
duplicates can cancel out. Keys improve this check, but identical duplicates
and semantic business rules remain outside the guarantee.

### Import profiles

A JSON profile explicitly names a real importer and its options:

```json
{
  "name": "stable-pandas",
  "engine": "pandas",
  "options": {
    "dtype": {"id": "string"},
    "keep_default_na": false
  }
}
```

Pass `--profile path.json` repeatedly. Names must be unique. Default profiles
are shorthand for `--engine ENGINE`; they do not force safer engine options.

The supported subset intentionally excludes callbacks, remote files, chunked
iterators, arbitrary SQL, and other non-local operations. See the allowlists in
[src/importguard/engines.py](src/importguard/engines.py).
For Arrow, use nested `read_options`, `parse_options`, and `convert_options`;
type strings use Arrow aliases. For Polars, schema overrides use names such as
`"String"` and `"Int64"`. DuckDB accepts native `read_csv` options, including
`columns`, `all_varchar`, and `store_rejects`.

### Reports and exit codes

```sh
importguard audit input.csv --engine duckdb --key id --format json > audit.json
```

- **0** — all requested checks passed.
- **1** — one or more profiles failed (findings or unsuccessful importer call).
- **2** — invalid input/configuration, missing optional engine, or unusable profile.

JSON includes schema `importguard/report/v1`, file hash, source and engine
versions/columns, actual types, contract/options, record counts, matching mode,
total finding counts and bounded examples with source record/physical line
locations. `observed_rejected=0` is **not proof** of zero rejections when the
reject log is unavailable or not requested.

Use `--max-findings N` to change sample limits; totals always include every
finding. `--redact` masks sampled values, keys and exceptions; filenames, column
names, options and declared tokens remain visible. Review reports before
sharing them. No telemetry, external service or upload is needed to audit.

## Python API

```python
from importguard import Contract, Profile, audit_file

report = audit_file(
    "examples/customers.csv",
    [Profile("default", "pandas"),
     Profile("explicit", "pandas", {
         "dtype": {"id": "string", "state": "string"},
         "keep_default_na": False,
     })],
    Contract(text=("id", "state"), numeric=("amount",)),
)
assert report["profiles"][1]["status"] == "pass"
```

## CI

```yaml
- run: python -m pip install ".[duckdb]"
- run: importguard audit data/input.csv --profile config/import-profile.json --key id
```

Only audit with the actual reader parameters used by your application; a CLI run
with a different profile cannot verify the application's production import.

## Scope and limitations (alpha)

- Header-bearing, local, uncompressed CSV (or explicitly configured delimiter).
  The reference dialect must be correct; CSV isn't self-describing.
- In-memory audit capped by default at 64 MiB and 250,000 logical records; the
  standard CSV reader's field-size limit also applies. Engine materialization
  can use several times the input size. No streaming/large-scale reconciliation.
- The reference CSV reader decodes quoted fields but does not preserve raw quote
  metadata: unquoted empty fields and quoted empty strings are indistinguishable
  without additional metadata. Global NULL tokens are explicit, not inferred.
- Native reject-log accounting is currently DuckDB-specific; other adapters
  observe output records but do not expose reject logs. Reject mapping assumes
  the engine's line numbers refer to the same source snapshot.
- Default checks are deliberately strict about scalar representation; dates,
  booleans, locale-specific decimals, string normalization, column projection,
  and planned transformations may need additional policy in a future version.
- This audits the immediate read result, not later transformations, exports,
  writes to databases, or downstream serialization (e.g. Arrow's dictionary
  conversion of duplicate names). Duplicate source headers fail rather than
  being silently collapsed.
- Engine APIs evolve; the first release was tested with pandas 3.1.2, DuckDB
  2.0.1, Polars 2.2.0, and PyArrow 25.0.1. See tests for details. No broad
  production compatibility or completeness claims are made.

## Development

```sh
python -m pip install -e ".[all,test]"
python -m pytest -q
ruff check .
python -m build
```

Tests include reference parsing, multiline records, malformed rows, key-based
reconciliation, redaction, CLI codes, corrected configs and real engine
regressions. See [CONTRIBUTING.md](CONTRIBUTING.md).

License: MIT.
