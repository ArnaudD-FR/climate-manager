# Bathrooms Comfort Zone

Bathrooms want a different heating rhythm from the rest of the house: warm for
the morning and evening wash, cooler in between, and never left cold overnight.
This example groups the two bathrooms into their own custom **Bathrooms** zone,
with its own weekly program, next to the **Home** Default Zone. Both zones are
in **Time program** mode.

## Table of Contents

- [Configuration](#configuration)
  - [Household layout](#household-layout)
  - [Zone schedules](#zone-schedules)
- [What happens](#what-happens)

## Configuration

### Household layout

| Room          | Zone                    | Floor        | Heats when          |
| ------------- | ----------------------- | ------------ | ------------------- |
| Main Bathroom | Bathrooms (custom zone) | First Floor  | Comfort-led program |
| Ensuite       | Bathrooms (custom zone) | First Floor  | Comfort-led program |
| Living Room   | Home (Default Zone)     | Ground Floor | Domestic program    |
| Bedroom       | Home (Default Zone)     | First Floor  | Domestic program    |

### Zone schedules

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/schedule-home.png">
  <img src="screenshots/light/schedule-home.png"
       alt="Home zone schedule">
</picture>

The **Home** zone heats Normal 06:30–08:30 and 17:30–22:00 on weekdays, Comfort
then Normal 08:00–23:00 at weekends.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/schedule-bathrooms.png">
  <img src="screenshots/light/schedule-bathrooms.png"
       alt="Bathrooms zone schedule">
</picture>

The **Bathrooms** zone is Comfort at wake-up (06:30–08:30), Reduced through the
weekday, then Comfort again from 19:00; weekends run Comfort, Normal, then
Comfort from 19:00.

## What happens

On Wednesday at 20:00, the evening wash hour, each zone follows its own program:
Home is in its evening Normal period, Bathrooms in its Comfort period.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/overview.png">
  <img src="screenshots/light/overview.png"
       alt="Overview, Home Normal, Bathrooms Comfort">
</picture>

The Overview shows Home at **Normal** and Bathrooms at **Comfort**.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/rooms.png">
  <img src="screenshots/light/rooms.png"
       alt="Rooms, Home rooms Normal · 20°C, bathrooms Comfort · 22°C">
</picture>

Bedroom and Living Room show **Normal · 20°C**; Ensuite and Main Bathroom show
**Comfort · 22°C**.
