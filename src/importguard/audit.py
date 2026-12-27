"""Reconcile an immutable CSV snapshot with real importer results."""

from __future__ import annotations

import numbers
import tempfile
from bisect import bisect_right
from dataclasses import asdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable

from .engines import read_engine, validate_profile
from .models import (
    ConfigurationError,
    Contract,
    EngineResult,
    EngineUnavailable,
    Findings,
    Profile,
    Record,
    Source,
)
from .source import parse_source, snapshot

DEFAULT_MAX_BYTES = 64 * 1024 * 1024
DEFAULT_MAX_RECORDS = 250_000
REPORT_SCHEMA = "importguard/report/v1"


def _preview(value: Any) -> str | None:
    if value is None:
        return None
    value = str(value)
    return value if len(value) <= 200 else value[:200] + "…"


def _decimal(value: Any) -> Decimal | None:
    try:
        v = Decimal(str(value))
        return v if v.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def _number(value: Any) -> bool:
    return isinstance(value, (numbers.Real, Decimal)) and not isinstance(value, bool)


def _difference(raw: str, actual: Any, column: str, contract: Contract) -> tuple[str, str] | None:
    """Compare according to the declared source contract, not another reader's guesses."""
    if raw in contract.null_tokens:
        if actual is None:
            return None
        return "null_not_preserved", "Declared null token was imported as a non-null value."
    if actual is None:
        return "unexpected_null", "Non-null source value was imported as missing."
    if column in contract.text:
        if not isinstance(actual, str):
            return (
                "text_type_changed",
                "Column declared as text was imported with a non-text value.",
            )
        if raw != actual:
            return "value_changed", "Text value differs from the source."
        return None
    if column in contract.numeric:
        expected = _decimal(raw)
        if expected is None:
            return "invalid_numeric_source", "Source value violates the declared numeric contract."
        if not _number(actual):
            return "numeric_type_changed", "Column declared numeric was not imported as a number."
        result = _decimal(actual)
        if result is None or result != expected:
            return "numeric_value_changed", "Imported number does not equal the source number."
        return None
    # Conservative default: compare decoded field text against the actual scalar's
    # representation. Identical representation is allowed even when inferred type
    # differs. Explicit text/numeric constraints provide stronger guarantees.
    if raw != str(actual):
        return "value_changed", "Imported scalar representation differs from the source field."
    return None


def _source_location(record: Record) -> dict[str, int]:
    return {
        "source_record": record.number,
        "source_line": record.start_line,
        "source_end_line": record.end_line,
    }


def _check_row(
    record: Record,
    actual: tuple[Any, ...],
    columns: tuple[str, ...],
    contract: Contract,
    findings: Findings,
) -> bool:
    if len(record.cells) != len(columns) or len(actual) != len(columns):
        findings.add(
            "row_comparison_unavailable",
            "Cannot compare a record with unequal field width.",
            **_source_location(record),
        )
        return False
    for index, (raw, value, column) in enumerate(zip(record.cells, actual, columns), 1):
        diff = _difference(raw, value, column, contract)
        if diff:
            code, message = diff
            findings.add(
                code,
                message,
                **_source_location(record),
                column=column,
                column_index=index,
                source_value=_preview(raw),
                imported_value=_preview(value),
                imported_type=type(value).__name__,
            )
    return True


def _reject_records(source: Source, engine: EngineResult, findings: Findings) -> set[int]:
    """Map distinct physical reject line numbers to logical reference records."""
    all_records = sorted(source.records + source.skipped, key=lambda r: r.start_line)
    starts = [r.start_line for r in all_records]
    skipped = {r.number for r in source.skipped}
    rejected: set[int] = set()
    for line in engine.reject_lines:
        i = bisect_right(starts, line) - 1
        if i < 0 or all_records[i].end_line < line:
            findings.add(
                "unmapped_reject",
                "Rejected line could not be mapped to a source record.",
                reject_line=line,
            )
            continue
        record = all_records[i]
        if record.number in skipped:
            findings.add(
                "rejected_skipped_record",
                "Importer rejected a reference-skipped record.",
                **_source_location(record),
            )
            continue
        rejected.add(record.number)
    return rejected


def _source_key(record: Record, indices: list[int], contract: Contract) -> tuple[Any, ...] | None:
    parts = []
    for index, col in zip(indices, contract.keys):
        if index >= len(record.cells):
            return None
        raw = record.cells[index]
        if raw in contract.null_tokens or raw == "":
            return None
        if col in contract.numeric:
            raw_number = _decimal(raw)
            if raw_number is None:
                return None
            parts.append(raw_number)
        else:
            parts.append(raw)
    return tuple(parts)


