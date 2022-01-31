from __future__ import annotations

import json

from standfast.cli_format import emit, format_row


def test_format_row_nested_records_and_money() -> None:
    row = {
        "reference": "INV-000001",
        "total_cents": 3520,
        "balance_cents": -500,
        "lines": [{"kind": "hire", "amount_cents": 1700}],
        "payment": {"method": "card", "amount_cents": 1000},
        "inspection": {
            "result": "fail",
            "defects": [{"severity": "critical", "description": "Missing ties"}],
        },
    }
    text = format_row(row)
    assert "total=35.20" in text
    assert "balance=-5.00" in text
    assert "line kind=hire amount=17.00" in text
    assert "payment: method=card amount=10.00" in text
    assert "inspection result=fail" in text
    assert "defect severity=critical" in text


def test_emit_text_and_json(capsys) -> None:
    emit([], as_json=False)
    assert capsys.readouterr().out.strip() == "(none)"
    emit([{"sku": "BD-13", "available": 5}], as_json=False)
    assert "sku=BD-13" in capsys.readouterr().out
    emit({"status": "ok"}, as_json=True)
    assert json.loads(capsys.readouterr().out) == {"status": "ok"}
    emit("plain", as_json=False)
    assert capsys.readouterr().out.strip() == "plain"
