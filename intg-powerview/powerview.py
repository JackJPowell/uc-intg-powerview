"""
This module implements the Powerview communication of the Remote Two/3 integration driver.

"""

import asyncio
import logging
from asyncio import AbstractEventLoop
from typing import cast

from aiopvapi.helpers.aiorequest import AioRequest
from aiopvapi.helpers.constants import SHADE_BATTERY_STATUS, SHADE_BATTERY_STRENGTH
from aiopvapi.hub import Hub
from aiopvapi.resources.scene import Scene
from aiopvapi.resources.shade import BaseShade, ShadePosition
from aiopvapi.scenes import Scenes
from aiopvapi.shades import Shades
from ucapi import EntityTypes
from ucapi.button import States as ButtonStates
from ucapi.cover import States as CoverStates
from ucapi_framework import (
    BaseConfigManager,
    BaseIntegrationDriver,
    ButtonAttributes,
    CoverAttributes,
    ExternalClientDevice,
    create_entity_id,
)

from const import PowerviewConfig, PowerviewCoverInfo, PowerviewSceneInfo
from sensor import PowerviewBatterySensor

_LOG = logging.getLogger(__name__)


class SmartHub(ExternalClientDevice):
    """PowerView client with framework-managed connection recovery."""

    POLL_INTERVAL = 30

    def __init__(
        self,
        config: PowerviewConfig,
        loop: AbstractEventLoop | None = None,
        config_manager: BaseConfigManager[PowerviewConfig] | None = None,
        driver: BaseIntegrationDriver | None = None,
    ) -> None:
        """Create instance."""
        super().__init__(config, loop, config_manager=config_manager, driver=driver)
        # aiopvapi is HTTP based, so health is determined by successful polls.
        self._client_ready = False
        self._request: AioRequest
        self._cover_entry_point: Shades
        self._scene_entry_point: Scenes
        self._poll_task: asyncio.Task[None] | None = None
        self._covers: list[PowerviewCoverInfo] = []
        self._scenes: list[PowerviewSceneInfo] = []
        self._raw_covers: list[BaseShade] = []
        self._raw_scenes: list[Scene] = []
        self.radio_operation_lock = asyncio.Lock()
        # Attribute storage keyed by device_id (str), NOT entity_id
        self._cover_attributes: dict[str, CoverAttributes] = {}
        self._button_attributes: dict[str, ButtonAttributes] = {}

    @property
    def device_config(self) -> PowerviewConfig:
        """Return the device configuration."""
        return self._device_config

    @property
    def identifier(self) -> str:
        """Return the device identifier."""
        return self._device_config.identifier

    @property
    def log_id(self) -> str:
        """Return a log identifier."""
        return self.device_config.identifier

    @property
    def name(self) -> str:
        """Return the device name."""
        return self.device_config.name

    @property
    def address(self) -> str | None:
        """Return the optional device address."""
        return self.device_config.address

    @property
    def covers(self) -> list[PowerviewCoverInfo]:
        """Return the list of cover entities."""
        return self._covers

    @property
    def scenes(self) -> list[PowerviewSceneInfo]:
        """Return the list of scene entities."""
        return self._scenes

    def get_cover_attributes(self, device_id: str) -> CoverAttributes | None:
        """Return cover attributes for the given device_id."""
        return self._cover_attributes.get(device_id)

    def get_button_attributes(self, device_id: str) -> ButtonAttributes | None:
        """Return button attributes for the given device_id."""
        return self._button_attributes.get(device_id)

    async def create_client(self) -> Hub:
        """Create the library client only when the framework connects."""
        self._request = AioRequest(self.device_config.address, self._loop, timeout=10)
        self._cover_entry_point = Shades(self._request)
        self._scene_entry_point = Scenes(self._request)
        return Hub(self._request)

    async def connect_client(self) -> None:
        """Verify the hub and populate entities before reporting connected."""
        try:
            await self._client.query_firmware()
            await self._update_covers()
            await self._update_scenes()
        except (Exception, asyncio.CancelledError):
            await self.disconnect_client()
            raise
        self._client_ready = True
        self._poll_task = asyncio.create_task(self._poll_updates())
        self.push_update()

    async def disconnect_client(self) -> None:
        """Stop refreshes and close the HTTP session owned by aiopvapi."""
        self._client_ready = False
        if self._poll_task is not None:
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
            self._poll_task = None
        await self._request.websession.close()

    def check_client_connected(self) -> bool:
        """Use poll health because aiopvapi has no connection state property."""
        return self._client is not None and self._client_ready and not self._request.websession.closed

    async def _poll_updates(self) -> None:
        """Refresh cached hub data; let the framework watchdog handle recovery."""
        try:
            while True:
                await asyncio.sleep(self.POLL_INTERVAL)
                async with self.radio_operation_lock:
                    await self._update_covers()
                    await self._update_scenes()
                self._register_new_battery_sensors()
                self.push_update()
        except Exception:  # pylint: disable=broad-exception-caught
            _LOG.exception("[%s] Hub refresh failed", self.log_id)
            self._client_ready = False
            self.push_update()

    def _register_new_battery_sensors(self) -> None:
        """Discover battery reporting that first appears after initial connection."""
        if self.driver is None:
            return
        for cover in self._covers:
            if self.get_battery_level(cover.device_id) is None:
                continue
            entity_id = create_entity_id(EntityTypes.SENSOR, self.identifier, f"{cover.device_id}_battery")
            if not self.driver.api.available_entities.contains(entity_id):
                self.driver.add_entity(PowerviewBatterySensor(self.device_config, cover, self))

    async def _update_covers(self) -> None:
        await self.get_covers()
        self._cover_attributes = {}
        for cover_data in self._covers:
            raw_shade = cover_data.raw_shade
            if raw_shade is not None and raw_shade.current_position.primary is not None:
                position = int(raw_shade.current_position.primary)
                state = CoverStates.OPEN if position >= 5 else CoverStates.CLOSED
            else:
                position = 0
                state = CoverStates.UNKNOWN
            self._cover_attributes[cover_data.device_id] = CoverAttributes(STATE=state, POSITION=position)

    async def _update_scenes(self) -> None:
        await self.get_scenes()
        self._button_attributes = {
            scene.scene_id: ButtonAttributes(STATE=ButtonStates.AVAILABLE) for scene in self._scenes
        }

    def get_battery_level(self, shade_id: str) -> int | None:
        """Return the library's percentage only when battery data is present."""
        shade = next((cover.raw_shade for cover in self._covers if cover.device_id == shade_id), None)
        if shade is None or not shade.is_battery_powered() or not shade.has_battery_info():
            return None
        # has_battery_info checks key presence, even when the hub sends null.
        battery_field = SHADE_BATTERY_STATUS if shade.api_version >= 3 else SHADE_BATTERY_STRENGTH
        if shade.raw_data.get(battery_field) is None:
            return None
        try:
            return max(0, min(100, shade.get_battery_strength()))
        except (KeyError, TypeError, ValueError):
            return None

    async def get_covers(self) -> list[PowerviewCoverInfo]:
        """Return the list of cover entities."""
        # The Shades factory returns BaseShade subclasses; aiopvapi declares only ApiResource.
        self._raw_covers = cast(list[BaseShade], await self._cover_entry_point.get_instances())

        self._covers = [
            PowerviewCoverInfo(
                device_id=str(shade.id),
                type=str(getattr(shade, "type", "shade")),
                name=shade.name,
                position=shade.current_position.primary,
                raw_shade=shade,
            )
            for shade in self._raw_covers
        ]
        return self._covers

    async def get_scenes(self) -> list[PowerviewSceneInfo]:
        """Return the list of scene entities."""
        # The Scenes factory returns Scene objects; its inherited annotation is broader.
        self._raw_scenes = cast(list[Scene], await self._scene_entry_point.get_instances())

        self._scenes = [
            PowerviewSceneInfo(scene_id=str(scene.id), name=scene.name, raw_scene=scene) for scene in self._raw_scenes
        ]
        return self._scenes

    async def activate_scene(self, scene_id: str) -> None:
        """Activate a scene."""
        scene_data = next((s for s in self._scenes if s.id == scene_id), None)
        if scene_data is None:
            _LOG.error("[%s] Scene %s not found", self.log_id, scene_id)
            return
        if scene_data.raw_scene is None:
            _LOG.error("[%s] Scene %s has no raw scene object", self.log_id, scene_id)
            return
        try:
            async with self.radio_operation_lock:
                await scene_data.raw_scene.activate()
        except Exception as err:  # pylint: disable=broad-exception-caught
            _LOG.error("[%s] Error activating scene %s: %s", self.log_id, scene_data.name, err)

    async def open_cover(self, cover_id: str, position: int = 0) -> None:
        """Open a cover to a specific position."""
        cover_data = next((c for c in self._covers if c.id == cover_id), None)
        if cover_data is None or cover_data.raw_shade is None:
            _LOG.error("[%s] Cover %s not found", self.log_id, cover_id)
            return

        try:
            if position:
                raw_position = ShadePosition(position)
                async with self.radio_operation_lock:
                    await cover_data.raw_shade.move(raw_position)
                self._cover_attributes[cover_id] = CoverAttributes(
                    STATE=CoverStates.OPEN if position >= 5 else CoverStates.CLOSED,
                    POSITION=position,
                )
            else:
                async with self.radio_operation_lock:
                    await cover_data.raw_shade.open()
                self._cover_attributes[cover_id] = CoverAttributes(
                    STATE=CoverStates.OPEN,
                    POSITION=100,
                )

            self.push_update()

        except Exception as err:  # pylint: disable=broad-exception-caught
            _LOG.error("[%s] Error opening cover %s: %s", self.log_id, cover_id, err)

    async def close_cover(self, cover_id: str) -> None:
        """Close a cover."""
        cover_data = next((c for c in self._covers if c.id == cover_id), None)
        if cover_data is None or cover_data.raw_shade is None:
            _LOG.error("[%s] Cover %s not found", self.log_id, cover_id)
            return

        try:
            async with self.radio_operation_lock:
                await cover_data.raw_shade.close()

            self._cover_attributes[cover_id] = CoverAttributes(
                STATE=CoverStates.CLOSED,
                POSITION=0,
            )
            self.push_update()

        except Exception as err:  # pylint: disable=broad-exception-caught
            _LOG.error("[%s] Error closing cover %s: %s", self.log_id, cover_id, err)

    async def stop_cover(self, cover_id: str) -> None:
        """Stop a cover."""
        cover_data = next((c for c in self._covers if c.id == cover_id), None)
        if cover_data is None or cover_data.raw_shade is None:
            _LOG.error("[%s] Cover %s not found", self.log_id, cover_id)
            return

        try:
            async with self.radio_operation_lock:
                await cover_data.raw_shade.stop()

            # Preserve existing position, just update state
            current_attrs = self._cover_attributes.get(cover_id)
            current_position = current_attrs.POSITION if current_attrs else 0

            self._cover_attributes[cover_id] = CoverAttributes(
                STATE=CoverStates.OPEN,
                POSITION=current_position,
            )
            self.push_update()

        except Exception as err:  # pylint: disable=broad-exception-caught
            _LOG.error("[%s] Error stopping cover %s: %s", self.log_id, cover_id, err)

    async def toggle_cover(self, cover_id: str) -> None:
        """Toggle a cover."""
        cover_data = next((c for c in self._covers if c.id == cover_id), None)
        if cover_data is None or cover_data.raw_shade is None:
            _LOG.error("[%s] Cover %s not found", self.log_id, cover_id)
            return

        raw_shade = cover_data.raw_shade
        current_position = (
            int(raw_shade.current_position.primary)
            if raw_shade.current_position is not None and raw_shade.current_position.primary is not None
            else 0
        )

        try:
            if current_position == 0:
                async with self.radio_operation_lock:
                    await raw_shade.open()
                self._cover_attributes[cover_id] = CoverAttributes(
                    STATE=CoverStates.OPEN,
                    POSITION=100,
                )
            else:
                async with self.radio_operation_lock:
                    await raw_shade.close()
                self._cover_attributes[cover_id] = CoverAttributes(
                    STATE=CoverStates.CLOSED,
                    POSITION=0,
                )

            self.push_update()

        except Exception as err:  # pylint: disable=broad-exception-caught
            _LOG.error("[%s] Error toggling cover %s: %s", self.log_id, cover_id, err)
