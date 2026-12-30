"""Battery reporting and framework connection lifecycle regression tests."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from aiopvapi.resources.shade import BaseShade, ShadeType
from ucapi import sensor
from ucapi_framework import DeviceEvents, ExternalClientDevice

from const import PowerviewConfig, PowerviewCoverInfo
from powerview import SmartHub
from sensor import PowerviewBatterySensor

CONFIG = PowerviewConfig("hub", "192.0.2.1", "PowerView", None)


def shade_info(version, data):
    """Use the real upstream battery conversion, without making HTTP requests."""
    request = SimpleNamespace(api_version=version, hub_ip=CONFIG.address, api_path="home" if version >= 3 else "api")
    shade = BaseShade({"id": 1, "name": "Shade", **data}, ShadeType(0, "shade"), request)
    return PowerviewCoverInfo("1", "shade", "Shade", raw_shade=shade)


@pytest.mark.parametrize(
    "version,data,expected",
    [
        (2, {"batteryKind": 0, "batteryStrength": 90}, 50),
        (2, {"batteryKind": 0, "batteryStrength": 0}, 0),
        (2, {"batteryKind": 0, "batteryStrength": 200}, 100),
        (2, {"batteryKind": 0}, None),
        (2, {"batteryKind": 1, "batteryStrength": 180}, None),
        (2, {"batteryStrength": None}, None),
        (3, {"powerType": 0, "batteryStatus": 3}, 100),
        (3, {"powerType": 0, "batteryStatus": 2}, 50),
        (3, {"powerType": 0, "batteryStatus": 1}, 20),
        (3, {"powerType": 0, "batteryStatus": 0}, 0),
        (3, {"powerType": 1, "batteryStatus": 4}, None),
        (3, {"powerType": 0}, None),
        (3, {"powerType": 0, "batteryStatus": None}, None),
    ],
)
def test_battery_reporting(version, data, expected):
    async def check():
        hub = SmartHub(CONFIG)
        hub._covers = [shade_info(version, data)]
        assert hub.get_battery_level("1") == expected
        assert hub.get_battery_level("missing") is None

    asyncio.run(check())


def test_sensor_updates_missing_readings_and_hub_failure():
    async def check():
        hub = SmartHub(CONFIG)
        hub._covers = [shade_info(3, {"powerType": 0, "batteryStatus": 0})]
        hub.check_client_connected = Mock(return_value=True)
        hub._is_connected = True
        entity = PowerviewBatterySensor(CONFIG, hub.covers[0], hub)
        assert entity.value == 0
        assert entity.device_class == sensor.DeviceClasses.BATTERY
        entity.update = Mock()
        await entity.sync_state()
        assert entity.update.call_args.args[0][sensor.Attributes.STATE] == sensor.States.ON
        hub._covers = [shade_info(3, {"powerType": 0})]
        await entity.sync_state()
        assert entity.update.call_args.args[0][sensor.Attributes.STATE] == sensor.States.UNKNOWN
        hub._is_connected = False
        await entity.sync_state()
        assert entity.update.call_args.args[0][sensor.Attributes.STATE] == sensor.States.UNAVAILABLE

    asyncio.run(check())


def mock_library():
    request = Mock()
    request.websession.closed = False
    request.websession.close = AsyncMock()
    client = Mock(query_firmware=AsyncMock())
    covers = Mock(get_instances=AsyncMock(return_value=[]))
    scenes = Mock(get_instances=AsyncMock(return_value=[]))
    return request, client, covers, scenes


def test_parent_owns_lifecycle_and_closes_session():
    async def check():
        request, client, covers, scenes = mock_library()
        with (
            patch("powerview.AioRequest", return_value=request) as factory,
            patch("powerview.Hub", return_value=client),
            patch("powerview.Shades", return_value=covers),
            patch("powerview.Scenes", return_value=scenes),
        ):
            hub = SmartHub(CONFIG)
            assert isinstance(hub, ExternalClientDevice)
            assert not hub.is_connected
            factory.assert_not_called()
            assert await hub.connect()
            assert hub.is_connected
            poll = hub._poll_task
            assert await hub.connect()
            assert hub._poll_task is poll
            factory.assert_called_once()
            await hub.disconnect()
            assert not hub.is_connected
            assert hub._poll_task is None
            assert hub._watchdog_task is None
            request.websession.close.assert_awaited_once()

    asyncio.run(check())


@pytest.mark.parametrize("failure", ["firmware", "covers", "scenes"])
@pytest.mark.parametrize("cancelled", [False, True])
def test_initial_failure_is_not_reported_connected(failure, cancelled):
    async def check():
        request, client, covers, scenes = mock_library()
        target = {"firmware": client.query_firmware, "covers": covers.get_instances, "scenes": scenes.get_instances}
        target[failure].side_effect = asyncio.CancelledError() if cancelled else OSError("hub unreachable")
        with (
            patch("powerview.AioRequest", return_value=request),
            patch("powerview.Hub", return_value=client),
            patch("powerview.Shades", return_value=covers),
            patch("powerview.Scenes", return_value=scenes),
        ):
            hub = SmartHub(CONFIG)
            hub._enable_watchdog = False
            connected = Mock()
            hub.events.on(DeviceEvents.CONNECTED, connected)
            if cancelled:
                with pytest.raises(asyncio.CancelledError):
                    await hub.connect()
            else:
                assert not await hub.connect()
            assert not hub.is_connected
            connected.assert_not_called()
            assert hub._poll_task is None
            request.websession.close.assert_awaited_once()
            await hub.disconnect()
            request.websession.close.assert_awaited_once()

    asyncio.run(check())


def test_poll_failure_recovers_through_parent_watchdog():
    async def check():
        request, client, covers, scenes = mock_library()
        covers.get_instances.side_effect = [[], OSError("hub offline"), []]
        recovered = asyncio.Event()
        with (
            patch("powerview.AioRequest", return_value=request) as factory,
            patch("powerview.Hub", return_value=client),
            patch("powerview.Shades", return_value=covers),
            patch("powerview.Scenes", return_value=scenes),
        ):
            hub = SmartHub(CONFIG)
            hub.POLL_INTERVAL = 0.001
            hub._watchdog_interval = 0.001
            hub._reconnect_delay = 0.001

            def on_connected(_):
                if factory.call_count == 2:
                    # Keep the recovered poll from exhausting the mock responses.
                    hub.POLL_INTERVAL = 60
                    recovered.set()

            hub.events.on(DeviceEvents.CONNECTED, on_connected)
            try:
                assert await hub.connect()
                await asyncio.wait_for(recovered.wait(), timeout=1)
                assert hub.is_connected
                assert factory.call_count == 2
                request.websession.close.assert_awaited_once()
            finally:
                await hub.disconnect()

    asyncio.run(check())


def test_late_battery_reporting_registers_only_once():
    async def check():
        driver = Mock()
        registered = set()
        driver.api.available_entities.contains.side_effect = lambda entity_id: entity_id in registered
        driver.add_entity.side_effect = lambda entity: registered.add(entity.id)
        hub = SmartHub(CONFIG, driver=driver)
        hub._covers = [shade_info(3, {"powerType": 0})]
        hub._register_new_battery_sensors()
        driver.add_entity.assert_not_called()
        hub._covers = [shade_info(3, {"powerType": 0, "batteryStatus": 0})]
        hub._register_new_battery_sensors()
        hub._register_new_battery_sensors()
        driver.add_entity.assert_called_once()
        assert driver.add_entity.call_args.args[0].value == 0

    asyncio.run(check())


def test_poll_refreshes_battery_from_hub_without_radio_refresh():
    async def check():
        request, client, covers, scenes = mock_library()
        initial = shade_info(3, {"powerType": 0, "batteryStatus": 3}).raw_shade
        updated = shade_info(3, {"powerType": 0, "batteryStatus": 1}).raw_shade
        covers.get_instances.side_effect = [[initial], [updated]]
        refreshed = asyncio.Event()
        with (
            patch("powerview.AioRequest", return_value=request),
            patch("powerview.Hub", return_value=client),
            patch("powerview.Shades", return_value=covers),
            patch("powerview.Scenes", return_value=scenes),
        ):
            hub = SmartHub(CONFIG)
            hub.POLL_INTERVAL = 0.001

            def on_update():
                if hub.get_battery_level("1") == 20:
                    hub.POLL_INTERVAL = 60
                    refreshed.set()

            hub.events.on(DeviceEvents.UPDATE, on_update)
            try:
                assert await hub.connect()
                assert hub.get_battery_level("1") == 100
                await asyncio.wait_for(refreshed.wait(), timeout=1)
                assert hub.get_battery_level("1") == 20
            finally:
                await hub.disconnect()

    asyncio.run(check())
