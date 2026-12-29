# SPDX-License-Identifier: MIT
"""The only writer of the integration's configuration.

Every change is a transaction on a copy of the configuration: it replaces
the configuration in use only once it is valid and saved, so a refused or
failed change leaves nothing to undo. Readers use
ClimateManagerData.runtime_config directly.
"""

import asyncio
import copy
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from .storage import validate_zone_assignment

if TYPE_CHECKING:
    from . import ClimateManagerData


class ConfigNotFound(Exception):
    """The change names something that does not exist."""


class ConfigInvalid(Exception):
    """The change is refused: the configuration would be inconsistent."""


class ConfigManager:
    """Applies the changes to the configuration, one at a time."""

    def __init__(self, data: "ClimateManagerData") -> None:
        """Write data.runtime_config through data.store."""
        self._data = data
        self._lock = asyncio.Lock()

    async def _write(
        self,
        change: Callable[[dict], Any],
        *,
        evaluate: bool = True,
        zone_mode: tuple[str, str] | None = None,
        person_mode: tuple[str, str] | None = None,
    ) -> Any:
        """Apply change to a copy, save it, put it in use and notify.

        Returns what change returns. change raises ConfigNotFound or
        ConfigInvalid to refuse.
        """
        async with self._lock:
            config = copy.deepcopy(self._data.runtime_config)
            result = change(config)
            try:
                validate_zone_assignment(config)
            except ValueError as err:
                raise ConfigInvalid(str(err)) from err
            await self._data.store.async_save(config)
            self._data.runtime_config = config
            coordinator = self._data.coordinator
            if coordinator is not None:
                coordinator.config_changed(
                    evaluate=evaluate,
                    zone_mode=zone_mode,
                    person_mode=person_mode,
                )
            return result
