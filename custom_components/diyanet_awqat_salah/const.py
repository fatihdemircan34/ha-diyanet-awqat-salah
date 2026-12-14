"""Constants for the Diyanet Awqat Salah integration."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "diyanet_awqat_salah"
MANUFACTURER = "Diyanet İşleri Başkanlığı"

CONF_COUNTRY_ID = "country_id"
CONF_STATE_ID = "state_id"
CONF_CITY_ID = "city_id"
CONF_CITY_NAME = "city_name"

# Options
CONF_NOTIFY_SERVICES = "notify_services"
CONF_NOTIFY_ENTITIES = "notify_entities"
CONF_NOTIFY_PRAYERS = "notify_prayers"
CONF_NOTIFY_AT_TIME = "notify_at_time"
CONF_REMINDER_MINUTES = "reminder_minutes"

PRAYERS: tuple[str, ...] = ("fajr", "sunrise", "dhuhr", "asr", "maghrib", "isha")
DEFAULT_NOTIFY_PRAYERS: list[str] = ["fajr", "dhuhr", "asr", "maghrib", "isha"]
DEFAULT_NOTIFY_AT_TIME = True
DEFAULT_REMINDER_MINUTES = 0

# Event fired on the Home Assistant event bus.
EVENT_PRAYER_TIME = f"{DOMAIN}_prayer_time"
EVENT_TYPE_TIME = "time"
EVENT_TYPE_REMINDER = "reminder"

# How long a prayer time is shown as an "active" calendar event.
CALENDAR_EVENT_DURATION = timedelta(minutes=15)

# The API allows very few calls per endpoint, so data is cached on disk and
# only refreshed when it is about to run out.
UPDATE_INTERVAL = timedelta(hours=6)
MIN_FETCH_INTERVAL = timedelta(hours=24)
MAX_CACHE_AGE = timedelta(days=7)
MIN_FUTURE_DAYS = 3

STORAGE_VERSION = 1

PRAYER_NAMES: dict[str, dict[str, str]] = {
    "tr": {
        "fajr": "İmsak",
        "sunrise": "Güneş",
        "dhuhr": "Öğle",
        "asr": "İkindi",
        "maghrib": "Akşam",
        "isha": "Yatsı",
    },
    "en": {
        "fajr": "Fajr",
        "sunrise": "Sunrise",
        "dhuhr": "Dhuhr",
        "asr": "Asr",
        "maghrib": "Maghrib",
        "isha": "Isha",
    },
}

MESSAGES: dict[str, dict[str, str]] = {
    "tr": {
        "title": "Namaz Vakti",
        "time": "{prayer} vakti girdi ({city}, {time}).",
        "reminder": "{prayer} vaktine {minutes} dakika kaldı ({city}, {time}).",
        "test": "Test bildirimi: sıradaki vakit {prayer} ({city}, {time}).",
    },
    "en": {
        "title": "Prayer Time",
        "time": "It is time for {prayer} ({city}, {time}).",
        "reminder": "{minutes} minutes until {prayer} ({city}, {time}).",
        "test": "Test notification: next prayer is {prayer} ({city}, {time}).",
    },
}


def language_key(language: str | None) -> str:
    """Return the supported language key for a Home Assistant language."""
    return "tr" if (language or "").lower().startswith("tr") else "en"


def prayer_name(prayer: str, language: str | None) -> str:
    """Return the localized display name of a prayer."""
    return PRAYER_NAMES[language_key(language)].get(prayer, prayer)
