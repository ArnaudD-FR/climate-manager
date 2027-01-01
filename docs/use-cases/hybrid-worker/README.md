# Several calendars, and a day off

Maya's office days and badminton evenings are in two calendars that must not be
read the same way. A day off overrides both.

## Set it up

The zone is in **Time program & presences**, with Maya's rooms under **Room
associations**, as in [Simple schedule](../simple-schedule/). On **Persons**,
keep a **Scheduled** timetable. In the menu of a period, choose **New
calendar…**:

| Calendar    | Event means          | Gap handling                         |
| ----------- | -------------------- | ------------------------------------ |
| Office days | Absent during events | Absent all day (first to last event) |
| Badminton   | Absent during events | Return home between events           |

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/persons.png">
  <img src="screenshots/light/persons.png"
       alt="A timetable with two calendars">
</picture>

For the day off, add a **Presence** period for Maya on the **Overview**, under
**Presence & absence periods**.

## Result

On an office day at 13:00, between two meetings, Maya still counts as away:

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/rooms-office.png">
  <img src="screenshots/light/rooms-office.png"
       alt="Rooms, Reduced">
</picture>

On the day off, with the same meetings in the calendar, the day off period wins:

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/overview-present.png">
  <img src="screenshots/light/overview-present.png"
       alt="Overview, Presence period in progress">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/rooms-present.png">
  <img src="screenshots/light/rooms-present.png"
       alt="Rooms, Normal">
</picture>
