"""CLI: weather commands through the real entry point."""

from __future__ import annotations

import json


def test_weather_cli_round_trip(cli) -> None:
    assert cli("init")[0] == 0
    code, out, err = cli(
        "weather-plan",
        "record",
        "--kind",
        "forecast",
        "--valid-date",
        "2026-12-28",
        "--condition",
        "storm",
        "--wind-kmh",
        "60",
        "--gust-kmh",
        "80",
        "--rain-mm",
        "15",
        as_json=True,
    )
    assert code == 0, err
    payload = json.loads(out)
    assert payload["reference"] == "WX-000001"
    assert payload["at_risk"] is True

    code, out, _ = cli("weather-plan", "for-date", "--on-date", "2026-12-28", as_json=True)
    assert code == 1  # at risk is a negative answer
    assert json.loads(out)["known"] is True
    code, out, _ = cli("weather-plan", "for-date", "--on-date", "2026-12-29", as_json=True)
    assert code == 1  # unknown is partial, never safe
    assert json.loads(out)["known"] is False

    code, out, _ = cli("weather-plan", "list", "--kind", "forecast", as_json=True)
    assert code == 0 and len(json.loads(out)) == 1
    code, out, _ = cli(
        "weather-plan", "risk", "--date-from", "2026-12-28", "--date-to", "2026-12-28", as_json=True
    )
    assert code == 0 and json.loads(out)["jobs"] == []
    code, out, _ = cli(
        "weather-plan",
        "lost-time",
        "--date-from",
        "2026-12-28",
        "--date-to",
        "2026-12-28",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["forecast_breach_days"] == 1

    code, out, _ = cli("weather-plan", "show", "1")
    assert code == 0 and "WX-000001" in out
    code, _out, _err = cli(
        "weather-plan",
        "record",
        "--kind",
        "forecast",
        "--valid-date",
        "2026-12-28",
        "--condition",
        "rain",
        "--wind-kmh",
        "60",
        "--gust-kmh",
        "50",
    )
    assert code == 2  # gust below wind is unusable input
