"""Async client for the Diyanet Awqat Salah REST API.

This module does not import Home Assistant so it can later be published as a
standalone PyPI package (a requirement for inclusion in Home Assistant core).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Any
from urllib.parse import quote

import aiohttp
from yarl import URL

BASE_URL = "https://awqatsalah.diyanet.gov.tr"
REQUEST_TIMEOUT = 30

# Access tokens live 45 minutes and refresh tokens 7 days; keep a safety margin.
ACCESS_TOKEN_LIFETIME = timedelta(minutes=40)
REFRESH_TOKEN_LIFETIME = timedelta(days=6, hours=20)

PRAYER_KEYS: tuple[str, ...] = ("fajr", "sunrise", "dhuhr", "asr", "maghrib", "isha")


class AwqatSalahError(Exception):
    """Base error for the Awqat Salah API."""


class AwqatSalahConnectionError(AwqatSalahError):
    """The API could not be reached or returned an unreadable answer."""


class AwqatSalahAuthError(AwqatSalahError):
    """The credentials were rejected."""


class AwqatSalahQuotaError(AwqatSalahError):
    """The request quota for an endpoint is exhausted."""


@dataclass
class TokenData:
    """Access and refresh token with the times we consider them expired."""

    access_token: str
    refresh_token: str
    access_expires: datetime
    refresh_expires: datetime

    def as_dict(self) -> dict[str, str]:
        """Serialize for storage."""
        return {
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "access_expires": self.access_expires.isoformat(),
            "refresh_expires": self.refresh_expires.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TokenData | None:
        """Deserialize from storage; returns None when the data is unusable."""
        try:
            return cls(
                access_token=data["access_token"],
                refresh_token=data["refresh_token"],
                access_expires=datetime.fromisoformat(data["access_expires"]),
                refresh_expires=datetime.fromisoformat(data["refresh_expires"]),
            )
        except (KeyError, TypeError, ValueError):
            return None


@dataclass
class Place:
    """A country, state or city."""

    id: int
    name: str
    code: str | None = None


@dataclass
class PrayerDay:
    """Prayer times of a single day."""

    date: date
    times: dict[str, datetime]
    hijri_date: str | None = None
    hijri_date_short: str | None = None
    qibla_time: str | None = None
    moon_url: str | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False)


@dataclass
class ReligiousDay:
    """A religious day (kandil, bayram, ...)."""

    date: date
    name: str


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse_date(value: Any) -> tuple[date, tzinfo | None] | None:
    """Parse the date formats used by the API."""
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        pass
    else:
        return parsed.date(), parsed.tzinfo
    for fmt in ("%d.%m.%Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt).date(), None
        except ValueError:
            continue
    return None


def parse_prayer_day(item: dict[str, Any], default_tz: tzinfo) -> PrayerDay | None:
    """Convert one API prayer time record into a PrayerDay.

    Times are local to the city. When the API includes a UTC offset in the
    date it is used, otherwise ``default_tz`` is assumed.
    """
    if not isinstance(item, dict):
        return None
    parsed = None
    for key in (
        "gregorianDateLongIso8601",
        "gregorianDateShortIso8601",
        "gregorianDateShort",
    ):
        if parsed := _parse_date(item.get(key)):
            break
    if parsed is None:
        return None
    day, tz = parsed
    tz = tz or default_tz

    times: dict[str, datetime] = {}
    previous: datetime | None = None
    for key in PRAYER_KEYS:
        value = item.get(key)
        if not isinstance(value, str):
            continue
        try:
            hour, minute = (int(part) for part in value.strip().split(":")[:2])
            moment = datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz)
        except ValueError:
            continue
        # At high latitudes isha can fall after midnight.
        if previous is not None and moment < previous:
            moment += timedelta(days=1)
        times[key] = moment
        previous = moment
    if not times:
        return None
    return PrayerDay(
        date=day,
        times=times,
        hijri_date=item.get("hijriDateLong"),
        hijri_date_short=item.get("hijriDateShort"),
        qibla_time=item.get("qiblaTime"),
        moon_url=item.get("shapeMoonUrl"),
        raw=item,
    )


def parse_religious_days(items: Any) -> list[ReligiousDay]:
    """Convert the religious day list; tolerant because the shape is undocumented."""
    result: list[ReligiousDay] = []
    if not isinstance(items, list):
        return result
    for item in items:
        if not isinstance(item, dict):
            continue
        name = next(
            (
                item[key]
                for key in ("religiousDayName", "name", "title", "dayName")
                if isinstance(item.get(key), str) and item[key].strip()
            ),
            None,
        )
        parsed = None
        for key in (
            "gregorianDate",
            "gregorianDateLongIso8601",
            "gregorianDateShortIso8601",
            "gregorianDateShort",
            "date",
        ):
            if parsed := _parse_date(item.get(key)):
                break
        if name and parsed:
            result.append(ReligiousDay(date=parsed[0], name=name.strip()))
    return result


def _parse_places(items: Any) -> list[Place]:
    places: list[Place] = []
    if not isinstance(items, list):
        return places
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            place_id = int(item["id"])
        except (KeyError, TypeError, ValueError):
            continue
        name = item.get("name") or item.get("code") or str(place_id)
        places.append(Place(id=place_id, name=str(name), code=item.get("code")))
    return places


class AwqatSalahClient:
    """Client for awqatsalah.diyanet.gov.tr."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        email: str,
        password: str,
        tokens: TokenData | None = None,
        on_tokens: Callable[[TokenData], None] | None = None,
    ) -> None:
        """Initialize the client."""
        self._session = session
        self._email = email
        self._password = password
        self._tokens = tokens
        self._on_tokens = on_tokens
        self._lock = asyncio.Lock()

    @property
    def tokens(self) -> TokenData | None:
        """Return the current tokens."""
        return self._tokens

    async def _raw(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        json: Any = None,
        params: dict[str, str] | None = None,
    ) -> tuple[int, Any]:
        url = URL(BASE_URL + path, encoded=True)
        if params:
            url = url.with_query(params)
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                response = await self._session.request(
                    method, url, headers=headers, json=json
                )
                status = response.status
                try:
                    payload = await response.json(content_type=None)
                except ValueError:
                    payload = None
                finally:
                    response.release()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise AwqatSalahConnectionError(
                f"Error communicating with Awqat Salah API: {err}"
            ) from err
        return status, payload

    @staticmethod
    def _message(payload: Any, fallback: str) -> str:
        if isinstance(payload, dict) and isinstance(payload.get("message"), str):
            return payload["message"] or fallback
        return fallback

    def _store_tokens(self, payload: Any) -> bool:
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            return False
        access = data.get("accessToken")
        refresh = data.get("refreshToken")
        if not access or not refresh:
            return False
        now = _utcnow()
        self._tokens = TokenData(
            access_token=access,
            refresh_token=refresh,
            access_expires=now + ACCESS_TOKEN_LIFETIME,
            refresh_expires=now + REFRESH_TOKEN_LIFETIME,
        )
        if self._on_tokens:
            self._on_tokens(self._tokens)
        return True

    async def async_login(self) -> None:
        """Log in with e-mail and password."""
        status, payload = await self._raw(
            "POST",
            "/Auth/Login",
            json={"email": self._email, "password": self._password},
        )
        if status == 429:
            raise AwqatSalahQuotaError(self._message(payload, "Login quota exceeded"))
        if self._store_tokens(payload):
            return
        # The API answers a wrong e-mail/password with 404 and success=false.
        if status in (400, 401, 403, 404) or (
            isinstance(payload, dict) and payload.get("success") is False
        ):
            raise AwqatSalahAuthError(self._message(payload, "Invalid credentials"))
        raise AwqatSalahConnectionError(f"Unexpected login response (HTTP {status})")

    async def _async_refresh(self) -> bool:
        assert self._tokens is not None
        token = quote(self._tokens.refresh_token, safe="")
        status, payload = await self._raw("GET", f"/Auth/RefreshToken/{token}")
        return status < 400 and self._store_tokens(payload)

    async def _ensure_token(self, force: bool = False) -> str:
        async with self._lock:
            now = _utcnow()
            tokens = self._tokens
            if tokens and not force and now < tokens.access_expires:
                return tokens.access_token
            if tokens and now < tokens.refresh_expires:
                if await self._async_refresh():
                    assert self._tokens is not None
                    return self._tokens.access_token
            await self.async_login()
            assert self._tokens is not None
            return self._tokens.access_token

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: dict[str, str] | None = None,
    ) -> Any:
        """Call an authenticated endpoint and return the ``data`` member."""
        status: int = 0
        payload: Any = None
        for attempt in range(2):
            token = await self._ensure_token(force=attempt > 0)
            status, payload = await self._raw(
                method,
                path,
                headers={"Authorization": f"Bearer {token}"},
                json=json,
                params=params,
            )
            if status != 401:
                break
        if status == 401:
            raise AwqatSalahAuthError(self._message(payload, "Unauthorized"))
        if status == 429:
            raise AwqatSalahQuotaError(self._message(payload, "Quota exceeded"))
        if status >= 400:
            raise AwqatSalahError(self._message(payload, f"HTTP {status}"))
        if not isinstance(payload, dict):
            raise AwqatSalahConnectionError("Unexpected response from API")
        if payload.get("success") is False:
            raise AwqatSalahError(self._message(payload, "Request failed"))
        return payload.get("data")

    async def async_get_countries(self) -> list[Place]:
        """Return all countries."""
        return _parse_places(await self._request("GET", "/api/Place/Countries"))

    async def async_get_states(self, country_id: int) -> list[Place]:
        """Return the states (provinces) of a country."""
        return _parse_places(
            await self._request("GET", f"/api/Place/States/{int(country_id)}")
        )

    async def async_get_cities(self, state_id: int) -> list[Place]:
        """Return the cities (districts) of a state."""
        return _parse_places(
            await self._request("GET", f"/api/Place/Cities/{int(state_id)}")
        )

    async def async_get_monthly_raw(self, city_id: int) -> list[dict[str, Any]]:
        """Return the raw monthly prayer time records of a city."""
        data = await self._request("GET", f"/api/PrayerTime/Monthly/{int(city_id)}")
        if not isinstance(data, list):
            raise AwqatSalahError("Unexpected prayer time response")
        return [item for item in data if isinstance(item, dict)]

    async def async_get_religious_days_raw(self, year: int) -> list[dict[str, Any]]:
        """Return the raw religious day records of a year."""
        data = await self._request(
            "GET", "/api/IslamicReligiousDay/ByYear", params={"year": str(int(year))}
        )
        if not isinstance(data, list):
            return []
        return [item for item in data if isinstance(item, dict)]

    async def async_get_quota(self) -> Any:
        """Return the quota information of the account."""
        return await self._request("GET", "/api/Quota/My")
