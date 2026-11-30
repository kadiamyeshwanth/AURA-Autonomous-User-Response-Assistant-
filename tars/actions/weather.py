from __future__ import annotations

import json
import logging
from urllib.error import URLError
from urllib.parse import quote
from urllib.request import urlopen

from tars.actions.results import ExecutionResult

logger = logging.getLogger(__name__)

# WMO weather interpretation codes → plain words
_CODES = {
    0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast",
    45: "foggy", 48: "foggy", 51: "drizzling", 53: "drizzling", 55: "drizzling heavily",
    61: "raining lightly", 63: "raining", 65: "raining heavily", 66: "freezing rain", 67: "freezing rain",
    71: "snowing lightly", 73: "snowing", 75: "snowing heavily", 77: "snow grains",
    80: "showery", 81: "showery", 82: "with heavy showers", 85: "with snow showers", 86: "with snow showers",
    95: "stormy", 96: "stormy with hail", 99: "stormy with hail",
}


class WeatherAction:
    """Today's weather from Open-Meteo (free, no API key). Needs a city name."""

    GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search?name={city}&count=1&language=en&format=json"
    FORECAST_URL = (
        "https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
        "&current=temperature_2m,weather_code&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max"
        "&timezone=auto&forecast_days=1"
    )

    def __init__(self, fetch=None) -> None:
        self._fetch = fetch or self._http_json

    @staticmethod
    def _http_json(url: str) -> dict:
        with urlopen(url, timeout=8) as response:
            return json.loads(response.read())

    def geocode(self, city: str) -> tuple[float, float, str] | None:
        data = self._fetch(self.GEOCODE_URL.format(city=quote(city)))
        results = data.get("results") or []
        if not results:
            return None
        hit = results[0]
        label = hit.get("name", city)
        if hit.get("country"):
            label = f"{label}, {hit['country']}"
        return float(hit["latitude"]), float(hit["longitude"]), label

    def today(self, city: str | None) -> ExecutionResult:
        if not city:
            return ExecutionResult(False, "I don't know where you are. Say: remember that my city is [city].")
        try:
            place = self.geocode(city)
            if place is None:
                return ExecutionResult(False, f"I couldn't find a place called '{city}'.")
            lat, lon, label = place
            data = self._fetch(self.FORECAST_URL.format(lat=lat, lon=lon))
        except (URLError, OSError, ValueError, KeyError, TimeoutError) as exc:
            logger.warning("Weather lookup failed: %s", exc)
            return ExecutionResult(False, "I couldn't reach the weather service right now.")

        try:
            current = data["current"]
            daily = data["daily"]
            temp = round(float(current["temperature_2m"]))
            sky = _CODES.get(int(current.get("weather_code", -1)), "changeable")
            high = round(float(daily["temperature_2m_max"][0]))
            low = round(float(daily["temperature_2m_min"][0]))
            rain = daily.get("precipitation_probability_max", [None])[0]
        except (KeyError, IndexError, TypeError, ValueError):
            return ExecutionResult(False, "The weather service answered, but not in a form I understand.")

        rain_note = f" with a {int(rain)} percent chance of rain" if rain is not None and rain >= 20 else ""
        return ExecutionResult(
            True,
            f"In {label} it's {temp} degrees and {sky}, with a high of {high} and a low of {low}{rain_note}.",
        )
