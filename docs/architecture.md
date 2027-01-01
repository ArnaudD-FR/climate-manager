# Climate Manager — Architecture

> A high-level map of the integration. The reasons behind a threshold or a
> special case are in the comments next to the code. Refresh this page before
> completing every milestone.

## Overview

Climate Manager is a Home Assistant custom integration in two layers:

- a **Python backend** (`custom_components/climate_manager/`): control logic,
  persistence, schedules and a WebSocket API;
- a **panel** (`frontend/`): a Lit 3 / TypeScript application built into a
  single `www/panel.js`.

The two talk only over Home Assistant's WebSocket API. There are no REST
endpoints.

In the C4 diagrams, blue is the system, grey an external system, purple a
container and light blue with two tabs a component.

The first diagram shows what Climate Manager exchanges with its surroundings:

- **Household member:** configures the heating.
- **Climate Manager:** decides what each room and the boiler do.
- **Home Assistant:** gives it the thermostats, boiler, calendars and persons as
  entities, and receives its commands and entities.
- **Vendor clouds:** reached only through the vendor's own integration.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="diagrams/dark/context.png">
  <img src="diagrams/light/context.png"
       alt="C4 system context of Climate Manager">
</picture>

The second one opens up Climate Manager into its parts:

- **Panel:** the sidebar page, running in the browser.
- **Integration:** the Python backend, running inside Home Assistant.
- **Stores:** the files that keep the data across restarts.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="diagrams/dark/containers.png">
  <img src="diagrams/light/containers.png"
       alt="C4 containers: panel, integration and stores">
</picture>

The C4 diagrams come from [`likec4/model.c4`](likec4/model.c4); `make diagrams`
exports them.

## Backend

The diagram below shows the components of the integration and who uses whom. The
table that follows gives the modules and role behind each of them.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="diagrams/dark/components.png">
  <img src="diagrams/light/components.png"
       alt="C4 components of the integration">
</picture>

| Module                           | Role                                                         |
| -------------------------------- | ------------------------------------------------------------ |
| `__init__.py`                    | Setup and unload, scheduler, listeners, panel                |
| `sidebar_icon.js`                | The one-colour icon of the sidebar, loaded by Home Assistant |
| `coordinator.py`                 | Builds the domain objects and runs each evaluation           |
| `config_manager.py`              | The only writer of the configuration                         |
| `eval_context.py`                | What one evaluation shares: time, caches                     |
| `zone.py`, `room.py`, `trv.py`   | Zones, rooms and their valves                                |
| `person.py`, `calendars.py`      | Presence modes and named calendars                           |
| `schedule.py`                    | Pure schedule and presence rules, no Home Assistant          |
| `preheat.py`                     | Learned heating rate and its store                           |
| `boiler.py`                      | Boiler demand and switching                                  |
| `alignment.py`                   | Keeps valve offsets aligned with the room sensors            |
| `vendors/`                       | Everything specific to a brand                               |
| `discovery.py`                   | Rooms, valves, persons and sensors from registries           |
| `storage.py`, `const.py`         | Configuration, its defaults and migrations                   |
| `websocket.py`                   | Commands used by the panel                                   |
| `entity.py` and platform modules | `select`, `sensor` and `binary_sensor` entities              |
| `config_flow.py`                 | Initial setup                                                |

Runtime state lives on `entry.runtime_data`, never in `hass.data`.

### Domain model

The coordinator turns the configuration into objects: **Zone** (one mode and one
weekly program), **Room** (its valves and assigned persons), **TRV** and
**Person** (one presence mode). The objects are rebuilt only when the
configuration or the discovered rooms change, and keep their running state
across a rebuild.

### Evaluation cycle

An evaluation runs at startup, every minute, after a change from the panel and
when a valve comes back online. Only one runs at a time.

The diagram below shows one evaluation, step by step:

- **Trigger:** what starts it.
- **Coordinator:** runs the steps, including those of the boiler and the sensor
  alignment.
- **Domain model:** zones, rooms, valves and persons.
- **Home Assistant:** gives the states and receives the commands.
- **Panel:** receives the new status.

