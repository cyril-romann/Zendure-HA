"""Module for the Hyper2000 device integration in Home Assistant."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from custom_components.zendure_ha.device import ZendureLegacy
from custom_components.zendure_ha.sensor import ZendureRestoreSensor, ZendureSensor
from custom_components.zendure_ha.select import ZendureSelect
from custom_components.zendure_ha.button import ZendureButton

_LOGGER = logging.getLogger(__name__)


class Hyper2000(ZendureLegacy):
    def __init__(self, hass: HomeAssistant, deviceId: str, prodName: str, definition: Any) -> None:
        """Initialise Hyper2000."""
        super().__init__(hass, deviceId, prodName, definition["productModel"], definition)
        self.setLimits(-1200, 1200)
        self.maxSolar = -1600
        # Separate command key avoids colliding with the read-only hemsState sensor.
        self.hemsStateControl = ZendureSelect(
            self, "hemsStateControl", {0: "OFF", 1: "ON"}, self.set_hems_state, 1
        )
        # Button used by the night-charge automation.
        self.forceCharge = ZendureButton(self, "force_charge", self.force_charge)
        # Explicit OFF button referenced by the V5 Home Assistant automation.
        # The key must be "power_off" to create button.*_power_off.
        self.powerOffButton = ZendureButton(self, "power_off", self.power_off)

    async def force_charge(self, _button: ZendureButton) -> None:
        """Force une charge à la puissance définie dans Home Assistant."""
        entity = self.hass.states.get("input_number.puissance_charge_par_hyper")
        if entity is None:
            _LOGGER.error("Puissance de charge introuvable dans Home Assistant")
            return

        try:
            power = int(float(entity.state))
        except (ValueError, TypeError):
            _LOGGER.error("Puissance de charge invalide : %s", entity.state)
            return

        power = max(0, min(power, 1200))
        if power == 0:
            _LOGGER.warning("Charge annulée : puissance réglée à 0 W pour %s", self.name)
            await self.power_off()
            return

        _LOGGER.warning("Charge forcée %s => %s W", self.name, power)
        await self.charge(power)

    def entityUpdate(self, key: Any, value: Any) -> bool:
        """Keep the command selector aligned with the reported HEMS state."""
        changed = super().entityUpdate(key, value)
        if key == "hemsState":
            self.hemsStateControl.update_value(value)
        return changed

    async def set_hems_state(self, _select: ZendureSelect, value: int) -> None:
        """Write only hemsState: 0=OFF, 1=ON."""
        if value not in (0, 1):
            _LOGGER.error("Invalid HEMS state for %s: %s", self.name, value)
            return
        if self.mqtt is None:
            _LOGGER.error("Cannot write HEMS state for %s: MQTT is not connected", self.name)
            return
        self._messageid += 1
        _LOGGER.warning("HEMS command %s => %s", self.name, "ON" if value else "OFF")
        self.mqttPublish(self.topic_write, {"properties": {"hemsState": value}})

    async def charge(self, power: int) -> int:
        _LOGGER.info("Power charge %s => %s", self.name, power)
        self.mqttInvoke(
            {
                "arguments": [
                    {
                        "autoModelProgram": 1,
                        "autoModelValue": {
                            "chargingType": 1,
                            "price": 2,
                            "chargingPower": -power,
                            "prices": [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1],
                            "outPower": 0,
                            "freq": 0,
                        },
                        "msgType": 1,
                        "autoModel": 8,
                    }
                ],
                "function": "deviceAutomation",
            }
        )
        return power

    async def discharge(self, power: int) -> int:
        _LOGGER.info("Power discharge %s => %s", self.name, power)
        self.mqttInvoke(
            {
                "arguments": [
                    {
                        "autoModelProgram": 2,
                        "autoModelValue": {
                            "chargingType": 0,
                            "chargingPower": 0,
                            "freq": 0,
                            "outPower": power,
                        },
                        "msgType": 1,
                        "autoModel": 8,
                    }
                ],
                "function": "deviceAutomation",
            }
        )
        return power

    async def power_off(self, _button: ZendureButton | None = None) -> None:
        """Stop the Hyper automation (autoModel=0)."""
        self.mqttInvoke(
            {
                "arguments": [
                    {
                        "autoModelProgram": 0,
                        "autoModelValue": {
                            "chargingType": 0,
                            "chargingPower": 0,
                            "freq": 0,
                            "outPower": 0,
                        },
                        "msgType": 1,
                        "autoModel": 0,
                    }
                ],
                "function": "deviceAutomation",
            }
        )
