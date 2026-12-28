# Irregular hours: follow your phone

Marc's shifts follow no weekly pattern. **HA home tracking** follows where Home
Assistant says he is.

## Set it up

The zone is in **Time program & presences**, with Marc's rooms under **Room
associations**, as in [Simple schedule](../simple-schedule/). On **Persons**,
choose **HA home tracking**: there is no timetable to draw.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/persons.png">
  <img src="screenshots/light/persons.png"
       alt="Persons tab, HA home tracking">
</picture>

## Result

Wednesday at 14:00, the program is in **Reduced** between two **Normal**
periods. Marc is home, so the rooms are held at Normal:

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/rooms-present.png">
  <img src="screenshots/light/rooms-present.png"
       alt="Rooms, Normal · 20°C">
</picture>

Marc is away, so they stay Reduced:

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/rooms-away.png">
  <img src="screenshots/light/rooms-away.png"
       alt="Rooms, Reduced · 16°C">
</picture>
