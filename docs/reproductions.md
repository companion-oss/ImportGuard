# Reproducible import cases

The examples below are based on synthetic files and published upstream issue reports.
Results depend on the reader version and options. A fixed upstream bug is not an
ImportGuard failure.

## Upstream issues

A successful parser call is not proof that all source records reached the
consumer. The initial research reproduced:

- DuckDB's missing-record/reject-log issue [#27906](https://github.com/duckdb/duckdb/issues/27906).
- DuckDB's late decimal rounding [#25824](https://github.com/duckdb/duckdb/issues/25824).
- Arrow's single-column null-row round-trip problem [#54535](https://github.com/apache/arrow/issues/54535).
- Incorrect or ignored type configuration in pandas [#72496](https://github.com/pandas-dev/pandas/issues/72496).
- Polars' differing interpretation of blank records [#30254](https://github.com/pola-rs/polars/issues/30254).

Many of these are preventable with explicit engine settings. ImportGuard is
designed to verify the settings on your input, not to replace upstream fixes.

## DuckDB: incomplete reject accounting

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

The full local reports are in [`evidence/`](../evidence/README.md).
