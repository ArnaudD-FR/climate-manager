# Maya: Hybrid Work and Two Calendars

Maya works some days at the office and plays badminton on Wednesday evenings.
Both live in calendars, but they do not mean the same thing: a gap between two
meetings is not a trip home, while an evening at home before badminton is. Maya
keeps two named calendars on one weekly timetable, and takes a day off with a
**Presence** period that concerns nobody else.

## Table of Contents

- [Configuration](#configuration)
  - [Household layout](#household-layout)
  - [Presence configuration](#presence-configuration)
  - [Day off](#day-off)
  - [Zone schedules](#zone-schedules)
- [What happens](#what-happens)

## Configuration

### Household layout

| Room        | Zone        | Floor        | Heats when                    |
| ----------- | ----------- | ------------ | ----------------------------- |
| Living Room | Home (Def.) | Ground Floor | Schedule, Maya or Sam present |
| Study       | Home (Def.) | Ground Floor | Schedule, Maya present        |
| Bedroom     | Home (Def.) | First Floor  | Schedule, Maya or Sam present |

### Presence configuration

Maya is **Scheduled** on a **Single week**. In the menu of a period, each of the
calendars can be chosen next to **Present** and **Absent**; **New calendar…**
creates one. Sam is out from 08:00 to 18:00 on weekdays.

| Calendar    | Event means          | Gap handling                         |
| ----------- | -------------------- | ------------------------------------ |
| Office days | Absent during events | Absent all day (first to last event) |
| Badminton   | Absent during events | Return home between events           |

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/persons.png">
  <img src="screenshots/light/persons.png"
       alt="Maya's timetable with two calendars">
</picture>

Tuesday and Thursday follow **Office days** from 07:00 to 19:00. Wednesday
follows **Office days**, then **Badminton** from 18:00. The **Calendars** list
shows how each one reads its events.

### Day off

On the Overview, **Presence & absence periods** holds one **Presence** period
for Maya alone, from 17 December 00:00 to 18 December 00:00. It overrides the
timetable and both calendars for that time, without changing them.

### Zone schedules

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/schedule-home.png">
  <img src="screenshots/light/schedule-home.png"
       alt="Home zone schedule">
</picture>

The **Home** zone runs in **Time program & presences**: Normal 06:30–22:00 on
weekdays, 08:00–23:00 at weekends, Reduced otherwise. The weekly time program
sets the heating window and presence only gates whether it is followed: the zone
never heats to Normal outside that window.

## What happens

### An office day (Tuesday 13:00)

The office calendar holds a meeting from 09:00 to 12:00 and another from 14:00
to 17:00. At 13:00, between the two, Maya still counts as away.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/overview-office.png">
  <img src="screenshots/light/overview-office.png"
       alt="Overview, Maya and Sam absent">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/rooms-office.png">
  <img src="screenshots/light/rooms-office.png"
       alt="Rooms, every room Reduced">
</picture>

Every room is at **Reduced**.

### A day off (Thursday 11:00)

The office calendar holds the same two meetings, but the **Presence** period
wins.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/overview-present.png">
  <img src="screenshots/light/overview-present.png"
       alt="Overview, Maya home during a Presence period">
</picture>

The period is **In progress** and Maya is home.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/rooms-present.png">
  <img src="screenshots/light/rooms-present.png"
       alt="Rooms, Maya's rooms Normal">
</picture>

Maya's three rooms are at **Normal**, although Sam is at work.

### A Wednesday evening

On a Wednesday, Maya counts as home again once the last office event is over.
During the badminton session Maya is away, and home before and after it.
