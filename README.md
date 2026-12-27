<p align="center">
  <img src="custom_components/energiedaten/logo.png" alt="energiedaten.at" width="128">
</p>

<h1 align="center">energiedaten.at for Home Assistant</h1>

<p align="center">
  Your Austrian smart meter data in the Energy Dashboard,<br>
  imported from <a href="https://energiedaten.at">energiedaten.at</a>.
</p>

<p align="center">
  <a href="https://hacs.xyz"><img src="https://img.shields.io/badge/HACS-Default-41BDF5.svg" alt="HACS Default"></a>
  <img src="https://img.shields.io/badge/status-beta-orange" alt="Beta">
  <a href="https://github.com/energiedaten-at/ha-energiedaten/issues"><img src="https://img.shields.io/github/issues/energiedaten-at/ha-energiedaten" alt="Issues"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/energiedaten-at/ha-energiedaten" alt="License"></a>
</p>

---

> **Beta**: this integration is under active development. It works, but expect rough edges. We welcome [bug reports](https://github.com/energiedaten-at/ha-energiedaten/issues/new?template=bug_report.yml) and [contributions](CONTRIBUTING.md).

## What it does

You see your Austrian smart meter's consumption and feed-in (Einspeisung) in Home Assistant's Energy Dashboard, hour by hour. [energiedaten.at](https://energiedaten.at) receives the readings from your grid operator over EDA, the Austrian energy data exchange, once you have given your consent. This integration imports them into Home Assistant.

## Features

- Hourly statistics in kWh for the Energy Dashboard, plus the latest quarter-hour reading as the sensor state
- Checks for new readings every 6 hours, or when you press **Refresh**
- Recalculates the affected days when the grid operator sends corrected readings
- Imports only the metering points you select during setup
- **Energy community sensors** (opt-in) for the energy you draw from or feed into your energy community
- `energiedaten.reimport` service that fetches your whole history again

## Requirements

| Requirement | Details |
|---|---|
| Home Assistant | **2025.12.0** or newer |
| energiedaten.at account | [Create one at energiedaten.at](https://energiedaten.at). The free Community plan includes 1 metering point. |
| API key | With the `smart-meters:read` and `data:read` permissions ([API quickstart](https://energiedaten.at/docs/api#tag/quickstart)). On the Community plan a key is valid for at most 365 days. |

## Installation

### HACS (recommended)

energiedaten.at is in the HACS default store.

1. Open **HACS** in Home Assistant
2. Search for **energiedaten.at**
3. Open it and click **Download**
4. Restart Home Assistant

This button opens the HACS entry in your Home Assistant:

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=energiedaten-at&repository=ha-energiedaten&category=integration)

### Manual

Copy `custom_components/energiedaten/` into your Home Assistant `config/custom_components/` directory and restart.

## Configuration

1. Go to **Settings → Devices & Services → Add Integration**
2. Search for **energiedaten.at**
3. Enter your **API Key**
4. Select which metering points to import (all connected ones are pre-selected)

### Energy Dashboard setup

Add the sensors to the Energy Dashboard once:

1. Go to **Settings → Dashboards → Energy**
2. Add the consumption **Grid** sensor under **Grid consumption**
3. Add the feed-in **Grid** sensor under **Return to grid**

**Measured** is the metering point's total. Leave it out of the dashboard when you add **Grid**, or the same energy is counted twice.

### Energy community sensors

If your metering point belongs to an energy community (Energiegemeinschaft), you can import the community's share as separate sensors. The option is off by default because metering points outside a community read 0.

1. Go to **Settings → Devices & Services → energiedaten.at → Configure**
2. Turn on **Energy community sensors**

Each metering point gets a **Community share** sensor. On a consumption metering point it is the energy you drew from the community, and on a feed-in metering point the energy you fed into it. **Grid** plus **Community share** equals **Measured**.

To price community energy separately, add **Community share** in the Energy Dashboard as a second source beside **Grid**, under **Grid consumption** or **Return to grid**, and give it the community's price.

Turning the option on re-imports your history once, which fills the community share back to the start of your plan's data retention. Turning it off removes the sensors; their statistics stay in the recorder.

## Entities

### Sensors

You get one sensor per selected metering point and OBIS code:

| OBIS code | Consumption metering point | Feed-in metering point |
|---|---|---|
| `P.01` | Consumption Grid | Feed-in Grid |
| `G.01` | Consumption Measured | Feed-in Measured |
| `G.03` / `X.01` (opt-in) | Consumption Community share | Feed-in Community share |

Home Assistant prefixes the device name, so a metering point labelled Wohnung shows `Wohnung Consumption Grid`.

The state is the latest quarter-hour reading in kWh. It stays until the next daily delivery brings a newer one.

Sensor attributes:

| Attribute | Description |
|---|---|
| `metering_point` | 33-character metering point number (Zählpunktnummer) |
| `energy_direction` | `consumption` or `feed_in` |
| `granularity` | Data resolution (`quarter_hour`) |
| `obis_code` | OBIS code the sensor reads |
| `data_quality` | Quality of the latest reading: `measured`, `estimated` or `unreliable` |
| `last_data_at` | Timestamp of the latest reading |

### Button

**Refresh** fetches new readings from energiedaten.at right away.

### Services

`energiedaten.reimport` resets the sync progress and fetches all historical readings again. It overwrites existing statistics, so nothing is counted twice. Call it from **Developer Tools → Services**.

## How it works

Grid operators deliver readings over EDA once a day, so yesterday's readings arrive today and there is no live data. Every 6 hours the integration asks the energiedaten.at API for new and corrected readings, adds the quarter-hour values up to hourly statistics, and writes them to Home Assistant's long-term statistics with `async_add_external_statistics()`.

The statistic IDs have the format `energiedaten:{metering_point}_{obis_name}`.

## Plans and rate limits

The free Community plan includes 1 metering point, 3 months of data retention and 100 API requests per hour. The [pricing page](https://energiedaten.at/en/pricing) lists the paid plans for more metering points or a longer history.

If the API rejects a request because of the rate limit, the integration logs the failed update and tries again at the next poll.

## Troubleshooting

**No data in Energy Dashboard?**
- The first readings can take up to 24 hours after setup, depending on when your grid operator delivers.
- Check that your metering points have the status "connected" in energiedaten.at.
- Open **Settings → System → Logs** and filter for `custom_components.energiedaten`.

**Upgraded from 0.2.x?**
- v0.3.0 changed statistic IDs from entity-based to external format. After upgrading, go to **Settings → Dashboards → Energy** and re-select your statistics.
- The first sync after the upgrade fetches all available history again.

**Upgraded to 0.4.x from 0.3.x?**
- The team-slug field is gone; the team is now derived from your API key. Existing setups are migrated on first load.

**Want to re-import all data?**
- Call the [`energiedaten.reimport`](#services) service in **Developer Tools → Services**.

**Re-authentication required?**
- Your API key has probably expired or been revoked. Create a new one in energiedaten.at under **Data → API Keys** and enter it when Home Assistant asks for it.

**Something else?**
- [Open a bug report](https://github.com/energiedaten-at/ha-energiedaten/issues/new?template=bug_report.yml)
- Check [existing issues](https://github.com/energiedaten-at/ha-energiedaten/issues) for similar problems

## Contributing

[CONTRIBUTING.md](CONTRIBUTING.md) explains how to report bugs, suggest features and submit pull requests.

## About energiedaten.at

[energiedaten.at](https://energiedaten.at) requests your consent over EDA, receives the readings from your grid operator and makes them available through an API. This integration uses that API.

- **Setup guide:** [Connect Home Assistant](https://energiedaten.at/en/help/integrations/home-assistant)
- **Questions about the platform:** [phillip.fickl@energiedaten.at](mailto:phillip.fickl@energiedaten.at)
- **Integration issues:** [GitHub Issues](https://github.com/energiedaten-at/ha-energiedaten/issues)

## License

[MIT](LICENSE)
