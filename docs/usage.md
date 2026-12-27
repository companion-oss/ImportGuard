# Usage and configuration

Commands in this guide assume you are in the repository root. See
[Installation](../README.md#installation) to set up a reader.

## Quick start

Example input with text identifiers, literal NA/NULL values and amounts:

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
See the [release page](https://github.com/companion-oss/ImportGuard/releases) for distribution files.

## Reference contract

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

## Import profiles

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
[src/importguard/engines.py](../src/importguard/engines.py).
For Arrow, use nested `read_options`, `parse_options`, and `convert_options`;
type strings use Arrow aliases. For Polars, schema overrides use names such as
`"String"` and `"Int64"`. DuckDB accepts native `read_csv` options, including
`columns`, `all_varchar`, and `store_rejects`.

## Reports and exit codes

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

## Development

```sh
python -m pip install -e ".[all,test]"
python -m pytest -q
ruff check .
python -m build
```

Tests include reference parsing, multiline records, malformed rows, key-based
reconciliation, redaction, CLI codes, corrected configs and real engine
regressions. See [CONTRIBUTING.md](../CONTRIBUTING.md).

See also [design and limitations](limitations.md) and [reproducible cases](reproductions.md).