def _imported_key(
    row: tuple[Any, ...], indices: list[int], contract: Contract
) -> tuple[Any, ...] | None:
    parts = []
    for index, col in zip(indices, contract.keys):
        if index >= len(row):
            return None
        val = row[index]
        if val is None or (isinstance(val, str) and val == ""):
            return None
        if col in contract.numeric:
            if not _number(val):
                return None
            number = _decimal(val)
            if number is None:
                return None
            parts.append(number)
        elif col in contract.text and not isinstance(val, str):
            return None
        else:
            parts.append(str(val))
    return tuple(parts)


def _keyed_rows(
    records: list[Record],
    rows: list[tuple[Any, ...]],
    columns: tuple[str, ...],
    contract: Contract,
    findings: Findings,
) -> int:
    indices = [columns.index(k) for k in contract.keys]
    expected: dict[tuple[Any, ...], Record] = {}
    observed: dict[tuple[Any, ...], tuple[Any, ...]] = {}
    ambiguous = False
    for record in records:
        key = _source_key(record, indices, contract)
        if key is None:
            findings.add(
                "invalid_source_key",
                "Source record has an empty or invalid key.",
                **_source_location(record),
            )
            ambiguous = True
        elif key in expected:
            findings.add(
                "duplicate_source_key",
                "Source key is not unique.",
                key=_preview(key),
                **_source_location(record),
            )
            ambiguous = True
        else:
            expected[key] = record
    for index, row in enumerate(rows, 1):
        key = _imported_key(row, indices, contract)
        if key is None:
            findings.add(
                "invalid_imported_key",
                "Imported record has an empty or invalid key.",
                imported_record=index,
            )
            ambiguous = True
        elif key in observed:
            findings.add(
                "duplicate_imported_key",
                "Imported key is not unique.",
                imported_record=index,
                key=_preview(key),
            )
            ambiguous = True
        else:
            observed[key] = row
    if ambiguous:
        findings.add(
            "key_comparison_unavailable", "Ambiguous keys prevent reliable record matching."
        )
        return 0

    compared = 0
    for key, record in expected.items():
        if key not in observed:
            findings.add(
                "missing_key",
                "Source key is missing from the import.",
                key=_preview(key),
                **_source_location(record),
            )
        elif _check_row(record, observed[key], columns, contract, findings):
            compared += 1
    for key in observed:
        if key not in expected:
            findings.add(
                "unexpected_key",
                "Imported key is not present in the expected records.",
                key=_preview(key),
            )
    return compared


def _check_profile_columns(profile: Profile, header: tuple[str, ...], findings: Findings) -> None:
    """Catch explicit type/null-rule keys that some engines silently ignore."""
    opts = profile.options
    groups = []
    if profile.engine == "pandas":
        groups = [(name, opts.get(name)) for name in ("dtype", "na_values")]
    elif profile.engine == "polars":
        groups = [(name, opts.get(name)) for name in ("schema", "schema_overrides", "null_values")]
    elif profile.engine == "arrow":
        groups = [
            ("convert_options.column_types", opts.get("convert_options", {}).get("column_types"))
        ]
    elif profile.engine == "duckdb":
        groups = [(name, opts.get(name)) for name in ("columns", "types", "dtype")]
    for name, mapping in groups:
        if isinstance(mapping, dict):
            for col in mapping:
                if col not in header:
                    findings.add(
                        "unknown_profile_column",
                        "Explicit importer option references a column absent from the source.",
                        column=col,
                        option=name,
                    )


def _reconcile(
    source: Source,
    engine: EngineResult,
    profile: Profile,
    contract: Contract,
    limit: int,
    redact: bool,
) -> dict[str, Any]:
    findings = Findings(limit, redact)
    _check_profile_columns(profile, source.columns, findings)
    rejected = _reject_records(source, engine, findings)
    total = len(source.records) + len(source.skipped)
    accepted = len(engine.rows)
    skipped = len(source.skipped)
    expected = [r for r in source.records if r.number not in rejected]
    deficit = len(expected) - accepted
    if deficit > 0:
        findings.add(
            "record_deficit",
            "Fewer records were accepted or accounted for than expected.",
            count=deficit,
        )
    elif deficit < 0:
        findings.add(
            "record_excess",
            "More records were accepted or accounted for than expected.",
            count=-deficit,
        )
    if rejected:
        findings.add(
            "rejected_records",
            "Importer reported rejected source records.",
            count=len(rejected),
            severity="warning" if contract.allow_rejected else "error",
        )
    if profile.options.get("store_rejects") is True and engine.reject_observability != "available":
        findings.add("reject_log_unavailable", "Requested reject log could not be inspected.")
    # Reject details are bounded and independent of count totals.
    rejected_examples = [_source_location(r) for r in source.records if r.number in rejected][
        :limit
    ]

    mapping = "none"
    compared = 0
    if engine.columns != source.columns:
        findings.add(
            "header_changed",
            "Imported column names or order differ from the source.",
            expected_columns=list(source.columns),
            actual_columns=list(engine.columns),
        )
    elif len(set(source.columns)) != len(source.columns):
        findings.add(
            "comparison_unavailable", "Duplicate source headers prevent unambiguous auditing."
        )
    elif contract.keys:
        mapping = "key"
        compared = _keyed_rows(expected, engine.rows, source.columns, contract, findings)
    elif len(expected) == accepted:
        # This is a deliberately order-sensitive comparison. It never claims
        # identity proof for indistinguishable duplicate records.
        mapping = "position"
        for record, actual in zip(expected, engine.rows):
            if _check_row(record, actual, source.columns, contract, findings):
                compared += 1
    else:
        findings.add(
            "comparison_unavailable",
            "Record counts differ: positional cell matching would be misleading. "
            "Supply a stable unique --key to compare surviving records.",
        )

    return {
        "name": profile.name,
        "engine": profile.engine,
        "engine_version": engine.version,
        "status": "fail" if findings.errors or source.findings.errors else "pass",
        "options": profile.options,
        "imported_columns": list(engine.columns),
        "imported_types": list(engine.types),
        "records": {
            "source": total,
            "expected": len(source.records),
            "accepted": accepted,
            "observed_rejected": len(rejected),
            "reference_skipped": skipped,
            "unaccounted": max(deficit, 0),
            "excess": max(-deficit, 0),
            "compared": compared,
        },
        "reject_observability": engine.reject_observability,
        "rejected_examples": rejected_examples,
        "row_mapping": mapping,
        "findings": findings.report(),
    }


