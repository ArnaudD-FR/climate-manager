"""ConfigManager: one writer, whole changes only."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.climate_manager.config_manager import (
    ConfigInvalid,
    ConfigManager,
)


def _data(save=None) -> SimpleNamespace:
    return SimpleNamespace(
        runtime_config={"zones": {}, "rooms": {}, "a": 0, "b": 0},
        store=SimpleNamespace(async_save=save or AsyncMock()),
        coordinator=MagicMock(),
    )


def _set(key, value):
    return lambda config: config.__setitem__(key, value)


async def test_saved_change_replaces_the_config_and_notifies():
    data = _data()
    before = data.runtime_config

    await ConfigManager(data)._write(_set("a", 1))

    assert data.runtime_config["a"] == 1
    assert before["a"] == 0
    data.store.async_save.assert_awaited_once_with(data.runtime_config)
    data.coordinator.config_changed.assert_called_once_with(
        evaluate=True, zone_mode=None, person_mode=None
    )


async def test_failed_save_changes_nothing():
    """Readers never see the change, during the save or after it."""
    data = _data()
    seen = []

    async def _fail(_config):
        seen.append(data.runtime_config["a"])
        raise OSError("disk full")

    data.store.async_save = _fail

    with pytest.raises(OSError):
        await ConfigManager(data)._write(_set("a", 1))

    assert seen == [0]
    assert data.runtime_config["a"] == 0
    data.coordinator.config_changed.assert_not_called()


async def test_inconsistent_zone_is_refused():
    data = _data()

    with pytest.raises(ConfigInvalid, match="unknown zone_id 'nope'"):
        await ConfigManager(data)._write(
            _set("rooms", {"kitchen": {"zone_id": "nope"}})
        )

    assert data.runtime_config["rooms"] == {}
    data.store.async_save.assert_not_awaited()


async def test_simultaneous_changes_are_both_kept():
    async def _slow(_config):
        await asyncio.sleep(0.01)

    data = _data(_slow)
    manager = ConfigManager(data)

    await asyncio.gather(
        manager._write(_set("a", 1)), manager._write(_set("b", 2))
    )

    assert (data.runtime_config["a"], data.runtime_config["b"]) == (1, 2)
