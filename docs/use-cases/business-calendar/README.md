# Presence from a calendar

Noah's meetings take him out, at no fixed time. A calendar says when he is away.

## Set it up

The zone is in **Time program & presences**, with Noah's rooms under **Room
associations**, as in [Simple schedule](../simple-schedule/). On **Persons**,
choose **Calendar**, then the calendar:

| Setting         | Value                                |
| --------------- | ------------------------------------ |
| Event means     | Absent during events                 |
| Gap handling    | Absent all day (first to last event) |
| Wake-up advance | 30 minutes                           |

**Wake-up advance** counts Noah as home 30 minutes before he is due back, so the
rooms are warm on return.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/persons.png">
  <img src="screenshots/light/persons.png"
       alt="Persons tab, Calendar presence">
</picture>

## Result

No meeting, on Wednesday at 10:30:

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/rooms-present.png">
  <img src="screenshots/light/rooms-present.png"
       alt="Rooms, Normal · 20°C">
</picture>

During the 14:00–15:00 meeting:

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/rooms-away.png">
  <img src="screenshots/light/rooms-away.png"
       alt="Rooms, Reduced · 16°C">
</picture>
