# Tado X: technical choices

Climate Manager drives any `climate` entity. Tado X is the one model with
dedicated support, for one reason: **over Matter, Tado X valves do not expose
everything.** Their heating state and temperature offset are missing, and only
the Tado cloud provides them. This page says which path is used for what.

## Expected integration

The cloud side is [exabird/ha-tado-x](https://github.com/exabird/ha-tado-x)
(domain `tado_x`), version 1.8.11 or later, added to HACS as a custom
repository. The official Home Assistant `tado` integration is for the earlier
Tado generations and is not supported here: its valves get no offset alignment
and no automatic pairing.

The local side is Home Assistant's own Matter integration.

## Two paths to the same valve

| Path   | Integration      | Entities                           | Offers                                                  | Limits                           |
| ------ | ---------------- | ---------------------------------- | ------------------------------------------------------- | -------------------------------- |
| Cloud  | `tado_x` (below) | One `climate` entity per Tado room | Heating state, temperature offset, open window, battery | Polled, within a daily API quota |
| Matter | `matter` (in HA) | One `climate` entity per valve     | Local setpoints, temperature readings in under a minute | No heating state, no offset      |

Matter would be the natural choice: local and fast. Because it leaves out the
heating state and the offset, Climate Manager combines both: **commands go
local, and what Matter does not expose goes through the cloud.**

## Setpoints go over Matter

A cloud room entity paired with the Matter entities of its valves (room card) is
replaced by them: setpoints are sent to each valve locally. They then cost no
API call and keep working without the Tado cloud.

Pairing is automatic when it can be proven: a Matter device carries the valve's
serial number, which `tado_x` also knows. Other pairings are made by dragging a
Matter entity onto the cloud one.

## Heating state comes from the cloud

The boiler must know whether a valve is asking for heat. Over Matter, Tado X
valves expose neither the thermostat's running state nor its heating demand
(observed in October 2026, Matter software 1.4.289), so the Matter entity has no
`hvac_action`. In a Home Assistant history graph, its coloured fill only means
that the valve is in `heat` mode.

The cloud entity reports `hvac_action: heating` while its heating power is above
0 %, and that is what the boiler demand uses:

- The standard `hvac_action` attribute is read, not the Tado `heating_power`
  sensor, so that the rule works for any brand.
- A report is used while it is less than 20 minutes old. **Poll `tado_x` more
  often than that**, or the demand falls back, between polls, to the
  [0.5 °C rule](../README.md#rooms-and-zones) on the room temperature.
- Without a valve report at all, the same rule applies: the boiler still works
  with Matter alone.

## The API quota

Tado limits the number of cloud calls per day. Each poll costs 3 calls: at a
10-minute interval that is 432 calls a day, which leaves room for offset writes
on a 1000-call quota. One offset write costs up to 4 calls: the write itself,
then 3 reads to refresh the data.

Those reads can be avoided with
[pull request #52](https://github.com/exabird/ha-tado-x/pull/52) of `ha-tado-x`:
it updates the offset in place after a write, which then costs 1 call, and
reports a failed write as an error. As of 28 December 2026 it is **still open**:
not merged, and in no release (the latest is 1.8.11). It also carries other
changes.

This is why setpoints are not sent through the cloud, and why an offset is
written at most once every 30 minutes per valve, failed attempts included.

## Sensor alignment uses the cloud offset

A radiator valve reads the temperature next to the radiator. Its offset can only
be set through the cloud, per physical valve (`tado_x.set_temperature_offset`,
one decimal):

- Each valve is compared with its own Matter entity, whose readings are local
  and frequent, else with the zone's first paired Matter entity, else with the
  cloud readings.
- The offset is read back from the valve's `temperature_offset` sensor. Tado
  reports a write only at the next poll, so Climate Manager remembers what it
  wrote and when.
- A valve without a known device is not aligned: the service only takes one.

The rules deciding when a gap is real are not specific to Tado: see _Sensor
alignment_ in [Architecture](architecture.md), and the comments of
`alignment.py` for the detail.

## Not used

`tado_x` also reports the heating power in percent and open windows. Climate
Manager uses neither today.
