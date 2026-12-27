"""Command-line interface for CI and local diagnosis."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .audit import DEFAULT_MAX_BYTES, DEFAULT_MAX_RECORDS, audit_file
from .models import ConfigurationError, Contract, Profile


def _load_profile(path: Path) -> Profile:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConfigurationError(f"cannot read profile {path.name}: {exc}") from exc
    if not isinstance(value, dict) or set(value) - {"name", "engine", "options"}:
        raise ConfigurationError("profile must contain only name, engine and options")
    try:
        return Profile(**value)
    except TypeError as exc:
        raise ConfigurationError(f"invalid profile {path.name}: {exc}") from exc


def _details(findings: dict[str, Any]) -> None:
    if findings["counts"]:
        print("  Findings: " + ", ".join(f"{k}={v}" for k, v in findings["counts"].items()))
    for finding in findings["examples"]:
        where = []
        if "source_record" in finding:
            where.append(f"record {finding['source_record']} (line {finding['source_line']})")
        if "column" in finding:
            where.append(f"column {finding['column']!r}")
        loc = f" [{', '.join(where)}]" if where else ""
        print(f"  {finding['severity'].upper()} {finding['code']}{loc}: {finding['message']}")
        # repr escapes data-file control characters before terminal output.
        for key in ("source_value", "imported_value", "key", "count", "exception"):
            if key in finding:
                print(f"    {key}: {finding[key]!r}")
    if findings["omitted_examples"]:
        print(f"  … {findings['omitted_examples']} more finding(s); all counted above.")


def _text(report: dict[str, Any]) -> None:
    print(f"ImportGuard {report['tool_version']} | {report['status'].upper()}")
    print(
        f"Source: {report['source']['filename']!r} | {report['source']['records']} logical records"
    )
    _details(report["source"]["findings"])
    for run in report["profiles"]:
        print(
            f"\n[{run['name']!r}] {run['engine']} {run.get('engine_version', '')} | "
            f"{run['status'].upper()}"
        )
        if "records" in run:
            counts = run["records"]
            print(
                f"  accepted={counts['accepted']}  observed_rejected={counts['observed_rejected']}  "
                f"reference_skipped={counts['reference_skipped']}"
            )
            print(
                f"  unaccounted={counts['unaccounted']}  excess={counts['excess']}  "
                f"compared={counts['compared']}  mapping={run['row_mapping']}"
            )
            print(f"  reject log: {run['reject_observability']}")
        _details(run["findings"])
    print("\n" + report["note"])


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="importguard",
        description="Audit CSV imports for missing records and unexplained value changes.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)
    audit = sub.add_parser("audit", help="Run one or more actual CSV import profiles")
    audit.add_argument("file", type=Path)
    audit.add_argument(
        "--engine",
        action="append",
        choices=["pandas", "duckdb", "polars", "arrow"],
        default=[],
        help="Default engine profile; repeat to run several",
    )
    audit.add_argument(
        "--profile",
        action="append",
        type=Path,
        default=[],
        help="JSON profile file; repeat to compare configurations",
    )
    audit.add_argument(
        "--delimiter", default=",", help="Reference CSV delimiter (not engine config)"
    )
    audit.add_argument("--quotechar", default='"', help="Reference CSV quote character")
    audit.add_argument("--encoding", default="utf-8-sig", help="Reference CSV encoding")
    audit.add_argument("--blank-lines", choices=["keep", "skip"], default="keep")
    audit.add_argument(
        "--text",
        action="append",
        default=[],
        metavar="COLUMN",
        help="Require imported string values; repeat for more columns",
    )
    audit.add_argument(
        "--numeric",
        action="append",
        default=[],
        metavar="COLUMN",
        help="Require numbers with equivalent decimal value",
    )
    audit.add_argument(
        "--null-token",
        action="append",
        default=[],
        metavar="TOKEN",
        help="Declare source field text representing null (repeatable)",
    )
    audit.add_argument(
        "--key",
        action="append",
        default=[],
        metavar="COLUMN",
        help="Match on unique key; repeat for a composite key",
    )
    audit.add_argument(
        "--allow-rejected",
        action="store_true",
        help="Allow explicitly reported rejections, never unaccounted records",
    )
    audit.add_argument("--format", choices=["text", "json"], default="text")
    audit.add_argument(
        "--max-findings", type=int, default=20, help="Diagnostic examples per section"
    )
    audit.add_argument(
        "--redact", action="store_true", help="Mask sampled values, keys and exceptions"
    )
    audit.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    audit.add_argument("--max-records", type=int, default=DEFAULT_MAX_RECORDS)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        profiles = [Profile(name=engine, engine=engine) for engine in args.engine]
        profiles.extend(_load_profile(p) for p in args.profile)
        if not profiles:
            raise ConfigurationError("choose at least one --engine or --profile")
        contract = Contract(
            delimiter=args.delimiter,
            quotechar=args.quotechar,
            encoding=args.encoding,
            blank_lines=args.blank_lines,
            text=tuple(args.text),
            numeric=tuple(args.numeric),
            null_tokens=tuple(args.null_token),
            keys=tuple(args.key),
            allow_rejected=args.allow_rejected,
        )
        report = audit_file(
            args.file,
            profiles,
            contract,
            max_findings=args.max_findings,
            redact=args.redact,
            max_bytes=args.max_bytes,
            max_records=args.max_records,
        )
    except ConfigurationError as exc:
        message = "Invalid configuration or input (details redacted)." if args.redact else str(exc)
        if args.format == "json":
            print(
                json.dumps(
                    {"schema": "importguard/report/v1", "status": "error", "error": message},
                    ensure_ascii=False,
                )
            )
        else:
            print(f"importguard: {message!r}", file=sys.stderr)
        return 2
    if args.format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    else:
        _text(report)
    return {"pass": 0, "fail": 1, "error": 2}[report["status"]]
