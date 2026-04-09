from __future__ import annotations

import json
import os
import ssl
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Mapping


class ExternalContextError(RuntimeError):
    """Raised when external context providers cannot serve the request."""


@dataclass(slots=True)
class ExternalContextConfig:
    """Configuration for weather, holiday, and news providers."""

    country_code: str = field(default_factory=lambda: os.getenv("EXTERNAL_COUNTRY_CODE", "BR"))
    timeout: float = field(default_factory=lambda: float(os.getenv("EXTERNAL_CONTEXT_TIMEOUT", "20")))
    weather_geocoding_base: str = field(
        default_factory=lambda: os.getenv(
            "OPEN_METEO_GEOCODING_BASE", "https://geocoding-api.open-meteo.com/v1/search"
        )
    )
    weather_forecast_base: str = field(
        default_factory=lambda: os.getenv(
            "OPEN_METEO_FORECAST_BASE", "https://api.open-meteo.com/v1/forecast"
        )
    )
    weather_archive_base: str = field(
        default_factory=lambda: os.getenv(
            "OPEN_METEO_ARCHIVE_BASE", "https://archive-api.open-meteo.com/v1/archive"
        )
    )
    holiday_base: str = field(
        default_factory=lambda: os.getenv(
            "NAGER_DATE_BASE", "https://date.nager.at/api/v3/PublicHolidays"
        )
    )
    news_provider: str = field(default_factory=lambda: os.getenv("NEWS_PROVIDER", "newsapi"))
    news_base: str = field(
        default_factory=lambda: os.getenv("NEWS_API_BASE", "https://newsapi.org/v2/everything")
    )
    news_api_key: str = field(default_factory=lambda: os.getenv("NEWS_API_KEY", ""))
    news_language: str = field(default_factory=lambda: os.getenv("NEWS_LANGUAGE", "pt"))
    news_domains: str = field(default_factory=lambda: os.getenv("NEWS_DOMAINS", ""))
    local_holiday_file: str | None = field(
        default_factory=lambda: os.getenv("BRAZIL_LOCAL_HOLIDAY_FILE")
    )


