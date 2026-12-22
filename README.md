# goals

A daily checklist that turns weekly goals into what to do today, with a learning area for goals that need teaching
(German, career prep). The design and what comes next: [DESIGN.md](DESIGN.md).

## Run it

```sh
uv sync
uv run pytest
GOALS_DATA=/tmp/goals uv run goals serve --port 8799    # scratch data; the real data is ~/.local/share/goals
```

On the PC it runs as a user service ([setup/goals.service](setup/goals.service)) on port 8790, on localhost and the
Tailscale address. `goals.lachlanrush.com` reaches it through the Cloudflare Tunnel, behind the sign-in gate.

## How it works

- **Goals** (Goals tab): a *target* (Gym 3×, Music 2 h) or a *learning* goal (German), counted in times or minutes,
  with the days it usually goes on. Order matters: today's list follows it.
- **The week** (Week tab): approve the week's goals, amounts and days. That creates each day's items.
- **Today**: the next item big, the rest of today under it. Done logs an entry. "Not today" moves it to the next free
  day this week. Missed items move on by themselves, while the goal still needs them. When a goal's week is met, its
  remaining items drop off.
- **Sprints**: a few weeks of set daily tasks up to a final test (grammar tables, a paragraph line by line, a news quiz),
  for revising something by a date.
- **Learning area**: tapping a learning item opens its session page, with the plan and weak points. The local model
  will write and run the sessions (DESIGN.md, build order 3–4).
