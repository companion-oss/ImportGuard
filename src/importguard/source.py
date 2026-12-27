"""Read the reference CSV independently of the selected importer.

Logical records use csv.reader, not physical newline counting.
"""

from __future__ import annotations

import csv
import hashlib
import io
from collections import Counter
from pathlib import Path

from .models import ConfigurationError, Contract, Findings, Record, Source


def snapshot(path: Path, max_bytes: int) -> bytes:
    if not path.is_file():
        raise ConfigurationError("input must be a local regular file")
    try:
        with path.open("rb") as handle:
            data = handle.read(max_bytes + 1)
    except OSError as exc:
        raise ConfigurationError(f"cannot read input: {exc}") from exc
    if len(data) > max_bytes:
        raise ConfigurationError(f"input exceeds the {max_bytes}-byte in-memory audit limit")
    return data


def parse_source(
    data: bytes, contract: Contract, limit: int, redact: bool, max_records: int
) -> Source:
    findings = Findings(limit, redact)
    try:
        text = data.decode(contract.encoding, errors="strict")
    except (UnicodeError, LookupError) as exc:
        raise ConfigurationError(f"source decoding failed: {exc}") from exc
    reader = csv.reader(
        io.StringIO(text, newline=""),
        delimiter=contract.delimiter,
        quotechar=contract.quotechar,
        strict=True,
    )
    records: list[Record] = []
    skipped: list[Record] = []
    try:
        header = tuple(next(reader))
        if not header:
            raise ConfigurationError("source must start with a nonempty header record")
        for name, count in Counter(header).items():
            if count > 1:
                findings.add(
                    "duplicate_header",
                    "Source column name is not unique.",
                    column=name,
                    occurrences=count,
                )
        for index, name in enumerate(header, 1):
            if not name.strip():
                findings.add("blank_header", "Source header is blank.", column_index=index)
        unknown = (set(contract.keys) | set(contract.text) | set(contract.numeric)) - set(header)
        if unknown:
            raise ConfigurationError(f"contract references unknown columns: {sorted(unknown)}")

        number = 0
        while True:
            start = reader.line_num + 1
            try:
                row = next(reader)
            except StopIteration:
                break
            number += 1
            if number > max_records:
                raise ConfigurationError(f"source exceeds the {max_records}-record audit limit")
            end = reader.line_num
            if not row:
                if contract.blank_lines == "skip":
                    skipped.append(Record(number, start, end, ()))
                    continue
                # Define an explicit reference policy: a blank record represents
                # an all-empty row of the declared width.
                row = [""] * len(header)
            record = Record(number, start, end, tuple(row))
            records.append(record)
            if len(row) != len(header):
                findings.add(
                    "row_width",
                    "Record width differs from the source header.",
                    source_record=number,
                    source_line=start,
                    source_end_line=end,
                    expected_width=len(header),
                    actual_width=len(row),
                    severity="warning" if contract.allow_rejected else "error",
                )
    except StopIteration as exc:
        raise ConfigurationError("source is empty; a header is required") from exc
    except csv.Error as exc:
        raise ConfigurationError(
            f"reference CSV parsing failed at physical line {reader.line_num}: {exc}"
        ) from exc
    return Source(header, records, skipped, findings, hashlib.sha256(data).hexdigest(), len(data))
