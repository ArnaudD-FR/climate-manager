# Lena: One Boiler for the Whole House

Lena's radiators share one boiler. It should run only while a room needs heat,
and the guest room should not be heated between visits. Climate Manager drives
the boiler from the rooms' demand, and the guest room sits in its own **Guest**
zone set to **Off**.

## Table of Contents

- [Configuration](#configuration)
  - [Household layout](#household-layout)
  - [Boiler](#boiler)
  - [Presence configuration](#presence-configuration)
  - [Zone schedules](#zone-schedules)
- [What happens](#what-happens)

## Configuration

### Household layout

| Room        | Zone        | Floor        | Heats when                       |
| ----------- | ----------- | ------------ | -------------------------------- |
| Living Room | Home (Def.) | Ground Floor | Domestic programme, Lena present |
| Bedroom     | Home (Def.) | First Floor  | Domestic programme, Lena present |
| Bathroom    | Home (Def.) | First Floor  | Domestic programme, Lena present |
| Guest Room  | Guest       | First Floor  | Never (Frost protection only)    |

### Boiler

On the Overview, the **Boiler** card holds the settings.

| Setting          | Value  |
| ---------------- | ------ |
| Boiler entity    | Boiler |
| Minimum on time  | 10 min |
| Minimum off time | 10 min |

The boiler heats while at least one room is in **Normal**, **Comfort** or
**Pre-heat**, or a valve calls for heat, whatever its zone's mode, even **Off**.
Without recent valve data, a room 0.5 °C below its setpoint asks for heat. The
minimum times avoid short cycles.

### Presence configuration

Lena is **Scheduled**: at home except from 08:30 to 17:00 on weekdays. Her
**Room associations** are the Living Room, Bedroom and Bathroom.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/persons.png">
  <img src="screenshots/light/persons.png"
       alt="Persons tab, Lena card expanded">
</picture>

### Zone schedules

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/schedule-home.png">
  <img src="screenshots/light/schedule-home.png"
       alt="Home zone schedule">
</picture>

The **Home** zone runs in **Time program & presences**: Normal 06:30–09:00 and
17:00–22:00 on weekdays, 08:00–22:00 at weekends, Reduced otherwise. The weekly
time program sets the heating window and presence only gates whether it is
followed: the zone never heats before its first Normal period or after its last.
If Lena stays home on a weekday, Normal is held through the midday gap; she is
usually out then, hence the Reduced rooms below.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/schedule-guest.png">
  <img src="screenshots/light/schedule-guest.png"
       alt="Guest zone, mode Off">
</picture>

The **Guest** zone is **Off**: its room stays at Frost protection whatever its
time program says. Switch the mode when guests arrive.

## What happens

### The morning program calls for heat (Tuesday 07:00)

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/overview-present.png">
  <img src="screenshots/light/overview-present.png"
       alt="Overview, boiler on for three rooms">
</picture>

The **Current Status** card shows the boiler **On** and names the rooms asking
for heat, with the reason for each.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/rooms-present.png">
  <img src="screenshots/light/rooms-present.png"
       alt="Rooms, Home rooms Normal, guest room Off">
</picture>

The three Home rooms are at **Normal · 20°C**. The guest room is **Off**.

### One cold room is enough (Tuesday 13:00)

Lena is out and every room is at **Reduced**, but the Bathroom has cooled to
15.2 °C.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/overview-cold-room.png">
  <img src="screenshots/light/overview-cold-room.png"
       alt="Overview, boiler on for the Bathroom only">
</picture>

The boiler is **On** for the Bathroom alone, **below setpoint**.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/rooms-cold-room.png">
  <img src="screenshots/light/rooms-cold-room.png"
       alt="Rooms, Bathroom below its Reduced setpoint">
</picture>

### Nothing asks for heat (Tuesday 14:00)

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/overview-idle.png">
  <img src="screenshots/light/overview-idle.png"
       alt="Overview, boiler off">
</picture>

Every room is at or above its setpoint, so the boiler is **Off**.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/rooms-idle.png">
  <img src="screenshots/light/rooms-idle.png"
       alt="Rooms, every Home room above 16°C">
</picture>