```mermaid
sequenceDiagram
  participant T as Trigger
  participant C as Coordinator
  participant D as Domain model
  participant H as Home Assistant
  participant P as Panel
  T->>C: evaluate
  C->>C: drop ended periods
  C->>C: rebuild objects if needed
  C->>D: who is present?
  D->>H: person states, calendar events
  C->>D: evaluate each zone
  D->>H: setpoints to the valves, all at once
  C->>D: start, hold or end pre-heats
  D->>H: setpoints of the pre-heats
  C->>H: switch the boiler
  C->>H: align the valve offsets
  C-->>P: status
  C-->>H: entity states
```

An evaluation works on a single version of the configuration, taken before its
first step. A change saved while it runs is applied by the evaluation that
follows.

### A change from the panel

The diagram below follows a change made in the panel. The WebSocket API receives
it, ConfigManager applies and saves it in the storage, then notifies the
coordinator. The panel gets its answer without waiting for the evaluation. A
refused change saves nothing and returns an error.

```mermaid
sequenceDiagram
  participant P as Panel
  participant W as WebSocket API
  participant M as ConfigManager
  participant S as Storage
  participant C as Coordinator
  P->>W: climate_manager/set_…
  W->>M: change
  M->>S: save a modified copy
  M->>M: put it in use
  M->>C: notify
  M-->>W: done
  W-->>P: result
  C->>C: evaluate, in the background
  C-->>P: status, to subscribers
```

### Behaviour

**Presence and absence periods.** Dated overrides of the presence modes, for
some persons or for everyone. A period for everyone also applies to Time program
zones, and an absence can set them back to Reduced or Frost protection. Two
periods of a same person cannot overlap.

**Sending setpoints.** A valve is commanded only when its setpoint changes. A
setpoint changed outside Climate Manager is left alone until the next period. A
valve that comes back online gets its setpoint at once. A valve that does not
answer times out without delaying the others.

The diagram below follows one valve. It is always in one of three states:

- **Not sent yet:** at startup, or when it comes back online. The next setpoint
  is sent whatever the valve reports.
- **Following:** it follows the program. A command is sent only when the
  setpoint or the period changes.
- **Held by a manual change:** its setpoint was changed elsewhere (on the valve
  or in another app). Nothing is sent to it, even if the setting is changed in
  Climate Manager, until the next period, until its zone is turned off, or until
  the valve is set back to the setpoint that was sent.

```mermaid
stateDiagram-v2
  state "Not sent yet" as New
  state "Following" as Follow
  state "Held by a manual change" as Held
  [*] --> New
  New --> Follow: setpoint sent
  Follow --> Follow: new period or setpoint, sent
  Follow --> Held: changed outside Climate Manager
  Held --> Follow: next period
  Held --> Follow: set back to the sent setpoint
  Held --> Follow: zone turned off
  Follow --> New: valve back online
  Held --> New: valve back online
```

**Boiler.** It heats while at least one room with a working valve needs heat:

- its period is Normal, Comfort or Pre-heat;
- or one of its valves recently reported that it is heating;
- or, without a recent report, it is too cold for its setpoint.

It is switched only when the demand changes, and the minimum on and off times
are respected.

**Pre-heat.** Each room learns how long it takes to warm by one degree, and
starts early enough to be warm at the next occupied period or arrival. The valve
is opened wide, then released before the target so that the radiator's residual
heat finishes the rise; how early is learned too. After an absence of everyone,
rooms may start much earlier. A restart resumes a running pre-heat.

The diagram below follows one room through one pre-heat run. The **occupied
time** is when the room must be warm: the next expected arrival, or the next
time the program raises the setpoint. Its states are:

- **No pre-heat:** the room follows its program.
- **Heating, valve wide open:** the start of a run, to warm up as fast as
  possible.
- **Heating at the setpoint:** the valve is released shortly before the target,
  and the radiator's residual heat helps to finish.
- **Warm, holding:** the target is reached before the occupied time, and kept
  until then.
- **Late, still timing:** the occupied time came before the room was warm. The
  program takes over, and the run is still timed to learn from it.

