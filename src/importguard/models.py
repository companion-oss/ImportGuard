"""Small, dependency-free public data model."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any


class ConfigurationError(ValueError):
    """Invalid contract, profile, or unsupported source."""


class EngineUnavailable(RuntimeError):
    """The requested optional engine is not installed."""


@dataclass(frozen=True)
class Contract:
    delimiter: str = ","
    quotechar: str = '"'
    encoding: str = "utf-8-sig"
    blank_lines: str = "keep"
    text: tuple[str, ...] = ()
    numeric: tuple[str, ...] = ()
    null_tokens: tuple[str, ...] = ()
    keys: tuple[str, ...] = ()
    allow_rejected: bool = False

    def __post_init__(self) -> None:
        for name, val in (("delimiter", self.delimiter), ("quotechar", self.quotechar)):
            if not isinstance(val, str) or len(val) != 1 or val in "\r\n\x00":
                raise ConfigurationError(f"{name} must be a single non-newline character")
        if self.delimiter == self.quotechar:
            raise ConfigurationError("delimiter and quotechar must differ")
        if self.blank_lines not in ("keep", "skip"):
            raise ConfigurationError("blank_lines must be keep or skip")
        for label, values in (
            ("text", self.text),
            ("numeric", self.numeric),
            ("null_tokens", self.null_tokens),
            ("keys", self.keys),
        ):
            if not isinstance(values, (tuple, list)) or any(not isinstance(v, str) for v in values):
                raise ConfigurationError(f"{label} must contain only strings")
            if len(set(values)) != len(values):
                raise ConfigurationError(f"{label} contains duplicate entries")
        if set(self.text) & set(self.numeric):
            raise ConfigurationError("a column cannot be both text and numeric")
        if not isinstance(self.encoding, str) or not self.encoding:
            raise ConfigurationError("encoding must be a nonempty string")
        if not isinstance(self.allow_rejected, bool):
            raise ConfigurationError("allow_rejected must be a boolean")


@dataclass(frozen=True)
class Profile:
    name: str
    engine: str
    options: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.engine not in ("pandas", "duckdb", "polars", "arrow"):
            raise ConfigurationError(f"unsupported engine: {self.engine}")
        if not isinstance(self.name, str) or not self.name.strip():
            raise ConfigurationError("profile name must be nonempty")
        if not isinstance(self.options, dict):
            raise ConfigurationError("profile options must be a JSON object")
        try:
            if any(not isinstance(k, str) for k in self.options):
                raise TypeError("option names must be strings")
            json.dumps(self.options, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ConfigurationError("profile options must be finite JSON data") from exc


@dataclass(frozen=True)
class Record:
    number: int
    start_line: int
    end_line: int
    cells: tuple[str, ...]


@dataclass
class Source:
    columns: tuple[str, ...]
    records: list[Record]
    skipped: list[Record]
    findings: "Findings"
    sha256: str
    size_bytes: int


@dataclass
class EngineResult:
    columns: tuple[str, ...]
    types: tuple[str, ...]
    rows: list[tuple[Any, ...]]
    version: str
    reject_lines: tuple[int, ...] = ()
    reject_observability: str = "unavailable"


class Findings:
    """Count every event; keep only bounded diagnostic examples."""

    def __init__(self, limit: int, redact: bool = False):
        self.limit = limit
        self.redact = redact
        self.counts: dict[str, int] = {}
        self.severity_counts = {"error": 0, "warning": 0}
        self.examples: list[dict[str, Any]] = []

    def add(self, code: str, message: str, *, severity: str = "error", **details: Any) -> None:
        self.counts[code] = self.counts.get(code, 0) + 1
        self.severity_counts[severity] += 1
        if len(self.examples) < self.limit:
            if self.redact:
                details = {
                    k: (
                        "[redacted]"
                        if k in ("source_value", "imported_value", "key", "exception")
                        else v
                    )
                    for k, v in details.items()
                }
            self.examples.append(
                {"code": code, "severity": severity, "message": message, **details}
            )

    @property
    def errors(self) -> int:
        return self.severity_counts["error"]

    def report(self) -> dict[str, Any]:
        return {
            "counts": dict(sorted(self.counts.items())),
            "severity_counts": self.severity_counts.copy(),
            "examples": self.examples,
            "omitted_examples": sum(self.counts.values()) - len(self.examples),
        }
