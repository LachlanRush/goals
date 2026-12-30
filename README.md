# goals

A daily checklist that turns weekly goals into what to do today, with a learning area for goals that need teaching
(German, career prep). The design and what comes next: [DESIGN.md](DESIGN.md).

## Run it

```sh
uv sync
uv run pytest
GOALS_DATA=/tmp/goals uv run goals serve --port 8799    # scratch data; the real data is ~/.local/share/goals
```

On the PC it runs as a user service on port 8790, on localhost and the Tailscale address, in a container of its own that
idle-code sets up (its `projects/goals/`, SPEC.md §11): the data folder is `/data` there, this folder is read-only, and the
model and idle-code are reached through idle-code. [setup/goals.service](setup/goals.service) is the way back, directly on
the PC. `goals.lachlanrush.com` reaches it through the Cloudflare Tunnel, behind the sign-in gate.

## How it works

- **Goals** (Goals tab): a *target* (Gym 3×, Music 2 h) or a *learning* goal (German), counted in times or minutes,
  with how long one takes.
- **Week**: this week. Goals are on their usual days; drag them to other ones as needed, or to an earlier day to
  log what you did then.
- **Today**: what there is to do, each with how long it takes and a box to tick. Drag them onto the day if you want
  a time for them; the phone app then reminds you. When a goal's week is met, it drops off.
- **Sprints**: a few weeks of set daily tasks up to a final test (grammar tables, a paragraph line by line, a news quiz),
  for revising something by a date.
- **Project**: a learning goal can have one in idle-code. Settle its decisions in a chat with Claude, then send each to be built.
- **Feedback**, at the end of every page, makes what you write a ticket for goals in idle-code.
- **Learning area**: a learning goal's week is lessons with a tutor, and Python and a project if it has them. Each is finished when it's
  complete; how long it takes is only predicted, from the last ones. Python runs in the browser, never on the server.