```mermaid
stateDiagram-v2
  state "No pre-heat" as Idle
  state "Heating, valve wide open" as Boost
  state "Heating at the setpoint" as Plain
  state "Warm, holding" as Warm
  state "Late, still timing" as Late
  [*] --> Idle
  Idle --> Boost: time to start
  Idle --> Plain: start, already close to the target
  Boost --> Plain: close to the target
  Boost --> Warm: target reached
  Plain --> Warm: target reached
  Boost --> Late: occupied time, room not warm yet
  Plain --> Late: occupied time, room not warm yet
  Warm --> Idle: occupied time, the program takes over
  Late --> Idle: target reached, or timing abandoned
  Boost --> Idle: cancelled
  Plain --> Idle: cancelled
  Warm --> Idle: cancelled
```

The ways a run ends:

- **Occupied time, the program takes over:** the normal end. The room was warm
  in time.
- **Target reached** (from Late): the room warmed up after the occupied time.
  The real duration is recorded, so the next run can start earlier.
- **Timing abandoned:** the program lowers the setpoint below the target, or the
  run lasts more than twice the longest lead allowed.
- **Cancelled:** the run no longer has a reason. No arrival or setpoint rise is
  expected any more, it moved too far away, or the program already asks for that
  temperature. Turning pre-heat or the zone off ends any run, late ones
  included.

**Sensor alignment.** The offset of each valve is corrected so that it reads
like the room sensor. It compares averages over a long window, only in settled
conditions (no pre-heat, no shut or saturated valve, no outage), and writes
rarely, within cloud API quotas.

**Calendars.** Each person has named calendars. If a calendar cannot be read,
the events read earlier that day are kept.

## Storage

All persistent data uses Home Assistant's `Store` helper.

| Store                       | Content                                        |
| --------------------------- | ---------------------------------------------- |
| `climate_manager`           | Configuration: zones, rooms, persons, settings |
| `climate_manager_preheat`   | Learned heating samples and running pre-heats  |
| `climate_manager_alignment` | Offsets last written                           |

The configuration is sparse: absent keys fall back to the defaults. Older
layouts are migrated on load. A room without a zone belongs to the Default Zone.
Its file is flushed to disk before it replaces the previous one, so that a power
cut leaves one or the other.

## Vendors

The core drives standard `climate` entities and never names a brand. What a
brand needs lives in `vendors/`:

- a **valve vendor** (`TRVVendor`) can declare which offsets to align, read and
  write them, say how late a write may be reported, and suggest Matter pairings;
- a **boiler vendor** (`BoilerVendor`) can report temperatures and the heating
  curve, recorded with the pre-heat samples.

Every method has a neutral default, so an unknown brand still receives
setpoints. To support one, subclass the vendor, register it in `vendors/` and
test it on its own. Current vendors are Tado X and ViCare; see
[Tado X: technical choices](tado-x.md).

## WebSocket API

Commands are prefixed `climate_manager/`. A command that changes something
updates the configuration, saves it, answers, then triggers an evaluation.

| Category  | Commands                                                                                                                             |
| --------- | ------------------------------------------------------------------------------------------------------------------------------------ |
| Read      | `get_status`, `get_config`, `get_alignment_status`                                                                                   |
| Global    | `set_period_temperatures`, `set_time_program`, `reset_period_temperatures`                                                           |
| Zone      | `create_zone`, `rename_zone`, `set_zone_mode`, `set_zone_preheat`, `delete_zone`, `set_zone_time_program`, `reset_zone_time_program` |
| Room      | `set_room_config`                                                                                                                    |
| Person    | `set_person_config`                                                                                                                  |
| Presence  | `set_presence_period`, `delete_presence_period`                                                                                      |
| Pre-heat  | `set_preheat_return`                                                                                                                 |
| Boiler    | `set_boiler_config`                                                                                                                  |
| Alignment | `set_alignment_config`                                                                                                               |
| Matter    | `set_matter_mapping`, `suggest_matter_mappings`                                                                                      |
| Push      | `subscribe_status`                                                                                                                   |

## Entities

Entities let Home Assistant record the history and use it in automations.

