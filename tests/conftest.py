"""Fixtures for the Diyanet Awqat Salah tests."""

from datetime import date, timedelta

import pytest

BASE = "https://awqatsalah.diyanet.gov.tr"
CITY_ID = 9541
START = date(2026, 12, 14)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable loading of the custom integration."""


def monthly_payload(start: date = START, days: int = 30) -> dict:
    """Build a Monthly response in the API's format."""
    data = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        data.append(
            {
                "shapeMoonUrl": "http://namazvakti.diyanet.gov.tr/images/r1.gif",
                "fajr": "06:42",
                "sunrise": "08:14",
                "dhuhr": "13:03",
                "asr": "15:22",
                "maghrib": "17:41",
                "isha": "19:07",
                "astronomicalSunset": "17:34",
                "astronomicalSunrise": "08:21",
                "hijriDateShort": "5.7.1448",
                "hijriDateLong": "5 Recep 1448",
                "qiblaTime": "11:40",
                "gregorianDateShort": day.strftime("%d.%m.%Y"),
                "gregorianDateShortIso8601": day.strftime("%d.%m.%Y"),
                "gregorianDateLong": day.strftime("%d %B %Y"),
                "gregorianDateLongIso8601": f"{day.isoformat()}T00:00:00.0000000+03:00",
            }
        )
    return {"success": True, "message": None, "data": data}


def mock_api(aioclient_mock, *, monthly: dict | None = None) -> None:
    """Register the API endpoints used by the integration."""
    aioclient_mock.post(
        f"{BASE}/Auth/Login",
        json={"success": True, "data": {"accessToken": "acc", "refreshToken": "ref"}},
    )
    aioclient_mock.get(
        f"{BASE}/api/Place/Countries",
        json={
            "success": True,
            "data": [
                {"id": 2, "code": "TURKIYE", "name": "TÜRKİYE"},
                {"id": 13, "code": "GERMANY", "name": "ALMANYA"},
            ],
        },
    )
    aioclient_mock.get(
        f"{BASE}/api/Place/States/2",
        json={"success": True, "data": [{"id": 539, "code": "ISTANBUL", "name": "İSTANBUL"}]},
    )
    aioclient_mock.get(
        f"{BASE}/api/Place/Cities/539",
        json={"success": True, "data": [{"id": CITY_ID, "code": "ISTANBUL", "name": "İSTANBUL"}]},
    )
    aioclient_mock.get(
        f"{BASE}/api/PrayerTime/Monthly/{CITY_ID}", json=monthly or monthly_payload()
    )
    for year in (2026, 2027):
        aioclient_mock.get(
            f"{BASE}/api/IslamicReligiousDay/ByYear?year={year}",
            json={
                "success": True,
                "data": [
                    {
                        "religiousDayName": "Regaib Kandili",
                        "gregorianDate": f"{year}-12-17T00:00:00",
                    }
                ],
            },
        )
