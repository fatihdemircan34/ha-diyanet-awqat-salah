"""Tests for the Diyanet Awqat Salah integration."""

from datetime import datetime, timedelta, timezone

from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.diyanet_awqat_salah.api import parse_prayer_day
from custom_components.diyanet_awqat_salah.const import DOMAIN, EVENT_PRAYER_TIME
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from .conftest import BASE, CITY_ID, mock_api, monthly_payload

TR = timezone(timedelta(hours=3))
ENTRY_DATA = {
    "email": "user@example.com",
    "password": "secret",
    "country_id": 2,
    "state_id": 539,
    "city_id": CITY_ID,
    "city_name": "İSTANBUL",
}


def _calls(aioclient_mock, fragment: str) -> int:
    return sum(1 for call in aioclient_mock.mock_calls if fragment in str(call[1]))


async def _setup(hass: HomeAssistant, options: dict | None = None) -> MockConfigEntry:
    await hass.config.async_set_time_zone("Europe/Istanbul")
    entry = MockConfigEntry(
        domain=DOMAIN, data=ENTRY_DATA, options=options or {}, unique_id=str(CITY_ID)
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def test_parse_prayer_day() -> None:
    """Times get the offset from the API date."""
    day = parse_prayer_day(monthly_payload()["data"][0], timezone.utc)
    assert day.date.isoformat() == "2026-12-14"
    assert day.times["fajr"] == datetime(2026, 12, 14, 6, 42, tzinfo=TR)
    assert day.hijri_date == "5 Recep 1448"
    # Without an offset the fallback time zone is used.
    item = dict(monthly_payload()["data"][0])
    del item["gregorianDateLongIso8601"]
    day = parse_prayer_day(item, timezone.utc)
    assert day.times["isha"] == datetime(2026, 12, 14, 19, 7, tzinfo=timezone.utc)


async def test_config_flow(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    """Full setup: credentials, country, state, city."""
    freezer.move_to("2026-12-14 09:00:00+03:00")
    await hass.config.async_set_time_zone("Europe/Istanbul")
    mock_api(aioclient_mock)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"email": "user@example.com", "password": "secret"}
    )
    assert result["step_id"] == "country"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"country_id": "2"})
    assert result["step_id"] == "state"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"state_id": "539"})
    assert result["step_id"] == "city"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"city_id": str(CITY_ID)}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "İSTANBUL"
    assert result["data"] == ENTRY_DATA


async def test_config_flow_invalid_auth(hass: HomeAssistant, aioclient_mock) -> None:
    """The API answers wrong credentials with 404 and success=false."""
    aioclient_mock.post(
        f"{BASE}/Auth/Login",
        status=404,
        json={"success": False, "message": "E-posta adresi veya şifre hatalı!"},
    )
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"email": "user@example.com", "password": "wrong"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_entities_and_cache(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    """Sensors and calendar work; a reload does not spend API quota."""
    freezer.move_to("2026-12-14 09:00:00+03:00")
    mock_api(aioclient_mock)
    entry = await _setup(hass)

    states = {state.entity_id: state for state in hass.states.async_all()}
    by_key = {
        ent.unique_id.removeprefix(f"{entry.entry_id}_"): states[ent.entity_id]
        for ent in er.async_get(hass).entities.values()
    }
    assert by_key["dhuhr"].state == "2026-12-14T10:03:00+00:00"
    assert by_key["next_prayer"].state == "dhuhr"
    assert by_key["next_prayer_time"].state == "2026-12-14T10:03:00+00:00"
    assert by_key["hijri_date"].state == "5 Recep 1448"
    assert by_key["calendar"].attributes["message"] == "Dhuhr"

    calendar_id = by_key["calendar"].entity_id
    response = await hass.services.async_call(
        "calendar",
        "get_events",
        {
            "entity_id": calendar_id,
            "start_date_time": "2026-12-17T00:00:00+03:00",
            "end_date_time": "2026-12-18T00:00:00+03:00",
        },
        blocking=True,
        return_response=True,
    )
    summaries = [event["summary"] for event in response[calendar_id]["events"]]
    assert sorted(summaries) == sorted(
        ["Fajr", "Sunrise", "Dhuhr", "Asr", "Maghrib", "Isha", "Regaib Kandili"]
    )

    assert _calls(aioclient_mock, "PrayerTime/Monthly") == 1
    assert _calls(aioclient_mock, "Auth/Login") == 1
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _calls(aioclient_mock, "PrayerTime/Monthly") == 1
    assert _calls(aioclient_mock, "Auth/Login") == 1
    assert _calls(aioclient_mock, "IslamicReligiousDay") == 2


async def test_notifications_and_events(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    """A reminder and the prayer time itself notify and fire bus events."""
    freezer.move_to("2026-12-14 09:00:00+03:00")
    mock_api(aioclient_mock)
    notify_calls = async_mock_service(hass, "notify", "mobile_app_phone")
    events = []
    hass.bus.async_listen(EVENT_PRAYER_TIME, events.append)
    await _setup(
        hass,
        {
            "notify_services": ["notify.mobile_app_phone"],
            "notify_prayers": ["dhuhr"],
            "notify_at_time": True,
            "reminder_minutes": 10,
        },
    )

    for moment in ("2026-12-14 12:53:01+03:00", "2026-12-14 13:03:01+03:00"):
        freezer.move_to(moment)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    assert [event.data["type"] for event in events] == ["reminder", "time"]
    assert events[0].data["prayer"] == "dhuhr"
    assert events[0].data["time"] == "2026-12-14T13:03:00+03:00"
    assert [call.data["message"] for call in notify_calls] == [
        "10 minutes until Dhuhr (İSTANBUL, 13:03).",
        "It is time for Dhuhr (İSTANBUL, 13:03).",
    ]

    # Asr is not selected for notifications, but still fires an event.
    # The jump also passes the 6-hourly refresh; no trigger may get lost.
    freezer.move_to("2026-12-14 15:22:01+03:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(notify_calls) == 2
    assert [(event.data["type"], event.data["prayer"]) for event in events[2:]] == [
        ("reminder", "asr"),
        ("time", "asr"),
    ]


async def test_options_flow_and_test_button(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    """Notification targets are chosen in the options; the button tests them."""
    freezer.move_to("2026-12-14 09:00:00+03:00")
    mock_api(aioclient_mock)
    notify_calls = async_mock_service(hass, "notify", "mobile_app_phone")
    entry = await _setup(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "notify_services": ["notify.mobile_app_phone"],
            "notify_entities": [],
            "notify_prayers": ["fajr", "maghrib"],
            "notify_at_time": True,
            "reminder_minutes": 15,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["reminder_minutes"] == 15

    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": "button.istanbul_send_test_notification"},
        blocking=True,
    )
    assert notify_calls[-1].data["message"] == (
        "Test notification: next prayer is Dhuhr (İSTANBUL, 13:03)."
    )
