# One boiler for the whole house

The radiators share one boiler, which should run only while a room needs heat.

## Set it up

On the **Overview**, in the **Boiler** card, choose the **Boiler entity** and
the **Minimum on time** and **Minimum off time**, which avoid short cycles.

## Result

The program is in **Normal**: the boiler is on.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/overview-present.png">
  <img src="screenshots/light/overview-present.png"
       alt="Overview, boiler on">
</picture>

Every room is in **Reduced** but the Bathroom has cooled below it: that room
alone keeps the boiler on.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/overview-cold-room.png">
  <img src="screenshots/light/overview-cold-room.png"
       alt="Overview, boiler on for the Bathroom">
</picture>

Every room is warm enough: the boiler is off.

<picture>
  <source media="(prefers-color-scheme: dark)"
          srcset="screenshots/dark/overview-idle.png">
  <img src="screenshots/light/overview-idle.png"
       alt="Overview, boiler off">
</picture>
