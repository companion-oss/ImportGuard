"""Actual importer adapters. No parser is emulated.

Profiles are restricted to JSON-compatible, local CSV read options. The adapter
always supplies the snapshotted file itself.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

from .models import ConfigurationError, EngineResult, EngineUnavailable, Profile

# Keep the supported surface explicit. Options that return iterators, open other
# files, inject callbacks, select arbitrary code, or alter connection state are
# deliberately excluded in this alpha.
_ALLOWED = {
    "pandas": {
        "sep",
        "delimiter",
        "header",
        "names",
        "index_col",
        "usecols",
        "dtype",
        "engine",
        "na_values",
        "keep_default_na",
        "na_filter",
        "skip_blank_lines",
        "skiprows",
        "nrows",
        "encoding",
        "encoding_errors",
        "quotechar",
        "quoting",
        "doublequote",
        "escapechar",
        "comment",
        "on_bad_lines",
        "decimal",
        "thousands",
        "low_memory",
        "parse_dates",
        "date_format",
        "true_values",
        "false_values",
        "float_precision",
        "skipinitialspace",
        "lineterminator",
    },
    "duckdb": {
        "delimiter",
        "delim",
        "header",
        "auto_detect",
        "columns",
        "dtype",
        "types",
        "all_varchar",
        "sample_size",
        "skip",
        "nullstr",
        "allow_quoted_nulls",
        "quotechar",
        "quote",
        "escapechar",
        "escape",
        "ignore_errors",
        "store_rejects",
        "strict_mode",
        "null_padding",
        "date_format",
        "timestamp_format",
        "decimal_separator",
        "encoding",
        "parallel",
        "buffer_size",
        "max_line_size",
        "normalize_names",
        "force_not_null",
        "comment",
    },
    "polars": {
        "has_header",
        "columns",
        "new_columns",
        "separator",
        "comment_prefix",
        "quote_char",
        "skip_rows",
        "skip_lines",
        "schema",
        "schema_overrides",
        "null_values",
        "missing_utf8_is_empty_string",
        "ignore_errors",
        "try_parse_dates",
        "infer_schema",
        "infer_schema_length",
        "n_rows",
        "encoding",
        "low_memory",
        "rechunk",
        "skip_rows_after_header",
        "truncate_ragged_lines",
        "decimal_comma",
        "raise_if_empty",
        "eol_char",
        "use_pyarrow",
    },
    "arrow": {"read_options", "parse_options", "convert_options"},
}
_ARROW_ALLOWED = {
    "read_options": {
        "use_threads",
        "block_size",
        "skip_rows",
        "skip_rows_after_names",
        "column_names",
        "autogenerate_column_names",
        "encoding",
    },
    "parse_options": {
        "delimiter",
        "quote_char",
        "double_quote",
        "escape_char",
        "newlines_in_values",
        "ignore_empty_lines",
    },
    "convert_options": {
        "check_utf8",
        "column_types",
        "null_values",
        "true_values",
        "false_values",
        "decimal_point",
        "strings_can_be_null",
        "quoted_strings_can_be_null",
        "include_columns",
        "include_missing_columns",
        "auto_dict_encode",
        "auto_dict_max_cardinality",
        "timestamp_parsers",
    },
}
_POLARS_TYPES = {
    name
    for name in [
        "String",
        "Utf8",
        "Boolean",
        "Int8",
        "Int16",
        "Int32",
        "Int64",
        "UInt8",
        "UInt16",
        "UInt32",
        "UInt64",
        "Float32",
        "Float64",
        "Date",
        "Datetime",
        "Time",
        "Null",
    ]
}


def validate_profile(profile: Profile) -> None:
    unknown = set(profile.options) - _ALLOWED[profile.engine]
    if unknown:
        raise ConfigurationError(f"{profile.name}: unsupported options: {sorted(unknown)}")
    # pandas index_col consumes data columns; comparing the table without its index
    # would be misleading, so require the ordinary column-based result.
    if profile.engine == "pandas" and profile.options.get("index_col") not in (None, False):
        raise ConfigurationError("pandas index_col is not supported; keep keys as columns")
    if profile.engine == "arrow":
        for group, options in profile.options.items():
            if not isinstance(options, dict):
                raise ConfigurationError(f"arrow {group} must be an object")
            unknown = set(options) - _ARROW_ALLOWED[group]
            if unknown:
                raise ConfigurationError(f"arrow {group}: unsupported options: {sorted(unknown)}")


def _load(name: str, extra: str):
    try:
        return importlib.import_module(name)
    except ImportError as exc:
        raise EngineUnavailable(
            f"optional engine {name!r} is unavailable; install companion-importguard[{extra}]"
        ) from exc


def _pandas(path: Path, options: dict[str, Any]) -> EngineResult:
    pd = _load("pandas", "pandas")
    df = pd.read_csv(path, **options)

    # Keep the scalar's actual null semantics. pd.NA/NaT and numpy.nan are
    # normalized as None, not the string 'NA' or 'nan'.
    def clean(v):
        return None if pd.isna(v) else v

    rows = [tuple(clean(v) for v in row) for row in df.itertuples(index=False, name=None)]
    return EngineResult(
        tuple(map(str, df.columns)), tuple(map(str, df.dtypes)), rows, str(pd.__version__)
    )


def _duckdb(path: Path, options: dict[str, Any]) -> EngineResult:
    db = _load("duckdb", "duckdb")
    with db.connect(":memory:") as conn:
        # Native SQL names match the documented read_csv() options. Every value
        # (including the filename and type mapping) is parameter-bound. The only
        # interpolated identifiers come from the fixed allowlist above.
        aliases = {
            "delimiter": "delim",
            "quotechar": "quote",
            "escapechar": "escape",
            "dtype": "types",
        }
        normalized = {}
        for key, value in options.items():
            key = aliases.get(key, key)
            if key in normalized:
                raise ConfigurationError(f"duplicate DuckDB option alias: {key}")
            normalized[key] = value
        suffix = "".join(f", {key}=?" for key in normalized)
        result = conn.execute(
            f"SELECT * FROM read_csv(?{suffix})", [str(path), *normalized.values()]
        )
        columns = tuple(col[0] for col in result.description)
        types = tuple(str(col[1]) for col in result.description)
        rows = result.fetchall()
        reject_lines: tuple[int, ...] = ()
        mode = "not_requested"
        if options.get("store_rejects") is True:
            mode = "unavailable"
            tables = {t[0] for t in conn.execute("SHOW TABLES").fetchall()}
            if "reject_errors" in tables:
                reject_lines = tuple(
                    int(row[0])
                    for row in conn.execute(
                        "SELECT DISTINCT line FROM reject_errors ORDER BY line"
                    ).fetchall()
                )
                mode = "available"
            # If a requested rejects table is missing, don't pretend there were
            # no rejects; the audit will explicitly fail the observability check.
        return EngineResult(columns, types, rows, str(db.__version__), reject_lines, mode)


def _polars(path: Path, options: dict[str, Any]) -> EngineResult:
    pl = _load("polars", "polars")
    opts = dict(options)
    for key in ("schema", "schema_overrides"):
        if key in opts:
            schema = opts[key]

            def dtype(name):
                if not isinstance(name, str) or name not in _POLARS_TYPES:
                    raise ConfigurationError(f"unsupported Polars dtype: {name!r}")
                return getattr(pl, name)

            if isinstance(schema, dict):
                opts[key] = {k: dtype(v) for k, v in schema.items()}
            elif isinstance(schema, list) and key == "schema_overrides":
                opts[key] = [dtype(v) for v in schema]
            else:
                raise ConfigurationError(f"Polars {key} must be a mapping of column names to types")
    df = pl.read_csv(path, **opts)
    return EngineResult(
        tuple(df.columns), tuple(map(str, df.dtypes)), df.rows(), str(pl.__version__)
    )


def _arrow(path: Path, options: dict[str, Any]) -> EngineResult:
    pa = _load("pyarrow", "arrow")
    ac = importlib.import_module("pyarrow.csv")
    opts: dict[str, Any] = {}
    for key, cls in (
        ("read_options", ac.ReadOptions),
        ("parse_options", ac.ParseOptions),
        ("convert_options", ac.ConvertOptions),
    ):
        if key not in options:
            continue
        params = dict(options[key])
        if key == "convert_options" and "column_types" in params:
            types = params["column_types"]
            if not isinstance(types, dict) or not all(isinstance(v, str) for v in types.values()):
                raise ConfigurationError("Arrow column_types must map names to type strings")
            try:
                params["column_types"] = {k: pa.type_for_alias(v) for k, v in types.items()}
            except ValueError as exc:
                raise ConfigurationError(f"unsupported Arrow type: {exc}") from exc
        opts[key] = cls(**params)
    table = ac.read_csv(path, **opts)
    # Access by index: dict conversion would silently collapse duplicates.
    columns = [c.to_pylist() for c in table.columns]
    rows = list(zip(*columns)) if columns else []
    return EngineResult(
        tuple(table.column_names),
        tuple(str(field.type) for field in table.schema),
        rows,
        str(pa.__version__),
    )


def read_engine(path: Path, profile: Profile) -> EngineResult:
    validate_profile(profile)
    handlers = {"pandas": _pandas, "duckdb": _duckdb, "polars": _polars, "arrow": _arrow}
    return handlers[profile.engine](path, profile.options)
