"""Thin async wrapper around the Open-Meteo public API (no key required)."""
from __future__ import annotations

from typing import Any

import httpx

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ALERTS_URL = "https://api.open-meteo.com/v1/forecast"  # severe weather via daily flags

_client: httpx.AsyncClient | None = None


def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=10.0)
    return _client


async def geocode(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Resolve a place name to candidate lat/lon results."""
    r = await _get_client().get(
        GEOCODE_URL, params={"name": query, "count": limit, "format": "json"}
    )
    r.raise_for_status()
    return r.json().get("results", []) or []


async def _resolve_one(location: str) -> dict[str, Any]:
    results = await geocode(location, limit=1)
    if not results:
        raise ValueError(f"Could not resolve location: {location!r}")
    return results[0]


async def current_weather(location: str) -> dict[str, Any]:
    place = await _resolve_one(location)
    r = await _get_client().get(
        FORECAST_URL,
        params={
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code",
            "timezone": "auto",
        },
    )
    r.raise_for_status()
    data = r.json()
    return {
        "location": f"{place['name']}, {place.get('country', '')}".strip(", "),
        "latitude": place["latitude"],
        "longitude": place["longitude"],
        "current": data.get("current", {}),
        "units": data.get("current_units", {}),
    }


async def forecast(location: str, days: int = 3) -> dict[str, Any]:
    days = max(1, min(days, 16))
    place = await _resolve_one(location)
    r = await _get_client().get(
        FORECAST_URL,
        params={
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,weather_code",
            "forecast_days": days,
            "timezone": "auto",
        },
    )
    r.raise_for_status()
    data = r.json()
    return {
        "location": f"{place['name']}, {place.get('country', '')}".strip(", "),
        "days": days,
        "daily": data.get("daily", {}),
        "units": data.get("daily_units", {}),
    }


async def severe_alerts(location: str) -> dict[str, Any]:
    """Open-Meteo doesn't expose government alerts, so we synthesize a simple
    'severe' signal from forecast data: heavy precipitation or extreme temps."""
    fc = await forecast(location, days=2)
    daily = fc["daily"]
    alerts: list[dict[str, Any]] = []
    for i, day in enumerate(daily.get("time", [])):
        precip = (daily.get("precipitation_sum") or [0])[i]
        tmax = (daily.get("temperature_2m_max") or [0])[i]
        tmin = (daily.get("temperature_2m_min") or [0])[i]
        if precip and precip >= 25:
            alerts.append({"date": day, "kind": "heavy_precipitation", "value_mm": precip})
        if tmax >= 38:
            alerts.append({"date": day, "kind": "extreme_heat", "temp_c": tmax})
        if tmin <= -15:
            alerts.append({"date": day, "kind": "extreme_cold", "temp_c": tmin})
    return {"location": fc["location"], "alerts": alerts}
