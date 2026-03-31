"""One CSV table parser for every file a person hands Standfast.

Data import, order intake and telematics import all read a header
row plus records, and each used to spell its own header checks --
blank or duplicate columns, unknown columns, rows wider than the
header, blank lines that still count for row numbering. The rules
live here once; callers keep their own column vocabulary and error
codes, because "unknown intake column" and "unknown import field"
are different answers to different people.
"""

from __future__ import annotations

import csv
import io

from standfast.errors import ValidationError


def parse_csv_table(
    text: str,
    *,
    columns: tuple[str, ...] | None = None,
    required: tuple[str, ...] = (),
    empty_code: str,
    header_code: str,
    unknown_code: str,
    missing_code: str,
    malformed_code: str,
    subject: str,
) -> list[tuple[int, dict[str, str | None]]]:
    """Parse ``text`` into ``(line_number, {column: value})`` rows.

    Headers are stripped; blank or duplicate headers refuse, as do
    unknown columns (when ``columns`` is given), missing required
    columns, and rows with more values than the header. Blank lines
    carry no record and are skipped, but their line numbers still
    count, so a reported row number matches the file a person sees.
    """
    reader = csv.DictReader(io.StringIO(text, newline=""))
    if reader.fieldnames is None:
        raise ValidationError(f"{subject} has no header row", code=empty_code)
    headers = [header.strip() for header in reader.fieldnames]
    if any(not header for header in headers) or len(set(headers)) != len(headers):
        raise ValidationError(
            f"{subject} header has blank or duplicate columns: {reader.fieldnames}",
            code=header_code,
        )
    if columns is not None:
        unknown = [header for header in headers if header not in columns]
        if unknown:
            raise ValidationError(
                f"{subject} has unknown column(s): {', '.join(unknown)}",
                code=unknown_code,
            )
    missing = [column for column in required if column not in headers]
    if missing:
        raise ValidationError(
            f"{subject} is missing column(s): {', '.join(missing)}",
            code=missing_code,
        )
    rows: list[tuple[int, dict[str, str | None]]] = []
    for raw in reader:
        if None in raw:
            raise ValidationError(
                f"{subject} row {reader.line_num} has more values than the header",
                code=malformed_code,
            )
        values = {
            header: raw[original]
            for header, original in zip(headers, reader.fieldnames, strict=True)
        }
        if all(value is None or value.strip() == "" for value in values.values()):
            continue
        rows.append((reader.line_num, values))
    return rows