def audit_file(
    path: str | Path,
    profiles: Iterable[Profile],
    contract: Contract | None = None,
    *,
    max_findings: int = 20,
    redact: bool = False,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_records: int = DEFAULT_MAX_RECORDS,
) -> dict[str, Any]:
    """Audit a local header-bearing CSV. Returns a JSON-serializable report.

    Only the declared reference dialect and supported engine profiles are audited.
    No source file modification or network communication is performed.
    """
    contract = contract or Contract()
    profiles = list(profiles)
    if not profiles:
        raise ConfigurationError("at least one engine profile is required")
    if len({p.name for p in profiles}) != len(profiles):
        raise ConfigurationError("profile names must be unique")
    if not (0 <= max_findings <= 100_000 and max_bytes > 0 and max_records > 0):
        raise ConfigurationError("invalid audit limits")
    for profile in profiles:
        validate_profile(profile)
    input_path = Path(path)
    data = snapshot(input_path, max_bytes)
    source = parse_source(data, contract, max_findings, redact, max_records)
    runs: list[dict[str, Any]] = []

    # All importers see an identical, private, immutable byte snapshot. No input
    # path indirection can point them at a different file.
    with tempfile.TemporaryDirectory(prefix="importguard-") as tmp:
        # Fixed filename prevents glob syntax, URLs and compression suffixes
        # in the original name from altering the engine's input selection.
        staged = Path(tmp) / "snapshot.csv"
        staged.write_bytes(data)
        for profile in profiles:
            try:
                result = read_engine(staged, profile)
                runs.append(_reconcile(source, result, profile, contract, max_findings, redact))
            except (EngineUnavailable, ConfigurationError, ImportError, TypeError) as exc:
                findings = Findings(max_findings, redact)
                findings.add(
                    "engine_unavailable"
                    if isinstance(exc, (EngineUnavailable, ImportError))
                    else "invalid_profile",
                    "Engine or profile cannot be used.",
                    exception=_preview(exc),
                    exception_type=type(exc).__name__,
                )
                runs.append(
                    {
                        "name": profile.name,
                        "engine": profile.engine,
                        "status": "error",
                        "options": profile.options,
                        "findings": findings.report(),
                    }
                )
            except Exception as exc:
                findings = Findings(max_findings, redact)
                findings.add(
                    "import_error",
                    "Importer or adapter raised an exception.",
                    exception=_preview(exc),
                    exception_type=type(exc).__name__,
                )
                runs.append(
                    {
                        "name": profile.name,
                        "engine": profile.engine,
                        "status": "fail",
                        "options": profile.options,
                        "findings": findings.report(),
                    }
                )

    status = (
        "error"
        if any(r["status"] == "error" for r in runs)
        else "fail"
        if source.findings.errors or any(r["status"] == "fail" for r in runs)
        else "pass"
    )
    return {
        "schema": REPORT_SCHEMA,
        "tool_version": "0.1.0",
        "status": status,
        "source": {
            "filename": input_path.name,
            "sha256": source.sha256,
            "size_bytes": source.size_bytes,
            "columns": list(source.columns),
            "records": len(source.records) + len(source.skipped),
            "reference_skipped": len(source.skipped),
            "findings": source.findings.report(),
        },
        "contract": asdict(contract),
        "profiles": runs,
        "note": (
            "Counts are conservation checks, not identity proof. Positional matching assumes "
            "order preservation; key matching requires unique stable keys. CSV quoting "
            "is interpreted by the reference dialect; quoted versus unquoted empty "
            "fields are not distinguished."
        ),
    }
