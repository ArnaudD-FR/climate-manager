# Sofia: Shared Custody (Odd/Even Weeks)

Sofia is a child who alternates between two homes under a shared-custody
arrangement. The hand-over happens **every Friday at noon**, so one week she is
here for the school days and leaves for the weekend, and the alternate week she
arrives for the weekend and is away during the school days. This example shows
how the **Even / Odd weeks** presence schedule combines with a **per-day
Calendar** source and a **manual weekend schedule** in one person config.

On a school day Sofia's presence is driven minute-by-minute by her **School
calendar** timetable: in class she is at school (absent), after class she is
home. The two states below show that contrast on the same odd week (Wednesday,
ISO week 23), and how only the presence-gated Child's Room responds while the
shared Living Room follows its own program regardless.

## Table of Contents

- [Configuration](#configuration)
  - [Household layout](#household-layout)
  - [Presence configuration](#presence-configuration)
  - [Zone schedules](#zone-schedules)
- [What happens](#what-happens)

## Configuration

### Household layout

| Room            | Zone                       | Floor        | Heats when                       |
| --------------- | -------------------------- | ------------ | -------------------------------- |
| Child's Bedroom | Child's Room (custom zone) | First Floor  | Sofia present (per the schedule) |
| Living Room     | Home (Default Zone)        | Ground Floor | Time program (always scheduled)  |

The **Child's Room** custom zone uses **Time program & presences**: it heats on
its own schedule only when Sofia is present. The **Home** Default Zone runs a
plain **Time program** for the living room, a shared family space that heats on
schedule regardless of who is home, so it needs no person assigned.

### Presence configuration

Sofia's presence mode is **Scheduled** with an **Even / Odd weeks** schedule,
and each week's program is itself mixed: weekdays driven by the **School
calendar**, one of her calendars, the weekend a hand-set manual schedule. The
custody hand-over at **Friday noon** splits Friday at 12:00 in both programs.

#### Odd week: here for the school week, leaves Friday noon

| Mon–Thu         | Fri                                   | Sat    | Sun    |
| --------------- | ------------------------------------- | ------ | ------ |
| School calendar | School calendar to 12:00, then absent | Absent | Absent |

On school days the timetable drives presence: while a class event is active the
child is at school (absent); after school she is home. The calendar is **Absent
during events**, and only a gap longer than 60 minutes between classes counts as
a return home.

#### Even week: arrives Friday noon, manual weekend

| Mon–Thu | Fri                                   | Sat (manual)                         | Sun (manual)                         |
| ------- | ------------------------------------- | ------------------------------------ | ------------------------------------ |
| Absent  | Absent to 12:00, then school calendar | Present, out 14:00–18:00, back 18:00 | Present, out 14:00–18:00, back 18:00 |

The expanded Sofia card has an **Even / Odd weeks** selector (it notes "Week 23
is currently active (odd week)"), with a tab for each week. Both schedules are
shown below.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/persons-even.png">
  <img src="screenshots/light/persons-even.png"
       alt="Persons tab, Sofia card, Even week">
</picture>

The **Even** week is the off week: Mon–Thu Absent, Friday is Absent until the
noon hand-over and then a "School" bar for the afternoon, and the weekend is a
hand-set manual schedule (Present with an afternoon out 14:00–18:00).

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/persons-odd.png">
  <img src="screenshots/light/persons-odd.png"
       alt="Persons tab, Sofia card, Odd week">
</picture>

The **Odd** week is the school week: Mon–Thu are "School" bars driven by the
School calendar timetable, Friday flips to Absent at noon, and the weekend is
Absent. Below the bars, the Calendars list shows **School**. The room chip lists
Child's Bedroom, the only presence-gated room Sofia drives.

### Zone schedules

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/schedule-home.png">
  <img src="screenshots/light/schedule-home.png"
       alt="Home zone schedule">
</picture>

The **Home** zone (plain Time program) heats Normal 07:30–09:00 and 17:30–22:00
on weekdays, Comfort/Normal 08:00–23:00 at weekends, the same whoever is home.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/schedule-child-s-room.png">
  <img src="screenshots/light/schedule-child-s-room.png"
       alt="Child's Room zone schedule">
</picture>

**Child's Room** (Time program & presences) heats Normal 07:00–09:00 and
16:00–21:00 on weekdays, Comfort 08:00–20:30 at weekends. It follows this only
when Sofia is present; otherwise it holds Reduced, or Frost protection where the
program says so.

## What happens

### When the school day is over (Wednesday 16:30)

The last class ended at 16:00, so the school calendar reports no active event
and Sofia is home. The Child's Room presence gate opens.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/overview-present.png">
  <img src="screenshots/light/overview-present.png"
       alt="Overview, Sofia present, Child's Room Normal">
</picture>

The Overview shows Sofia present (green dot); Child's Room at **Normal**, Home
at **Reduced** (its own evening ramp has not started yet).

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/rooms-present.png">
  <img src="screenshots/light/rooms-present.png"
       alt="Rooms, Child's Bedroom Normal · 20°C / 1·1, Living Room
            Reduced">
</picture>

Child's Bedroom shows **Normal · 20°C** with **1/1** present. The Living Room
sits at **Reduced · 16°C** with **0** persons, driven purely by the Home
schedule, no presence involved.

### When a class is in session (Wednesday 10:00)

A class runs 08:00–12:00, so the school calendar marks the child at school. The
Child's Room presence gate closes.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/overview-away.png">
  <img src="screenshots/light/overview-away.png"
       alt="Overview, Sofia absent, Child's Room Reduced">
</picture>

The Overview shows Sofia absent (grey dot); Child's Room reads **Reduced**, its
program's period at that hour.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/rooms-away.png">
  <img src="screenshots/light/rooms-away.png"
       alt="Rooms, Child's Bedroom Reduced · 16°C / 0·1">
</picture>

Child's Bedroom now shows **Reduced · 16°C** with **0/1** present. The Living
Room is unchanged from its own schedule: the custody presence only governs the
Child's Room.

### When the last class is canceled (Wednesday 14:00)

Normally the afternoon class runs 13:30–16:00, so at 14:00 the child is at
school and the Child's Room is Reduced until her 16:00 return. With the last
class canceled the school calendar has no afternoon event, so she has been home
since the 12:00 class ended. Because she is now within the day's occupied window
(between the 07:00–09:00 morning Normal period and the 16:00–21:00 evening one),
**gap-fill** holds the room at Normal through the midday Reduced stretch.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/overview-last-class-canceled.png">
  <img src="screenshots/light/overview-last-class-canceled.png"
       alt="Overview at 14:00, Sofia present, Child's Room program in Reduced">
</picture>

The Overview shows Sofia present (green dot). The zone row reads **Reduced**,
the program's period, while the room is already at Normal.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/rooms-last-class-canceled.png">
  <img src="screenshots/light/rooms-last-class-canceled.png"
       alt="Rooms, Child's Bedroom Normal · 20°C / 1·1 at 14:00">
</picture>

Child's Bedroom shows **Normal · 20°C** with **1/1** present, the TRV already up
to 19.6°C: the bedroom is warm hours sooner than her usual 16:00 return, with no
schedule change, purely because gap-fill keeps a present child's room at the
preceding Normal temperature.
