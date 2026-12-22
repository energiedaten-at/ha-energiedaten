"""Energy sensors for energiedaten.at."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Any

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
)
from homeassistant.const import (
    MAJOR_VERSION,
    MINOR_VERSION,
    Platform,
    UnitOfEnergy,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util, slugify

from . import EnergiedatenConfigEntry
from .const import (
    COMMUNITY_SHARE_OBIS_CODES,
    CONF_COMMUNITY_SHARE,
    CONF_OBIS_CODES,
    DOMAIN,
)
from .coordinator import EnergiedatenCoordinator

_LOGGER = logging.getLogger(__name__)

# HA 2026.8 added `via_device_id`; from 2026.9 the identifier-based `via_device`
# is deprecated (removed in 2027.8) and already raises when core re-adds the
# entity, e.g. after an entity ID rename. Drop the fallback once the minimum
# supported HA version reaches 2026.8.
_HAS_VIA_DEVICE_ID = (MAJOR_VERSION, MINOR_VERSION) >= (2026, 8)

# Human-readable labels for OBIS code suffixes
OBIS_LABELS: dict[str, str] = {
    "G.01": "Measured",
    "G.01T": "Measured (EC)",
    "G.02": "EC Generation Share",
    "G.03": "Community share",
    "G.03R": "Self-coverage Renewable",
    "P.01": "Grid",
    "P.01T": "Grid (EC)",
    "X.01": "Community share",
}


# The API sends data quality as an integer "for bandwidth efficiency"
# (docs/technical/API.md). Grid operators revise readings upward over time:
# a quarter-hour first arrives estimated (L2) and is later replaced by a
# measured (L1) value, sometimes up to 60 days later.
QUALITY_LABELS: dict[int, str] = {
    1: "measured",
    2: "estimated",
    3: "unreliable",
}


def _obis_suffix(obis_code: str) -> str:
    """Extract the suffix from an OBIS code like '1-1:2.9.0 G.01' → 'G.01'."""
    return obis_code.rsplit(" ", 1)[-1] if " " in obis_code else obis_code


def _quality_label(raw: Any) -> Any:
    """Map a quality code to its label, leaving anything unrecognised alone.

    An unknown code is passed through rather than flattened to "unknown", so a
    quality level added upstream stays visible instead of silently looking like
    missing data.
    """
    return QUALITY_LABELS.get(raw, raw) if isinstance(raw, int) else raw


def _async_remove_stale_bare_sensor(
    hass: HomeAssistant, entry: EnergiedatenConfigEntry, meter_uuid: str
) -> None:
    """Drop the unqualified sensor left behind before OBIS codes were recorded.

    Earlier versions built the sensor set from whatever the last poll returned,
    so restarting while the change feed was empty registered a sensor with no
    OBIS code. It can never match a reading, so it sits at `unavailable`
    forever — remove it now that the meter's real codes are known.
    """
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        Platform.SENSOR, DOMAIN, f"{entry.entry_id}_{meter_uuid}"
    )
    if entity_id:
        _LOGGER.debug("Removing stale OBIS-less sensor %s", entity_id)
        registry.async_remove(entity_id)


def _async_remove_community_share_sensors(
    hass: HomeAssistant, entry: EnergiedatenConfigEntry, meter_uuid: str
) -> None:
    """Drop a meter's community-share sensors after the option is switched off.

    Left in the registry they would sit at `unavailable` with nothing to
    update them. Their statistics stay in the recorder, so switching the
    option back on picks the history up again.
    """
    registry = er.async_get(hass)
    for obis_code in COMMUNITY_SHARE_OBIS_CODES:
        suffix = slugify(_obis_suffix(obis_code))
        entity_id = registry.async_get_entity_id(
            Platform.SENSOR, DOMAIN, f"{entry.entry_id}_{meter_uuid}_{suffix}"
        )
        if entity_id:
            _LOGGER.debug("Removing community-share sensor %s", entity_id)
            registry.async_remove(entity_id)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EnergiedatenConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up sensor entities from a config entry.

    Creates one sensor per (meter, obis_code) combination the integration has
    ever seen, not just the combinations present in the latest fetch.
    """
    coordinator = entry.runtime_data.coordinator
    known_codes: dict[str, list[str]] = entry.data.get(CONF_OBIS_CODES, {})
    community_share = entry.options.get(CONF_COMMUNITY_SHARE, False)
    sensors: list[EnergiedatenSensor] = []

    for meter in entry.data["meters"]:
        uuid = meter["uuid"]
        readings = (coordinator.data or {}).get(uuid, [])

        # Codes recorded from every poll so far, union whatever this one holds.
        # Reading only the current poll would drop every sensor on a restart
        # that lands when the change feed has nothing new to report.
        obis_codes = sorted(
            set(known_codes.get(uuid, []))
            | {r["obis_code"] for r in readings if r.get("obis_code")}
        )
        if not community_share:
            # Recorded while the option was on; kept so re-enabling restores them.
            obis_codes = [
                c for c in obis_codes if c not in COMMUNITY_SHARE_OBIS_CODES
            ]
            _async_remove_community_share_sensors(hass, entry, uuid)

        if obis_codes:
            _async_remove_stale_bare_sensor(hass, entry, uuid)
            for obis_code in obis_codes:
                sensors.append(
                    EnergiedatenSensor(coordinator, entry, meter, obis_code)
                )
        else:
            # Meter reports no OBIS code, or has never returned data at all
            sensors.append(
                EnergiedatenSensor(coordinator, entry, meter, None)
            )

    async_add_entities(sensors)


