<p align="center">
  <img src="custom_components/climate_manager/brand/icon.png" width="128"
       alt="Climate Manager icon">
</p>

# Climate Manager

[![Validate](https://github.com/ArnaudD-FR/climate-manager/actions/workflows/validate.yml/badge.svg)](https://github.com/ArnaudD-FR/climate-manager/actions/workflows/validate.yml)
[![Tests](https://github.com/ArnaudD-FR/climate-manager/actions/workflows/tests.yml/badge.svg)](https://github.com/ArnaudD-FR/climate-manager/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/ArnaudD-FR/climate-manager)](https://github.com/ArnaudD-FR/climate-manager/releases/latest)
[![HACS](https://img.shields.io/badge/HACS-custom-41BDF5)](#hacs-recommended)

**Stop turning valves. Start managing your home's climate.**

Climate Manager is a Home Assistant integration that looks after the comfort of
your whole house. Tell it how you live, once: your rooms, your week, who sleeps
and works where. It then decides what each room needs and when, and drives your
radiator thermostats and your boiler for you.

- **Warm when you are there, frugal when you are not.** Heating follows your
  weekly programs and who is actually home: timetables, calendars or presence
  tracking.
- **Ready before you arrive.** Pre-heat learns how fast each room warms up and
  starts just early enough, for an ordinary morning or the way back from
  holiday.
- **The whole house as one.** Group rooms into zones, announce an absence in a
  few clicks, and let the boiler run only while a room needs heat.
- **No tinkering.** Everything happens in one dashboard panel: no YAML, no
  blueprints, no automations to maintain.

You no longer set temperatures radiator by radiator. You decide how your home
should feel; Climate Manager takes care of the rest.

---

## Table of Contents

- [Prerequisites](#prerequisites)
  - [Home Assistant Areas with Climate Entities and Temperature Sensors](#home-assistant-areas-with-climate-entities-and-temperature-sensors)
- [Features](#features)
- [Installation](#installation)
  - [HACS (recommended)](#hacs-recommended)
  - [Manual](#manual)
- [How it works](#how-it-works)
  - [Zones and modes](#zones-and-modes)
  - [Time program](#time-program)
  - [Presence & scheduling](#presence--scheduling)
  - [Presence & absence periods](#presence--absence-periods)
  - [Presence modes](#presence-modes)
  - [Calendars](#calendars)
  - [Pre-heat](#pre-heat)
  - [Rooms and zones](#rooms-and-zones)
  - [Sensor alignment and Matter valves](#sensor-alignment-and-matter-valves)
  - [Entities and history](#entities-and-history)
- [Configuration](#configuration)
  - [Global settings](#global-settings)
  - [Zones](#zones)
  - [Rooms](#rooms)
  - [Persons](#persons)
- [Use cases](#use-cases)
- [Comparison with similar integrations](#comparison-with-similar-integrations)
- [Requirements](#requirements)
  - [Thermostat requirements](#thermostat-requirements)
- [How it is built](#how-it-is-built)
- [Development](#development)
- [License](#license)

---

## Prerequisites

### Home Assistant Areas with Climate Entities and Temperature Sensors

Climate Manager discovers rooms automatically from the HA **Area registry**. For
a room to appear in the panel, two conditions must be met:

1. **At least one `climate` entity** (TRV / thermostat) must be assigned to the
   area, either directly on the entity, or via the device it belongs to.
2. **A temperature sensor** in the same area is strongly recommended. Without
   one, a room is measured by its valves only and its sensors are never aligned.
   Climate Manager uses the temperature sensor chosen in the area's settings in
   Home Assistant, else the first `sensor` entity with
   `device_class: temperature` it finds in the area.

**How to set up an area in Home Assistant:**

1. Go to **Settings → Areas & Zones** and create an area for each physical room
   (e.g. "Living Room", "Bedroom").
2. Open each TRV device (**Settings → Devices & Services → Devices**), find the
   target device, and assign it to the matching area.
3. Open each temperature sensor device and assign it to the same area. If the
   sensor is a standalone entity without a device, set its area directly via
   **Settings → Devices & Services → Entities**.
4. Climate Manager picks up new thermostats and devices moved to another area as
   they happen. Reload the integration after changing only a temperature
   sensor's area.

> **Tip:** Room names shown in the panel are the HA area names. Rename areas in
> **Settings → Areas & Zones** to control what appears in the panel.

---

## Features

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="docs/screenshots/dark/overview.png">
  <img src="docs/screenshots/light/overview.png"
       alt="Overview tab">
</picture>

- **Zone-based scheduling**: Group rooms into zones, each with its own weekly
  heating program (Normal, Comfort, Reduced, Frost Protection periods)
- **Three heating modes, set per zone**: _Off_, _Time program_, _Time program &
  presences_; the mode applies to every room of the zone
- **Per-room zone assignment**: Assign each room to a zone; the room follows
  that zone's program. Move a room to an _Off_ zone to keep it at frost
  protection
- **Person presence**: Associate persons with rooms; in a zone set to _Time
  program & presences_, each room follows the zone's program while one of its
  own persons is home
- **Presence modes**: Scheduled (a weekly timetable, or one for even and one for
  odd weeks), HA home tracking, Calendar, Force Present, Force Absent
- **Calendars**: Named calendars per person (work, school, shifts…), usable in
  any period of the timetable or as the whole presence source
- **Predictive pre-heat**: Rooms start early enough to be warm when needed, at a
  lead learned from how fast each one heats
- **Presence & absence periods**: Dated absences (holidays, a business trip) or
  presences (a day off, a guest) override the presence modes and, when they
  cover everyone, the _Time program_ zones too; pre-heat has the house warm on
  return
- **Gap-fill logic**: When a person is present, Reduced/Frost periods sandwiched
  between Normal/Comfort periods are held at the preceding Normal/Comfort
  temperature
- **Live status**: Overview tab shows current period, temperature, and humidity
  for every room
- **Sensor alignment**: Optionally sets each TRV's temperature offset so that it
  follows the room temperature sensor (Tado X supported)
- **Local control of cloud valves**: Pair Matter valves with a cloud room
  thermostat (Tado X) so that setpoints reach them locally
- **TRV control**: Works with any HA `climate` entity meeting the
  [thermostat requirements](#thermostat-requirements); no brand-specific APIs
- **Boiler control**: Optionally switch a boiler (`climate`, `switch` or
  `input_boolean`) on while at least one room needs heat (a Normal, Comfort or
  Pre-heat period, a valve calling for heat, or a room 0.5 °C below its
  setpoint, whatever its period and its zone's mode, even _Off_), and off
  otherwise, with minimum on/off times
- **HA entities & history**: Each zone exposes a mode select and a period
  sensor, each room an effective-period sensor — changes are recorded in the HA
  history and usable in automations

---

## Installation

### HACS (recommended)

<!-- Climate Manager is available in [HACS](https://hacs.xyz) (Home Assistant
Community Store).

Use this link to directly go to the repository in HACS -->

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=ArnaudD-FR&repository=climate-manager&category=integration)

Or add it manually:

1. Open HACS → Integrations → ⋮ → Custom repositories
2. Add `https://github.com/ArnaudD-FR/climate-manager` as an Integration
3. Search for **Climate Manager** and install
4. Restart Home Assistant
5. Go to Settings → Integrations → Add Integration → **Climate Manager**

### Manual

Two methods are available depending on whether you have SSH access to your HA
host.

#### Method 1: File copy (no SSH required)

1. Download `climate_manager.zip` from the
   [latest release](https://github.com/ArnaudD-FR/climate-manager/releases/latest)
   (a clone of the repository does not contain the built panel)
2. Extract it into `config/custom_components/climate_manager/` in your HA
   configuration
3. Restart Home Assistant
4. Go to Settings → Integrations → Add Integration → **Climate Manager**

#### Method 2: `make deploy` (requires SSH access)

Builds the frontend and deploys everything over SSH in one command.

1. Clone this repository and install dependencies:

   ```bash
   pixi install
   cd frontend && npm install
   ```

2. Optionally create `Makefile.local` to override the HA host or user:

   ```make
   HA_HOST = your-ha-hostname.local
   HA_USER = root
   ```

3. Deploy:

   ```bash
   make deploy
   ```

   This builds the frontend bundle, copies all integration files to your HA
   instance over SSH, and restarts HA core automatically.

---

## How it works

### Zones and modes

Rooms are grouped into **zones**. The **mode** and the weekly program belong to
the zone and apply to all its rooms:

| Mode                         | Behaviour                                                       |
| ---------------------------- | --------------------------------------------------------------- |
| **Off**                      | All rooms in the zone are kept at frost protection temperature  |
| **Time program**             | Rooms follow the zone's weekly schedule                         |
| **Time program & presences** | Each room follows the schedule while one of its persons is home |

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="docs/screenshots/dark/zone.png">
  <img src="docs/screenshots/light/zone.png"
       alt="Zone tab">
</picture>

### Time program

A weekly schedule divided into days (Mon–Sun). Each day has periods with a start
time and a mode:

| Period               | Typical use                                           |
| -------------------- | ----------------------------------------------------- |
| **Normal**           | Standard daytime temperature                          |
| **Comfort**          | Higher temperature (e.g. weekends, working from home) |
| **Reduced**          | Lower temperature (sleeping, away)                    |
| **Frost Protection** | Minimum anti-freeze temperature                       |

Each period is active from its start time until the next period's start. The
last period of the day runs until midnight.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="docs/screenshots/dark/zone-upstairs.png">
  <img src="docs/screenshots/light/zone-upstairs.png"
       alt="Zone Upstairs tab">
</picture>

### Presence & scheduling

When a zone is in _Time program & presences_ mode, presence is judged room by
room, from the persons associated with each room: two rooms of one zone can be
at different periods.

- **None of the room's persons home** → the room holds Reduced
- **One of them home** → the room is heated from the first Normal/Comfort period
  of the day to the end of the last one, and holds Reduced outside that window
- **Gap-fill**: a Reduced or Frost protection period between two Normal/Comfort
  periods is held at the preceding Normal/Comfort temperature
- **Never warmer than the program**: where it says Frost protection, a room that
  would hold Reduced holds Frost protection, whoever is home

A room with no associated person therefore stays at Reduced, or at Frost
protection where the program says so. Pre-heat can start a room ahead of the
window.

**Example:** schedule Normal 06:00 → Reduced 09:00 → Normal 17:00 → Frost 22:00.
With one of its persons home all day, a room heats 06:00–22:00, holding Normal
during the 09:00–17:00 gap. It is at Frost protection the rest of the time, as
the program says. With none of them home, it holds Reduced from 06:00 to 22:00
and Frost protection at night.

The **Active period** of a zone, on the Overview, is the one of its weekly
program; what each room applies is on the **Rooms** tab.

### Presence & absence periods

Periods, on the **Overview** tab, cover the dates the weekly schedules cannot
know about: holidays, a business trip, a day off. Each has a **Type** (Absence
or Presence), a **Start** and a **Return** (absence) or **End** (presence).

- It covers the chosen **Persons**, or **Everyone**. The person selection is
  offered once a zone is in _Time program & presences_; otherwise a period
  covers everyone.
- For its dates it overrides the presence mode of the persons it covers,
  whatever that mode; when it ends the usual mode takes over.
- Two periods covering the same person cannot overlap. One may start when
  another ends. The editor lists the periods in conflict and disables **Save**.
- While a period runs its row reads **In progress**. Ended periods disappear on
  their own.

An absence for **Everyone** also has a **Setback**, **Reduced** or **Frost
protection**: the editor proposes Frost protection when the absence lasts more
than 2 days, and Reduced otherwise; either can be chosen. A setback is never
warmer than a program in Frost protection. Off zones stay off.

#### In a Time program zone

These zones have no associated persons, so only a period for **Everyone**
applies to them.

| Period                  | Effect on the rooms                                                                            |
| ----------------------- | ---------------------------------------------------------------------------------------------- |
| Absence, **Everyone**   | Held at the **Setback** while the house is empty                                               |
| Presence, **Everyone**  | Heated from the first Normal/Comfort period of the day to the end of the last one, gaps filled |
| Any, for chosen persons | None: the zone follows its program                                                             |

#### In a Time program & presences zone

A period changes who is home; each room then follows the
[presence rules](#presence--scheduling) with the persons associated with it.

| Period                   | Effect on the rooms                                                                 |
| ------------------------ | ----------------------------------------------------------------------------------- |
| Absence, chosen persons  | They count as away: a room holds Reduced unless another of its persons is home      |
| Presence, chosen persons | They count as home: their rooms are heated as for anyone at home                    |
| Absence, **Everyone**    | Every room holds Reduced, or, with a Frost protection **Setback**, Frost protection |
| Presence, **Everyone**   | Every room with an associated person is heated as with someone at home              |

#### Pre-heat for the return

With [pre-heat](#pre-heat) turned on for a zone, of either kind, its rooms start
heating before the end of an absence, so that they are already warm when people
get home.

After an absence of **Everyone**, the house has a lot to catch up:

- A room starts at most **Max pre-heat before a return** ahead: a setting of the
  periods card, 12 hours by default, from 1 to 48.
- It starts that far ahead as long as it has not learned how fast it heats.
- Once it has, it keeps a wider safety margin than usual (50 % more time instead
  of 10 %), because cold walls slow the warm-up.
- The period's row then reads **Pre-heating for the return**, followed by the
  rooms warming up.

See the [Family holiday](docs/use-cases/family-holiday/) use case.

### Presence modes

Each person follows one mode, chosen on their card in the **Persons** tab:

| Mode                 | The person is present…                                    |
| -------------------- | --------------------------------------------------------- |
| **Scheduled**        | According to their weekly timetable                       |
| **HA home tracking** | While their Home Assistant person is _home_               |
| **Calendar**         | According to today's events in one of their **Calendars** |
| **Force Present**    | Always                                                    |
| **Force Absent**     | Never                                                     |

A Scheduled timetable is made of **Present**, **Absent** and calendar periods.
**Even / Odd weeks** gives one timetable to even ISO weeks and another to odd
ones (shared custody, alternating shifts); both start as copies of the single
week.

HA home tracking needs a device tracker linked to the Home Assistant person; a
notification says so while there is none.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="docs/screenshots/dark/persons.png">
  <img src="docs/screenshots/light/persons.png"
       alt="Persons tab">
</picture>

### Calendars

A calendar is a named way of reading one Home Assistant `calendar` entity for a
person: _School_, _Office days_, _Night shifts_…

To create one, click a period of a Scheduled timetable and pick **New
calendar…**, or use the **New calendar…** button of the Calendar mode. The
calendars the person already has are offered in the same menu.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="docs/screenshots/dark/person-calendars.png">
  <img src="docs/screenshots/light/person-calendars.png"
       alt="Period menu listing a person's calendars">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="docs/screenshots/dark/calendar-dialog.png">
  <img src="docs/screenshots/light/calendar-dialog.png"
       alt="New calendar window">
</picture>

| Setting             | Choices                                                                                                                                         |
| ------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| **Calendar entity** | Any `calendar` entity of Home Assistant                                                                                                         |
| **Name**            | Proposed from the entity                                                                                                                        |
| **Event means**     | _Absent during events_ (default) or _Present during events_                                                                                     |
| **Gap handling**    | _Return home between events_, _Absent all day (first to last event)_, or _Return home in long gaps only_ (gaps over a chosen number of minutes) |

The **Calendars** list of the card shows each one with its **Edit** button. A
change applies to every period using that calendar. There is nothing to delete:
a calendar disappears once no timetable nor the Calendar mode uses it.

In Calendar mode, **Wake-up advance** (60 minutes by default) counts the person
as present that long before an away window ends, so their rooms are warm on
return.

If a calendar cannot be read, the events already read that day are kept.

### Pre-heat

Pre-heat starts a room before it is needed, so that it is warm on time rather
than starting to heat then. Turn on **Enable pre-heat for all rooms in this
zone** in a zone tab; each room has its own **Max lead time** (240 minutes by
default).

- **What it aims at**: the next warmer period of the zone program, or, when
  nobody of the room is home in a _Time program & presences_ zone, the next
  arrival of its persons (timetable, calendar or presence & absence period).
- **Learned lead**: each room learns its heating rate from its past runs, so a
  slow room starts earlier. Until then it starts 120 minutes ahead.
- **Valve boost**: the valves get 3 °C above the target to open fully, then the
  plain target early enough not to overshoot; that anticipation is learned too.
- **Not predictable**: a room whose persons all use HA home tracking, Force
  Present or Force Absent, with no dated period, cannot be pre-heated in a _Time
  program & presences_ zone, and its card says so.

A room card shows **Pre-heating to XX.X °C** while a run is on, and what the
room has learned. See the
[Predictive pre-heat](docs/use-cases/predictive-preheat/) use case.

### Rooms and zones

Rooms do not carry their own schedule: each room belongs to a **zone** and
follows that zone's program and mode. A room is in the **Default Zone** unless
you assign it to a custom zone.

| Per-room setting       | Effect                                                                                           |
| ---------------------- | ------------------------------------------------------------------------------------------------ |
| **Zone**               | Which zone the room belongs to (Default Zone or a custom zone)                                   |
| **Associated persons** | Whose presence heats the room in _Time program & presences_                                      |
| **Max lead time**      | Max minutes the room may start heating early (see [Pre-heat](#pre-heat))                         |
| **Anticipation**       | Learned: valve wide open (+3 °C) until the target is this many minutes away at the current speed |

With a boiler configured, a room asks it to heat for one or more of these
reasons, shown on the Overview status line:

- **schedule**: its effective period is Normal, Comfort or Pre-heat;
- **valve**: one of its valves reports it is heating (the climate entity's
  `hvac_action`, reported less than 20 minutes ago), whatever the zone's mode,
  even Off. With such a recent report the valves decide, even if the room reads
  a little below its setpoint. A valve that Climate Manager has switched off
  reports nothing. Tado X reports it from its cloud integration only, at each
  poll;
- **below setpoint**: without a recent valve report, the room is 0.5 °C below
  its setpoint, whatever its period (Reduced, Frost protection, an Off zone),
  and asks until it is back at it.

To turn a room off, assign it to a zone whose mode is **Off** (or create a
dedicated Off zone for it).

Each room card shows its history: the measured temperature, the setpoint and,
shaded, the times a valve reports that it heats (`hvac_action`). A valve that
does not report it is shaded whenever it is in heat mode.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="docs/screenshots/dark/rooms.png">
  <img src="docs/screenshots/light/rooms.png"
       alt="Rooms tab">
</picture>

### Sensor alignment and Matter valves

A radiator valve reads its own temperature next to the radiator, not the room's.
A **room temperature sensor** (the temperature sensor of the room's Home
Assistant area) gives the real one. With **Enable sensor alignment** (Overview
tab), Climate Manager compares the valve's reading with that sensor over two
hours and corrects the valve's temperature offset, half of the gap at a time,
within ±5 °C. It needs that sensor and a supported model (Tado X); the card
lists every valve with its offset and last change.

A cloud thermostat such as Tado X can be paired with the Matter entities of its
valves: drag a Matter entity onto the cloud one on the room card. The paired
valves then receive the setpoints locally. Pairings that can be recognised are
made automatically.

Which path is used for what, and why:
[Tado X: technical choices](docs/tado-x.md).

### Entities and history

Climate Manager creates one device per zone and one per room (placed in the
room's area) so that mode and period changes are recorded in the HA history:

| Entity                          | Example                                                   | State                                                                                       |
| ------------------------------- | --------------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| Zone mode (`select`)            | `select.climate_manager_zone_home_mode`                   | `off` / `time_program` / `time_program_presences` — can be changed here                     |
| Zone period (`sensor`)          | `sensor.climate_manager_zone_home_period`                 | Period of the zone time program (frost protection when Off)                                 |
| Room period (`sensor`)          | `sensor.climate_manager_room_lounge_period`               | Effective period of the room, after presence rules, or `preheat`                            |
| Heating rate (`sensor`)         | `sensor.climate_manager_room_lounge_preheat_rate`         | Learned minutes per °C (diagnostic, unknown while learning)                                 |
| Anticipation (`sensor`)         | `sensor.climate_manager_room_lounge_preheat_anticipation` | Learned minutes of pre-heat anticipation (diagnostic)                                       |
| Boiler demand (`binary_sensor`) | `binary_sensor.climate_manager_boiler_demand`             | On while a room needs heat; `rooms` lists them, `reasons` says why (boiler configured only) |

Every entity id starts with `climate_manager_`, followed by `zone_` or `room_`
and the name of the zone or room.

Changing the zone mode from the select (dashboard, automation, voice assistant)
is equivalent to changing it in the panel. Entities of a deleted zone are
removed automatically.

The panel links straight to them: in a zone tab, the history icons next to
**Mode** and **Current period** open the entity dialog, and the **History**
button opens the HA history of the zone and all its rooms. On a room card, click
the period badge to see that room's period history.

Expanding a room card also shows a **History** graph of the room's temperatures:
the room sensor, and each valve's temperature and target. Pick the time range (6
hours to 7 days) next to it, for every room of the page. The button beside it
opens the HA history page, with the period, humidity and pre-heat values too.

---

## Configuration

All configuration is done through the panel UI accessible from the HA sidebar.
No YAML editing required.

### Global settings

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="docs/screenshots/dark/global-settings.png">
  <img src="docs/screenshots/light/global-settings.png"
       alt="Global Settings tab">
</picture>

- Presence & absence periods: dated absences or presences, for everyone or some
  persons, and **Max pre-heat before a return** (see
  [Presence & absence periods](#presence--absence-periods))
- Period temperatures (Normal, Comfort, Reduced, Frost Protection)
- Boiler: entity to control, its heating / stopped modes (climate entity) and
  minimum on / off times
- Sensor alignment (see [Sensor alignment](#sensor-alignment-and-matter-valves))

### Zones

- Create and name zones
- Set zone mode (Off / Time program / Time program & presences)
- Edit the weekly time program
- Enable pre-heat
- Assign rooms to zones

### Rooms

- Assign the room to a zone (Default Zone or a custom zone)
- Assign persons to a room
- Set the pre-heat **Max lead time**
- Pair Matter valves with a cloud thermostat

### Persons

- Set presence mode (Scheduled / HA home tracking / Calendar / Force Present /
  Force Absent)
- Edit the presence schedule, single week or even / odd weeks
- Add and edit calendars, set the wake-up advance
- Assign rooms

---

## Use cases

Worked examples under [`docs/use-cases/`](docs/use-cases/) show how to configure
the panel for real households. Each folder is a self-contained showcase with a
README, annotated screenshots (Overview, Rooms, Persons), and a mock harness
that regenerates its screenshots via `make screenshots`.

| Use case                                                                         | What it demonstrates                                                                                            |
| -------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------- |
| [Simple schedule](docs/use-cases/simple-schedule/)                               | A weekly schedule, heating only when you are home                                                               |
| [Business calendar](docs/use-cases/business-calendar/)                           | Presence from a calendar                                                                                        |
| [Student mixed schedule](docs/use-cases/student-mixed-schedule/)                 | Different hours each weekday                                                                                    |
| [Rotating shift worker](docs/use-cases/rotating-shift-worker/)                   | HA home tracking presence for irregular hours                                                                   |
| [Shared custody (odd/even weeks)](docs/use-cases/shared-custody-odd-even-weeks/) | Even / Odd weeks, with a school calendar on school days                                                         |
| [Predictive pre-heat](docs/use-cases/predictive-preheat/)                        | Pre-heating rooms so they are warm before the first event of the day, with a per-room lead time                 |
| [Bathroom comfort zone](docs/use-cases/bathroom-comfort-zone/)                   | A custom Bathrooms zone running its own comfort-led program separate from the rest of the home                  |
| [Family holiday](docs/use-cases/family-holiday/)                                 | A household absence for a week's holiday, holding every room at Frost protection and pre-heating for the return |
| [Central boiler](docs/use-cases/central-boiler/)                                 | One boiler driven by the rooms' demand                                                                          |
| [Hybrid worker](docs/use-cases/hybrid-worker/)                                   | Two named calendars on one timetable, and a Presence period for one person                                      |

---

## Comparison with similar integrations

These projects solve different parts of the heating problem. Checked against
their documentation in January 2027; corrections are welcome. "—" means nothing
was found there, "Plugin" and "Blueprint" that a separate add-on provides it.

| Feature                          | Climate Manager                                             | [Better Thermostat][bt]    | [Versatile Thermostat][vt]         | [Generic Thermostat][gt] | [Schedy][sc]                  |
| -------------------------------- | ----------------------------------------------------------- | -------------------------- | ---------------------------------- | ------------------------ | ----------------------------- |
| Weekly programs                  | Built in, per zone                                          | Blueprint                  | Plugin                             | —                        | Built in (YAML)               |
| Rooms grouped into zones         | Built in                                                    | —                          | Central control of all thermostats | —                        | Schedules per room            |
| Person presence                  | Timetables, HA home tracking, calendars                     | Blueprint (away preset)    | Built in (presence sensor)         | —                        | Your own expressions          |
| Calendar presence (`calendar.*`) | Built in                                                    | —                          | —                                  | —                        | —                             |
| Even / odd week timetables       | Built in                                                    | —                          | —                                  | —                        | —                             |
| Pre-heat that learns the room    | Built in                                                    | —                          | Plugin                             | —                        | —                             |
| Room sensor corrects the valve   | Offset, Tado X only                                         | Built in, its core purpose | Built in (self-regulation)         | —                        | —                             |
| Central boiler                   | Built in                                                    | Your own automation        | Built in                           | —                        | —                             |
| Drives                           | TRVs meeting [these requirements](#thermostat-requirements) | TRVs, with a room sensor   | Switches, thermostats, valves      | One switch               | Thermostats, switches, others |
| Set up in                        | One dashboard panel                                         | UI, blueprints             | UI, dashboard plugins              | UI or YAML               | YAML                          |
| Installation                     | HACS custom repository, manual                              | HACS                       | HACS                               | Built into HA            | AppDaemon app                 |

- **Choose [Better Thermostat][bt]** if your main problem is a valve that
  measures badly: it calibrates many kinds of TRVs on a room sensor, with
  several control algorithms. Programs and presence come from blueprints.
- **Choose [Versatile Thermostat][vt]** if you want fine control of each heater
  (TPI, window and motion detection, switches as well as valves) and are happy
  to add plugins.
- **Choose [Generic Thermostat][gt]** if you only need to switch one heater on
  and off around a temperature.
- **Choose [Schedy][sc]** if you want to write your own scheduling rules. Its
  author has put it in maintenance-only mode.
- **Choose Climate Manager** if you want one place to describe how the household
  lives (rooms, weeks, who is there) and to have valves and boiler follow it.

[bt]: https://github.com/KartoffelToby/better_thermostat
[vt]: https://github.com/jmcollin78/versatile_thermostat
[gt]: https://www.home-assistant.io/integrations/generic_thermostat/
[sc]: https://hass-apps.readthedocs.io/en/stable/apps/schedy/

---

## Requirements

- Home Assistant 2026.12 or later
- Radiator thermostats exposed as HA `climate` entities (see
  [Thermostat requirements](#thermostat-requirements))

### Thermostat requirements

| A valve's `climate` entity       | Needed?  | Used for                                                                                               |
| -------------------------------- | -------- | ------------------------------------------------------------------------------------------------------ |
| `heat` mode                      | Required | Every setpoint is applied in this mode                                                                 |
| A single target temperature      | Required | `climate.set_temperature`; high / low ranges are not supported                                         |
| `max_temp` of 45 °C at most      | Required | Entities above are taken for boilers or heat pumps and left alone                                      |
| `current_temperature`            | Advised  | Room temperature when the area has no temperature sensor                                               |
| `off` mode                       | Optional | An Off zone switches the valve off, else it sets the Frost protection temperature                      |
| `hvac_action`                    | Optional | Boiler demand from the valve itself; without a recent one, the [0.5 °C rule](#rooms-and-zones) applies |
| A supported model (Tado X today) | Optional | Sensor alignment, through [exabird/ha-tado-x](https://github.com/exabird/ha-tado-x)                    |

The only valves Climate Manager has been used with so far are **Tado X**. Other
models meeting the requirements above should work: please
[report how yours behaves](https://github.com/ArnaudD-FR/climate-manager/issues/new/choose),
working or not.

---

## How it is built

Climate Manager is developed with the help of an AI assistant (Claude); commits
it took part in say so. The integration and the panel have automated tests, and
the author uses it at home. It controls your heating: back up Home Assistant
before installing or upgrading, and report anything that looks wrong.

The icon was generated with AI and redrawn as a vector image
([`docs/icon.svg`](docs/icon.svg)).

---

## Development

```bash
# Install dependencies (https://pixi.sh)
pixi install

# Install the git hooks (prek, reads .pre-commit-config.yaml)
pixi run prek install

# Run tests
make test

# Lint all files
make lint

# Build frontend
make build

# Deploy to HA instance (requires SSH access)
make deploy

# Regenerate README screenshots (requires Docker)
make screenshots
```

Frontend stack: Lit 3.x · TypeScript 5.x · Vite 5.x

---

## License

[MIT](LICENSE)
