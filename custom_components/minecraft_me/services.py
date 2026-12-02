"""Service minecraft_me.craft: Craft-Auftrag an ein ME-System schicken."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN
from .hub import CraftError

ATTR_ENTRY = "config_entry_id"
ATTR_ITEM = "item"
ATTR_AMOUNT = "amount"

CRAFT_SCHEMA = vol.Schema({
    vol.Optional(ATTR_ENTRY): cv.string,
    vol.Required(ATTR_ITEM): cv.string,
    vol.Optional(ATTR_AMOUNT, default=1): vol.All(vol.Coerce(int), vol.Range(min=1, max=1_000_000)),
})


def async_setup_services(hass: HomeAssistant) -> None:
    async def _craft(call: ServiceCall) -> ServiceResponse:
        entries = [e for e in hass.config_entries.async_entries(DOMAIN)
                   if e.state is ConfigEntryState.LOADED]
        wanted = call.data.get(ATTR_ENTRY)
        if wanted:
            entries = [e for e in entries if e.entry_id == wanted]
            if not entries:
                raise ServiceValidationError(f"ME-System {wanted} nicht gefunden oder nicht geladen")
        elif len(entries) != 1:
            raise ServiceValidationError(
                "Mehrere ME-Systeme eingerichtet: bitte config_entry_id angeben"
                if entries else "Kein ME-System eingerichtet")
        hub = entries[0].runtime_data
        try:
            job = hub.async_request_craft(call.data[ATTR_ITEM], call.data[ATTR_AMOUNT])
        except CraftError as err:
            raise HomeAssistantError(str(err)) from err
        return {k: v for k, v in job.items() if not k.startswith("_")}

    hass.services.async_register(DOMAIN, "craft", _craft, schema=CRAFT_SCHEMA,
                                 supports_response=SupportsResponse.OPTIONAL)
