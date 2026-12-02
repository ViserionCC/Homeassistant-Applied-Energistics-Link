"""Einrichtung über die Oberfläche."""

from __future__ import annotations

import re
from typing import Any

import voluptuous as vol

from homeassistant.components import webhook
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_NAME, CONF_WEBHOOK_ID
from homeassistant.core import callback

from .const import CONF_DASHBOARD, CONF_PREFIX, DOMAIN, LEGACY_PREFIX, RESERVED_PREFIXES

PREFIX_RE = re.compile(r"[a-z][a-z0-9_]{0,29}")
WEBHOOK_RE = re.compile(r"[A-Za-z0-9_-]{8,}")


def _clashes(prefix: str, used: set[str]) -> bool:
    """True, wenn sich die Entity-IDs mit einem anderen Eintrag überschneiden würden."""
    if prefix in RESERVED_PREFIXES or any(prefix.startswith(r + "_") for r in RESERVED_PREFIXES):
        return True
    return any(prefix == u or prefix.startswith(u + "_") or u.startswith(prefix + "_") for u in used)


class MinecraftMeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Name, Präfix der Entity-IDs und Webhook-ID (muss zum Lua-Script passen)."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return MinecraftMeOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        used = {e.data.get(CONF_PREFIX, LEGACY_PREFIX) for e in self._async_current_entries()}

        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            prefix = user_input[CONF_PREFIX].strip().lower()
            webhook_id = user_input[CONF_WEBHOOK_ID].strip()
            if not name:
                errors[CONF_NAME] = "invalid_name"
            elif not PREFIX_RE.fullmatch(prefix):
                errors[CONF_PREFIX] = "invalid_prefix"
            elif _clashes(prefix, used):
                errors[CONF_PREFIX] = "prefix_taken"
            elif not WEBHOOK_RE.fullmatch(webhook_id):
                errors[CONF_WEBHOOK_ID] = "invalid_id"
            else:
                await self.async_set_unique_id(webhook_id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=name, data={CONF_WEBHOOK_ID: webhook_id, CONF_PREFIX: prefix}
                )

        # Vorschläge: erster Eintrag "me", danach me2, me3, ...
        if not _clashes(LEGACY_PREFIX, used):
            prefix, name = LEGACY_PREFIX, "Minecraft ME"
        else:
            n = 2
            while _clashes(f"me{n}", used):
                n += 1
            prefix, name = f"me{n}", f"Minecraft ME {n}"
        defaults = {
            CONF_NAME: name,
            CONF_PREFIX: prefix,
            # Zufällige ID, damit niemand eine bekannte ID errät
            CONF_WEBHOOK_ID: f"minecraft_me_{webhook.async_generate_id()}",
            **(user_input or {}),
        }
        schema = vol.Schema({
            vol.Required(CONF_NAME, default=defaults[CONF_NAME]): str,
            vol.Required(CONF_PREFIX, default=defaults[CONF_PREFIX]): str,
            vol.Required(CONF_WEBHOOK_ID, default=defaults[CONF_WEBHOOK_ID]): str,
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)


class MinecraftMeOptionsFlow(OptionsFlow):
    """Dashboard ein-/ausschalten."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = self.config_entry.options.get(CONF_DASHBOARD, True)
        schema = vol.Schema({vol.Required(CONF_DASHBOARD, default=current): bool})
        return self.async_show_form(step_id="init", data_schema=schema)
