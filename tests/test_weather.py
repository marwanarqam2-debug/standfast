"""Weather planning: records, supersession, thresholds, unknowns."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.catalogue import create_customer, create_site
from standfast.errors import NotFoundError, ValidationError
from standfast.settings import set_setting
from standfast.store import Database
from standfast.weather import get_weather, list_weather, record_weather, weather_for_date

DAY = date(2026, 12, 28)


def _forecast(db: Database, actor: str, **overrides: object) -> dict:
    values: dict = {
        "kind": "forecast",
        "valid_date": DAY,
        "condition": "rain",
        "wind_kmh": 30,
        "gust_kmh": 45,
        "rain_mm": 4,
    }
    values.update(overrides)
    return record_weather(db, actor=actor, **values)  # type: ignore[arg-type]


def test_record_supersedes_and_keeps_history(db: Database, actor: str) -> None:
    first = _forecast(db, actor)
    assert first["reference"] == "WX-000001"
    assert first["at_risk"] is False
    second = _forecast(db, actor, wind_kmh=55, gust_kmh=70, condition="storm")
    assert second["at_risk"] is True
    assert any("wind 55" in breach for breach in second["breaches"])
    assert any("storm" in breach for breach in second["breaches"])
    assert get_weather(db, int(first["id"]))["status"] == "superseded"
    active = list_weather(db, kind="forecast", status="active")
    assert [row["reference"] for row in active] == ["WX-000002"]
    everything = list_weather(db)
    assert len(everything) == 2


def test_thresholds_are_exact_and_configured(db: Database, actor: str) -> None:
    # At the limit flags; one below does not. No silent rounding.
    below = _forecast(db, actor, wind_kmh=49, gust_kmh=64, rain_mm=9, condition="cloud")
    assert below["at_risk"] is False
    at = _forecast(db, actor, wind_kmh=50, gust_kmh=65, rain_mm=10, condition="cloud")
    assert len(at["breaches"]) == 3
    set_setting(db, actor=actor, key="weather.wind_limit_kmh", value=60)
    set_setting(db, actor=actor, key="weather.gust_limit_kmh", value=80)
    set_setting(db, actor=actor, key="weather.rain_limit_mm", value=20)
    assert get_weather(db, int(at["id"]))["at_risk"] is False


def test_unknown_is_not_safe(db: Database, actor: str) -> None:
    result = weather_for_date(db, on_date=DAY)
    assert result["known"] is False
    assert result["at_risk"] is None
    assert result["record"] is None


def test_site_record_beats_general(db: Database, actor: str) -> None:
    customer = create_customer(db, actor=actor, name="Acme")
    site = create_site(db, actor=actor, customer_id=int(customer["id"]), name="North yard")
    _forecast(db, actor, wind_kmh=60, gust_kmh=70)
    _forecast(db, actor, site_id=int(site["id"]), wind_kmh=10, gust_kmh=15, rain_mm=0)
    site_result = weather_for_date(db, on_date=DAY, site_id=int(site["id"]))
    assert site_result["at_risk"] is False
    assert site_result["record"]["site_name"] == "North yard"
    general = weather_for_date(db, on_date=DAY)
    assert general["at_risk"] is True


def test_record_validation(db: Database, actor: str) -> None:
    with pytest.raises(ValidationError) as raised:
        _forecast(db, actor, wind_kmh=60, gust_kmh=50)
    assert raised.value.code == "weather_gust_below_wind"
    with pytest.raises(ValidationError):
        _forecast(db, actor, condition="hail")
    with pytest.raises(ValidationError):
        _forecast(db, actor, rain_mm=-1)
    with pytest.raises(NotFoundError):
        _forecast(db, actor, site_id=999)
    with pytest.raises(ValidationError):
        list_weather(db, date_from=date(2026, 12, 29), date_to=DAY)
