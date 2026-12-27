# Verified local results (2026-12-27)

These JSON reports were produced by installing the built 0.1.0 wheel and
running its console script, outside the source directory. Both input datasets
are synthetic. See [reproducible cases](../docs/reproductions.md) for regeneration.

- multiple-profiles.json — default pandas, DuckDB, Polars and Arrow profiles
  failed the declared text/numeric contract; explicit pandas and Arrow passed.
- duckdb-accounting.json — DuckDB 2.0.1, 10,000 source records, 3,526 accepted,
  3,526 observed rejected, 2,948 unaccounted; all 2,948 also identified by key.

Local release validation: Python 3.12.16, 33 pytest tests passed, Ruff lint
passed, wheel and sdist passed Twine metadata checks. The wheel was installed
and launched in a fresh environment with no optional engine, where the missing
dependency produced exit code 2. It was also installed in the engine test
environment and successfully executed both the passing and failing profiles.

These checks are local to the versions listed in the reports and do not certify
other versions, platforms, or production inputs.
