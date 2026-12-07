"""Battery sensors for PowerView shades with reported battery data."""

from typing import TYPE_CHECKING

from ucapi import EntityTypes, sensor
from ucapi_framework import SensorEntity, create_entity_id

from const import PowerviewConfig, PowerviewCoverInfo

if TYPE_CHECKING:
    from powerview import SmartHub


class PowerviewBatterySensor(SensorEntity):
    """Expose the battery percentage supplied by aiopvapi."""

    def __init__(self, config: PowerviewConfig, cover_info: PowerviewCoverInfo, device: "SmartHub") -> None:
        self._device = device
        self._shade_id = cover_info.device_id
        level = device.get_battery_level(self._shade_id)
        super().__init__(
            create_entity_id(EntityTypes.SENSOR, config.identifier, f"{self._shade_id}_battery"),
            f"{cover_info.name} Battery",
            features=[],
            attributes={
                sensor.Attributes.STATE: sensor.States.ON if level is not None else sensor.States.UNKNOWN,
                sensor.Attributes.VALUE: level,
                sensor.Attributes.UNIT: "%",
            },
            device_class=sensor.DeviceClasses.BATTERY,
        )
        self.subscribe_to_device(device)

    async def sync_state(self) -> None:
        """Mark missing readings unknown and disconnected hubs unavailable."""
        level = self._device.get_battery_level(self._shade_id)
        state = sensor.States.ON if level is not None else sensor.States.UNKNOWN
        if not self._device.is_connected:
            state = sensor.States.UNAVAILABLE
        self.update({sensor.Attributes.STATE: state, sensor.Attributes.VALUE: level})
