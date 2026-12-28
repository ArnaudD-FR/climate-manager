# Maya: Predictive Pre-heat

Maya wants her bedroom and bathroom to be warm when she wakes up, not to _start_
heating when she gets out of bed. With **Pre-heat** enabled on the Home zone,
the coordinator looks ahead to the 06:30 Normal period and begins heating early,
using each room's allowed lead time, so the rooms reach target right as the
morning period begins.

Pre-heat follows presence room by room: with one of the room's persons home it
aims at the program's next warmer period, otherwise at their next arrival. The
two states below show Maya home asleep (pre-heat warming the house ahead of the
step) and Maya out, hours before the next arrival (no pre-heat yet, the rooms
held at Reduced).

## Table of Contents

- [Configuration](#configuration)
  - [Household layout](#household-layout)
  - [Presence configuration](#presence-configuration)
  - [Home zone schedule](#home-zone-schedule)
- [What happens](#what-happens)

## Configuration

### Household layout

| Room        | Zone                | Floor        | Heats when                           |
| ----------- | ------------------- | ------------ | ------------------------------------ |
| Bedroom     | Home (Default Zone) | First Floor  | Time program + pre-heat before 06:30 |
| Bathroom    | Home (Default Zone) | First Floor  | Time program + pre-heat before 06:30 |
| Living Room | Home (Default Zone) | Ground Floor | Time program + pre-heat before 06:30 |

The Default Zone **Home** uses **Time program & presences** and has **Pre-heat**
enabled. Because the zone is presence-gated, pre-heat for each room follows its
persons: all three rooms have Maya in their **Room associations**. (In a plain
**Time program** zone, rooms pre-heat on schedule with no person needed.)

### Presence configuration

Maya uses **Scheduled** presence mode (single week).

| Day       | Present                              | Away          |
| --------- | ------------------------------------ | ------------- |
| Mon–Fri   | Overnight, before 08:30, after 17:30 | 08:30 – 17:30 |
| Sat / Sun | All day                              | none          |

Asleep at home overnight is **present**; absence is only for the hours Maya is
actually out of the house.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/persons.png">
  <img src="screenshots/light/persons.png"
       alt="Persons tab, Maya card expanded">
</picture>

Maya's card shows her **Single week** schedule with present overnight and absent
08:30–17:30 on weekdays. Room associations list Bathroom and Bedroom (First
Floor) and Living Room (Ground Floor).

Pre-heat tuning lives on the room cards, not the person:

- **Max lead time** per room (Bedroom 60 min, Bathroom 90 min): how early the
  room may start at most. Living Room has no value of its own, so the default of
  240 minutes applies.
- Pre-heat is driven by the zone **Pre-heat** toggle and each room's **Max lead
  time**. The **Wake-up advance** field is Calendar-only and unused here.

### Home zone schedule

The single **Home** zone runs in **Time program & presences** mode with
**Pre-heat** enabled. The schedule still bounds heating; pre-heat only brings
the _start_ of a scheduled period forward.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/schedule-home.png">
  <img src="screenshots/light/schedule-home.png"
       alt="Home zone schedule">
</picture>

Weekdays heat Normal 06:30–09:00, Reduced midday, Normal 17:00–22:30; weekends
hold Comfort 08:00–22:30. The 06:30 Normal period is the first of the weekday,
so pre-heat targets it.

## What happens

### When Maya is home asleep (Wednesday 05:50)

Forty minutes before the 06:30 step, Maya is present (asleep), so pre-heat is
already warming every room toward its morning target.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/overview-present.png">
  <img src="screenshots/light/overview-present.png"
       alt="Overview, Maya present, Home zone in Frost protection">
</picture>

The Overview shows Maya present (green dot); the Home zone is still in its
overnight **Frost protection** period. The pre-heat running ahead of the 06:30
step shows on the **Rooms** tab.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/rooms-present.png">
  <img src="screenshots/light/rooms-present.png"
       alt="Rooms, all three rooms Pre-heating to 20.0°C">
</picture>

All three rooms carry a **Pre-heating → 20.0°C** badge at **1/1** present. The
expanded Bathroom card shows a **Max lead time** of 90 min and the TRV at
16.5°C, climbing toward 20.0°C.

### When Maya is out (Wednesday 12:00)

Maya is away and due back at 17:30, further ahead than any room's **Max lead
time**: nothing is pre-heated yet, and the rooms hold Reduced. Pre-heat will
start before the arrival.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/overview-away.png">
  <img src="screenshots/light/overview-away.png"
       alt="Overview, Maya absent, zone Reduced">
</picture>

The Overview shows Maya absent (grey dot) and the Home zone at **Reduced**.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/rooms-away.png">
  <img src="screenshots/light/rooms-away.png"
       alt="Rooms, all three rooms Reduced · 16°C, 0/1 present">
</picture>

Every room shows **Reduced · 16°C** and **0/1** present, with no pre-heat badge,
the arrival being still hours away.