def _parse_end(value: str) -> datetime:
    return dt_util.parse_datetime(value) or datetime.min.replace(tzinfo=timezone.utc)


def _reading_end(reading: dict[str, Any]) -> datetime:
    return _parse_end(reading.get("timestamp_end") or "")


class EnergiedatenSensor(
    CoordinatorEntity[EnergiedatenCoordinator],
    RestoreSensor,
):
    """Energy sensor for a single meter/Zählpunkt + OBIS code."""

    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    # No state_class — statistics are external, not derived from state changes

    def __init__(
        self,
        coordinator: EnergiedatenCoordinator,
        entry: EnergiedatenConfigEntry,
        meter: dict[str, Any],
        obis_code: str | None,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._meter = meter
        self._meter_uuid: str = meter["uuid"]
        self._obis_code: str | None = obis_code

        direction = meter["energy_direction"]
        label = meter.get("label") or meter["metering_point"][-6:]
        direction_label = "Consumption" if direction == "consumption" else "Feed-in"

        if obis_code:
            suffix = _obis_suffix(obis_code)
            obis_label = OBIS_LABELS.get(suffix, suffix)
            self._attr_name = f"{direction_label} {obis_label}"
            self._attr_unique_id = (
                f"{entry.entry_id}_{self._meter_uuid}_{slugify(suffix)}"
            )
        else:
            self._attr_name = direction_label
            self._attr_unique_id = f"{entry.entry_id}_{self._meter_uuid}"

        # Passed to the constructor, not set by key afterwards: DeviceInfo is a
        # dataclass since HA 2026.12 and setting its fields by key is deprecated
        # (stops working in 2027.12).
        parent: dict[str, Any] = (
            {"via_device_id": entry.runtime_data.account_device_id}
            if _HAS_VIA_DEVICE_ID
            else {"via_device": (DOMAIN, entry.entry_id)}
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._meter_uuid)},
            name=label,
            manufacturer="energiedaten.at",
            model="Smart Meter",
            configuration_url="https://energiedaten.at",
            **parent,
        )
        self._attr_extra_state_attributes: dict[str, Any] = {
            "metering_point": meter["metering_point"],
            "energy_direction": direction,
            "granularity": "quarter_hour",
        }
        if obis_code:
            self._attr_extra_state_attributes["obis_code"] = obis_code
        # The latest reading seen. Data arrives once a day, so most polls and
        # every restart return nothing new; the sensor keeps this value until
        # a newer reading replaces it.
        self._last_value: float | None = None

    async def async_added_to_hass(self) -> None:
        """Restore the last reading from before a restart."""
        await super().async_added_to_hass()
        if (data := await self.async_get_last_sensor_data()) is None:
            return
        self._last_value = data.native_value
        if (state := await self.async_get_last_state()) is not None:
            for key in ("data_quality", "last_data_at"):
                if key in state.attributes:
                    self._attr_extra_state_attributes[key] = state.attributes[key]

    @property
    def native_value(self) -> float | None:
        """Return the latest reading value, kept across empty polls."""
        all_readings = (self.coordinator.data or {}).get(self._meter_uuid, [])
        if self._obis_code:
            readings = [
                r for r in all_readings if r.get("obis_code") == self._obis_code
            ]
        else:
            readings = all_readings

        # A cursor poll returns readings in revision order, so a late
        # correction to an old day can come last. Take the newest by time, and
        # never let it replace a newer reading the sensor already holds.
        latest = max(readings, key=_reading_end, default=None)
        held = self._attr_extra_state_attributes.get("last_data_at")
        if latest is not None and (
            held is None or _reading_end(latest) >= _parse_end(held)
        ):
            self._attr_extra_state_attributes["data_quality"] = _quality_label(
                latest.get("quality", "unknown")
            )
            self._attr_extra_state_attributes["last_data_at"] = latest.get(
                "timestamp_end"
            )
            self._last_value = float(latest["value"])

        return self._last_value
