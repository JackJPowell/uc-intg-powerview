"""
This module implements the Powerview constants for the Remote Two/3 integration driver.
"""

from dataclasses import dataclass

from aiopvapi.resources.scene import Scene
from aiopvapi.resources.shade import BaseShade


@dataclass
class PowerviewConfig:
    """Powerview device configuration."""

    identifier: str
    """Unique identifier of the device. (MAC Address)"""
    address: str
    """IP Address of device."""
    name: str
    """Name of the device."""
    model: str | None
    """Model name of the device."""


@dataclass
class PowerviewCoverInfo:
    device_id: str
    type: str
    name: str
    id: str | None = None  # Alias for device_id for consistency
    position: int | float | None = 0  # Position of the shade (0-100)
    raw_shade: BaseShade | None = None  # Store the raw BaseShade object for API operations

    def __post_init__(self) -> None:
        """Ensure id is set to device_id if not provided."""
        if self.id is None:
            self.id = self.device_id


@dataclass
class PowerviewSceneInfo:
    scene_id: str
    name: str
    id: str | None = None  # Alias for scene_id for consistency
    raw_scene: Scene | None = None  # Store the raw Scene object for API operations

    def __post_init__(self) -> None:
        """Ensure id is set to scene_id if not provided."""
        if self.id is None:
            self.id = self.scene_id
