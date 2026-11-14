"""Config flow: one step, no field."""

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType

from custom_components.climate_manager.const import DOMAIN


async def test_user_step_shows_a_form_then_creates_the_entry(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input={}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Climate Manager"
    assert result["data"] == {}
