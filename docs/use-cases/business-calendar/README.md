# Noah: Business Calendar

Noah works from a dedicated home office and attends meetings or travels
frequently. Rather than encoding a fixed schedule he delegates his presence
entirely to a calendar: whenever the **Work Meetings** calendar has an active
event, he is treated as away. This scenario showcases the **Calendar** presence
mode and a two-zone layout. The Home Office sits in its own **Office** zone with
a work-hours heating programme, while the Bedroom and Living Room follow the
**Home** Default Zone domestic programme.

Both zones are **Time program & presences**, so the same calendar gates all
three rooms: when a meeting is active Noah counts as away and every room sets
back to Reduced; when the calendar is clear he is present and both zones'
schedules apply. The two states below show that contrast around his one "Team
sync" meeting (14:00–15:00).

## Table of Contents

- [Configuration](#configuration)
  - [Household layout](#household-layout)
  - [Presence configuration](#presence-configuration)
  - [Zone schedules](#zone-schedules)
- [What happens](#what-happens)

## Configuration

### Household layout

| Room        | Zone        | Floor        | Heats when                       |
| ----------- | ----------- | ------------ | -------------------------------- |
| Home Office | Office      | First Floor  | Work-hours comfort, Noah present |
| Bedroom     | Home (Def.) | First Floor  | Domestic programme, Noah present |
| Living Room | Home (Def.) | Ground Floor | Domestic programme, Noah present |

Both zones are presence-driven. Noah has all three rooms in his **Room
associations**; each needs an assigned person because a room with nobody
assigned in a presences zone never heats to Normal or Comfort.

### Presence configuration

Noah uses **Calendar** presence mode: no schedule time-bar, just the calendar
choice. The calendar is one of his **Calendars**, listed below and edited in a
window.

| Setting         | Value                                |
| --------------- | ------------------------------------ |
| Calendar        | Work meetings                        |
| Event means     | Absent during events                 |
| Gap handling    | Absent all day (first to last event) |
| Wake-up advance | 30 minutes                           |

The **Wake-up advance** of 30 minutes counts Noah as present 30 minutes before
he is due back (the end of the away window), so his rooms are warm on return.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/persons.png">
  <img src="screenshots/light/persons.png"
       alt="Persons tab, Noah card expanded">
</picture>

The expanded Noah card shows the Calendar choice (**Work meetings**), the
**Wake-up advance** (30 min) and the **Calendars** list. Room associations
appear below, grouped by floor.

### Zone schedules

Both zones run in **Time program & presences** mode, so the weekly schedule is
the gate: presence only decides whether the schedule is followed. It can never
heat a zone outside its scheduled Normal/Comfort window.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/schedule-home.png">
  <img src="screenshots/light/schedule-home.png"
       alt="Home zone schedule">
</picture>

The **Home** zone heats Normal 06:30–09:00, eases to Reduced through the work
day, returns to Normal 17:00–22:00 on weekdays, and holds Comfort 08:00–23:00 at
weekends; the program says Frost protection the rest of the time.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/schedule-office.png">
  <img src="screenshots/light/schedule-office.png"
       alt="Office zone schedule">
</picture>

The **Office** zone is Comfort only 08:00–18:00 on weekdays and Frost protection
all weekend. Presence never heats above the program: outside those hours the
rooms are at Frost protection too.

## What happens

### When no meeting is active (Wednesday 10:30)

The calendar is clear, so Noah counts as working from home and the presence gate
is open for both zones.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/overview-present.png">
  <img src="screenshots/light/overview-present.png"
       alt="Overview, Noah present, Office in Comfort, Home in Reduced">
</picture>

The Overview shows two zone rows with their program's period (Home at
**Reduced**, Office at **Comfort**) and Noah present (green dot).

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/rooms-present.png">
  <img src="screenshots/light/rooms-present.png"
       alt="Rooms, Office Comfort · 22°C, Home rooms Normal · 20°C">
</picture>

Home Office shows **Comfort · 22°C** (Office badge); Bedroom and Living Room
show **Normal · 20°C** (Home badge), the midday Reduced gap being filled while
Noah is home. Each room is **1/1** present.

### When a meeting is active (Wednesday 14:15)

Noah is in the "Team sync" meeting (14:00–15:00), so the Calendar marks him away
and the presence gate closes for every room, regardless of which zone it is in.
From 14:30, the **Wake-up advance** counts him as present again, although the
meeting runs until 15:00.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/overview-away.png">
  <img src="screenshots/light/overview-away.png"
       alt="Overview, Noah absent, Office in Comfort, Home in Reduced">
</picture>

The Overview now shows Noah absent (grey dot). The zone rows still show each
program's period, Reduced for Home and Comfort for Office.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/rooms-away.png">
  <img src="screenshots/light/rooms-away.png"
       alt="Rooms, all three rooms Reduced · 16°C, 0/1 present">
</picture>

All three rooms, including the Office, show **Reduced · 16°C** and **0/1**
present. The Office's own Comfort schedule is still in its 08:00–18:00 window,
but presence overrides it: an empty office is not heated to Comfort.
