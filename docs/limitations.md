# Design and limitations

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

## Current scope (alpha)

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

For details on null handling, numeric equality and key matching, see the
[reference contract](usage.md#reference-contract).