| Entity                                                    | State                    |
| --------------------------------------------------------- | ------------------------ |
| `select.climate_manager_zone_<zone>_mode`                 | Zone mode, can be set    |
| `sensor.climate_manager_zone_<zone>_period`               | Scheduled period         |
| `sensor.climate_manager_room_<area>_period`               | Period applied to a room |
| `sensor.climate_manager_room_<area>_preheat_rate`         | Learned heating rate     |
| `sensor.climate_manager_room_<area>_preheat_anticipation` | Learned release lead     |
| `binary_sensor.climate_manager_boiler_demand`             | A room needs heat        |

Each zone and room is a device, as is the boiler. The entity ids carry the
integration and the kind, so they cannot collide. The panel takes entity ids
from the status, so a renamed entity is still found.

## Panel

`main.ts` holds the root element, the navigation and the toasts. `components/`
has one tab or card per file, `ws-client.ts` the typed commands and `types.ts`
the message shapes. Logic without a DOM sits in small modules with their own
tests.

The panel is registered with `panel_custom` and serves its bundle from `www/`.
Lit is bundled, independent of Home Assistant's own copy.

### Navigation

The URL is the navigation state, so Back, Forward, reload and links work.

| Path under `/climate_manager`      | View                       |
| ---------------------------------- | -------------------------- |
| none                               | Overview                   |
| `/rooms`, `/rooms/<area_id>`       | Rooms, one card expanded   |
| `/persons`, `/persons/<person_id>` | Persons, one card expanded |
| `/zone/default`, `/zone/<zone_id>` | Zone tab                   |

### HA components

Whenever Home Assistant ships a component for a control, the panel uses it, with
no native fallback, so it follows the user's profile and theme:

| Control                    | HA component                                                         |
| -------------------------- | -------------------------------------------------------------------- |
| Panel tabs, even/odd weeks | `ha-tab-group` + `ha-tab-group-tab`                                  |
| Dropdowns, entity choice   | `ha-selector` (`select` dropdown, `entity`)                          |
| Numbers                    | `ha-selector` `number` box, committed on blur / Enter                |
| Toggles                    | `ha-switch`                                                          |
| Dates and times            | `ha-date-input`, `ha-time-input`                                     |
| Text (names)               | `ha-input`                                                           |
| Windows (calendar)         | `ha-dialog` + `ha-dialog-footer`                                     |
| Add a room / a person      | `ha-area-picker`, `ha-entity-picker` (add button)                    |
| Rooms, persons, TRV chips  | `ha-input-chip`, `ha-filter-chip`, `ha-assist-chip` in `ha-chip-set` |
| Buttons                    | `ha-button`, `ha-icon-button`                                        |
| Save feedback              | HA's toast (`hass-notification` event)                               |
| Notices                    | `ha-alert`                                                           |

The time bar and the status badges are custom, having no Home Assistant
equivalent. Home Assistant loads most components only on demand:
`ha-elements.ts` loads them once before the panel renders, and reports those
still missing.

### Screenshots

`docs/test-harness.html` and `docs/use-cases/_harness.html` render the panel
with stubs of the Home Assistant components (`docs/ha-stubs.js`).
`docs/screenshot.js` captures them in the light and dark themes.

## Logs

State changes are logged once, at `INFO` (a `timeout` at `WARNING`). Each line
starts with its family: `zone`, `presence`, `push`, `hold`, `preheat`, `boiler`,
`align`, `online` and `timeout`. Home Assistant hides the `INFO` lines by
default:

```yaml
logger:
  logs:
    custom_components.climate_manager: info
```

## Design decisions

| Decision                          | Rationale                                 |
| --------------------------------- | ----------------------------------------- |
| Domain objects behind a thin loop | Each rule lives with the thing it governs |
| Send on change only               | Spares the valves; keeps manual changes   |
| Vendors behind one interface      | The core works with any `climate` entity  |
| Native entities                   | History and automations for free          |
| Sparse configuration              | New settings need no migration            |
| WebSocket only                    | The session is already authenticated      |
| Lit bundled in the panel          | No version conflict with Home Assistant   |