class BrazilExternalContextService:
    """Fetch weather, holidays, and city news for Brazil cities."""

    def __init__(self, config: ExternalContextConfig | None = None):
        self.config = config or ExternalContextConfig()
        self._ssl_context = ssl.create_default_context()

    def get_city_context(
        self,
        *,
        city: str,
        target_date: str | None = None,
        include_news: bool = True,
    ) -> dict[str, Any]:
        resolved_date = self._resolve_date(target_date)
        weather = self.get_city_weather(city=city, target_date=resolved_date.isoformat())
        holidays = self.get_city_holidays(city=city, target_date=resolved_date.isoformat())
        news = (
            self.get_city_news(city=city, target_date=resolved_date.isoformat())
            if include_news
            else {"available": False, "reason": "include_news=false"}
        )
        return {
            "city": city,
            "country_code": self.config.country_code,
            "target_date": resolved_date.isoformat(),
            "weather": weather,
            "holidays": holidays,
            "news": news,
        }

    def get_city_weather(self, *, city: str, target_date: str | None = None) -> dict[str, Any]:
        resolved_date = self._resolve_date(target_date)
        location = self._resolve_city(city)
        today = date.today()

        if resolved_date < today:
            endpoint = self.config.weather_archive_base
            params = {
                "latitude": location["latitude"],
                "longitude": location["longitude"],
                "start_date": resolved_date.isoformat(),
                "end_date": resolved_date.isoformat(),
                "daily": ",".join(
                    [
                        "weather_code",
                        "temperature_2m_mean",
                        "temperature_2m_max",
                        "temperature_2m_min",
                        "precipitation_sum",
                        "precipitation_hours",
                        "wind_speed_10m_max",
                        "wind_gusts_10m_max",
                    ]
                ),
                "timezone": "auto",
                "wind_speed_unit": "kmh",
            }
            payload = self._fetch_json(endpoint, params)
            daily = payload.get("daily", {})
            return self._build_weather_payload(
                city=city,
                resolved_date=resolved_date,
                location=location,
                weather_kind="historical",
                weather_code=self._pick_first(daily.get("weather_code")),
                temp_mean=self._pick_first(daily.get("temperature_2m_mean")),
                temp_max=self._pick_first(daily.get("temperature_2m_max")),
                temp_min=self._pick_first(daily.get("temperature_2m_min")),
                precipitation_sum=self._pick_first(daily.get("precipitation_sum")),
                precipitation_hours=self._pick_first(daily.get("precipitation_hours")),
                max_wind_speed=self._pick_first(daily.get("wind_speed_10m_max")),
                max_wind_gust=self._pick_first(daily.get("wind_gusts_10m_max")),
            )

        endpoint = self.config.weather_forecast_base
        params = {
            "latitude": location["latitude"],
            "longitude": location["longitude"],
            "daily": ",".join(
                [
                    "weather_code",
                    "temperature_2m_mean",
                    "temperature_2m_max",
                    "temperature_2m_min",
                    "precipitation_sum",
                    "precipitation_hours",
                    "wind_speed_10m_max",
                    "wind_gusts_10m_max",
                ]
            ),
            "timezone": "auto",
            "wind_speed_unit": "kmh",
            "forecast_days": 16,
        }
        payload = self._fetch_json(endpoint, params)
        daily = payload.get("daily", {})
        times = daily.get("time", [])
        try:
            index = times.index(resolved_date.isoformat())
        except ValueError as exc:
            raise ExternalContextError(
                f"Weather forecast for {resolved_date.isoformat()} is unavailable for {city}."
            ) from exc

        return self._build_weather_payload(
            city=city,
            resolved_date=resolved_date,
            location=location,
            weather_kind="forecast" if resolved_date > today else "current_day_forecast",
            weather_code=self._pick_index(daily.get("weather_code"), index),
            temp_mean=self._pick_index(daily.get("temperature_2m_mean"), index),
            temp_max=self._pick_index(daily.get("temperature_2m_max"), index),
            temp_min=self._pick_index(daily.get("temperature_2m_min"), index),
            precipitation_sum=self._pick_index(daily.get("precipitation_sum"), index),
            precipitation_hours=self._pick_index(daily.get("precipitation_hours"), index),
            max_wind_speed=self._pick_index(daily.get("wind_speed_10m_max"), index),
            max_wind_gust=self._pick_index(daily.get("wind_gusts_10m_max"), index),
        )

    def get_city_holidays(self, *, city: str, target_date: str | None = None) -> dict[str, Any]:
        resolved_date = self._resolve_date(target_date)
        country_code = self.config.country_code.upper()
        endpoint = f"{self.config.holiday_base}/{resolved_date.year}/{country_code}"
        holidays = self._fetch_json(endpoint)

        on_date = [
            {
                "date": item["date"],
                "name": item.get("name"),
                "local_name": item.get("localName"),
                "types": item.get("types", []),
                "scope": "national",
            }
            for item in holidays
            if item.get("date") == resolved_date.isoformat()
        ]
        nearby = [
            {
                "date": item["date"],
                "name": item.get("name"),
                "local_name": item.get("localName"),
                "types": item.get("types", []),
                "scope": "national",
            }
            for item in holidays
            if abs((self._parse_date(item["date"]) - resolved_date).days) <= 3
        ]

        local_holidays = self._lookup_local_holidays(city=city, target_date=resolved_date)

        return {
            "city": city,
            "country_code": country_code,
            "target_date": resolved_date.isoformat(),
            "is_holiday": bool(on_date or local_holidays["on_date"]),
            "holidays_on_date": on_date,
            "nearby_holidays": nearby,
            "local_holidays_on_date": local_holidays["on_date"],
            "local_nearby_holidays": local_holidays["nearby"],
            "notes": (
                "National holidays are from Nager.Date. City-specific holidays require a local holiday file."
                if not self.config.local_holiday_file
                else "National holidays are from Nager.Date; local holidays are from the configured file."
            ),
        }

    def get_city_news(
        self,
        *,
        city: str,
        target_date: str | None = None,
        limit: int = 5,
    ) -> dict[str, Any]:
        if self.config.news_provider != "newsapi":
            return {
                "available": False,
                "reason": f"Unsupported news provider: {self.config.news_provider}",
                "articles": [],
            }
        if not self.config.news_api_key:
            return {
                "available": False,
                "reason": "NEWS_API_KEY is not configured.",
                "articles": [],
            }

        resolved_date = self._resolve_date(target_date)
        from_date = (resolved_date - timedelta(days=2)).isoformat()
        to_date = (resolved_date + timedelta(days=1)).isoformat()
        params = {
            "q": f'"{city}"',
            "language": self.config.news_language,
            "sortBy": "publishedAt",
            "from": from_date,
            "to": to_date,
            "pageSize": min(max(limit, 1), 10),
        }
        if self.config.news_domains:
            params["domains"] = self.config.news_domains

        payload = self._fetch_json(
            self.config.news_base,
            params=params,
            headers={"X-Api-Key": self.config.news_api_key},
        )
        articles = payload.get("articles", [])
        return {
            "available": True,
            "provider": "newsapi",
            "target_date": resolved_date.isoformat(),
            "article_count": len(articles),
            "articles": [
                {
                    "source": (item.get("source") or {}).get("name"),
                    "title": item.get("title"),
                    "description": item.get("description"),
                    "published_at": item.get("publishedAt"),
                    "url": item.get("url"),
                }
                for item in articles
            ],
        }

    def _resolve_city(self, city: str) -> dict[str, Any]:
        params = {
            "name": city,
            "count": 5,
            "language": "pt",
            "countryCode": self.config.country_code.upper(),
            "format": "json",
        }
        payload = self._fetch_json(self.config.weather_geocoding_base, params)
        results = payload.get("results") or []
        if not results:
            raise ExternalContextError(
                f"Cannot resolve city {city!r} in country {self.config.country_code}."
            )
        best = results[0]
        return {
            "name": best.get("name"),
            "admin1": best.get("admin1"),
            "country": best.get("country"),
            "latitude": best.get("latitude"),
            "longitude": best.get("longitude"),
            "timezone": best.get("timezone"),
        }

    def _build_weather_payload(
        self,
        *,
        city: str,
        resolved_date: date,
        location: Mapping[str, Any],
        weather_kind: str,
        weather_code: float | int | None,
        temp_mean: float | None,
        temp_max: float | None,
        temp_min: float | None,
        precipitation_sum: float | None,
        precipitation_hours: float | None,
        max_wind_speed: float | None,
        max_wind_gust: float | None,
    ) -> dict[str, Any]:
        code = int(weather_code) if weather_code is not None else None
        weather_label = WEATHER_CODE_LABELS.get(code, "Unknown")
        precipitation_sum = precipitation_sum or 0.0
        precipitation_hours = precipitation_hours or 0.0
        max_wind_speed = max_wind_speed or 0.0
        max_wind_gust = max_wind_gust or 0.0

        is_rainy = precipitation_sum >= 1 or code in RAIN_RELATED_CODES
        is_windy = max_wind_gust >= 40 or max_wind_speed >= 30
        summary_parts = [weather_label]
        if is_rainy:
            summary_parts.append(f"降水 {precipitation_sum:.1f} mm")
        if is_windy:
            summary_parts.append(f"最大阵风 {max_wind_gust:.1f} km/h")

        return {
            "city": city,
            "resolved_location": dict(location),
            "date": resolved_date.isoformat(),
            "kind": weather_kind,
            "summary": "，".join(summary_parts),
            "weather_code": code,
            "weather_label": weather_label,
            "is_rainy": is_rainy,
            "is_windy": is_windy,
            "temperature": {
                "mean_c": self._round_or_none(temp_mean),
                "max_c": self._round_or_none(temp_max),
                "min_c": self._round_or_none(temp_min),
            },
            "precipitation": {
                "sum_mm": self._round_or_none(precipitation_sum),
                "hours": self._round_or_none(precipitation_hours),
            },
            "wind": {
                "max_speed_kmh": self._round_or_none(max_wind_speed),
                "max_gust_kmh": self._round_or_none(max_wind_gust),
            },
        }

    def _lookup_local_holidays(self, *, city: str, target_date: date) -> dict[str, Any]:
        if not self.config.local_holiday_file:
            return {"on_date": [], "nearby": []}

        path = Path(self.config.local_holiday_file)
        if not path.exists():
            return {"on_date": [], "nearby": []}

        with path.open(encoding="utf-8") as handle:
            payload = json.load(handle)

        raw_items = payload.get(city) or payload.get(city.lower()) or []
        on_date = []
        nearby = []
        for item in raw_items:
            holiday_date = self._parse_date(item["date"])
            normalized = {
                "date": item["date"],
                "name": item.get("name"),
                "scope": item.get("scope", "city"),
            }
            if holiday_date == target_date:
                on_date.append(normalized)
            if abs((holiday_date - target_date).days) <= 3:
                nearby.append(normalized)
        return {"on_date": on_date, "nearby": nearby}

    def _fetch_json(
        self,
        url: str,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Any:
        request_url = url
        if params:
            query = urllib.parse.urlencode(
                {key: value for key, value in params.items() if value is not None}
            )
            request_url = f"{url}?{query}"

        request = urllib.request.Request(
            request_url,
            headers={"User-Agent": "attribution-agent/1.0", **(headers or {})},
        )
        with urllib.request.urlopen(
            request,
            timeout=self.config.timeout,
            context=self._ssl_context,
        ) as response:
            body = response.read().decode("utf-8")
            return json.loads(body)

    @staticmethod
    def _parse_date(value: str) -> date:
        return datetime.strptime(value, "%Y-%m-%d").date()

    @staticmethod
    def _resolve_date(target_date: str | None) -> date:
        return (
            datetime.strptime(target_date, "%Y-%m-%d").date() if target_date else date.today()
        )

    @staticmethod
    def _pick_first(values: list[Any] | None) -> Any:
        if not values:
            return None
        return values[0]

    @staticmethod
    def _pick_index(values: list[Any] | None, index: int) -> Any:
        if not values or index >= len(values):
            return None
        return values[index]

    @staticmethod
    def _round_or_none(value: float | None) -> float | None:
        if value is None:
            return None
        return round(float(value), 2)


RAIN_RELATED_CODES = {
    51,
    53,
    55,
    56,
    57,
    61,
    63,
    65,
    66,
    67,
    80,
    81,
    82,
    95,
    96,
    99,
}


WEATHER_CODE_LABELS = {
    0: "晴",
    1: "大部晴朗",
    2: "局部多云",
    3: "阴",
    45: "雾",
    48: "冻雾",
    51: "小毛毛雨",
    53: "中毛毛雨",
    55: "大毛毛雨",
    56: "小冻毛毛雨",
    57: "大冻毛毛雨",
    61: "小雨",
    63: "中雨",
    65: "大雨",
    66: "小冻雨",
    67: "大冻雨",
    71: "小雪",
    73: "中雪",
    75: "大雪",
    77: "雪粒",
    80: "小阵雨",
    81: "中阵雨",
    82: "大阵雨",
    85: "小阵雪",
    86: "大阵雪",
    95: "雷暴",
    96: "雷暴伴小冰雹",
    99: "雷暴伴大冰雹",
}
