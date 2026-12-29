"""idle-code, on the same PC: it builds what a goal's project decides (project.py),
and what's written in the feedback box. Two calls: queue a ticket, read one.
Its replies are text from another project: shown as text, and never instructions."""
from __future__ import annotations

import http.client
import json
import os
import urllib.error
import urllib.parse
import urllib.request

URL = os.environ.get("GOALS_IDLE_URL", "http://127.0.0.1:8780")
LINK = os.environ.get("GOALS_IDLE_LINK", "https://idle.lachlanrush.com")   # where a ticket opens in the browser


class Unavailable(Exception):
    """It isn't answering, or not with what was asked for. A ticket that was being sent wasn't made."""


class Refused(Unavailable):
    """It answered, and said no."""


class Unsure(Exception):
    """The ticket went out and no answer came back: it may have been made."""


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_web = urllib.request.build_opener(urllib.request.ProxyHandler({}), _Stay)


def _refusal(e: urllib.error.HTTPError) -> Refused:
    try:
        said = str(json.loads(e.read(2000)).get("detail") or "")
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        said = ""
    return Refused(f"idle-code said no ({e.code}{': ' + said[:300] if said else ''})")


def send(project: str, text: str, context: dict | None = None) -> int:
    """A new ticket, which waits its turn. `context`: it's from the feedback box, and where that was. Gives its number. Only `Unsure` can have made one without saying so."""
    form = {"project": project, "text": text}
    if context is not None:
        form["context"] = json.dumps(context, ensure_ascii=False)
    body = urllib.parse.urlencode(form).encode()
    try:
        with _web.open(urllib.request.Request(f"{URL}/api/tickets", body), timeout=30) as r:
            return int(json.load(r)["id"])
    except urllib.error.HTTPError as e:
        if e.code < 500:
            raise _refusal(e) from e
        raise Unsure(f"error {e.code}") from e
    except urllib.error.URLError as e:   # urllib's for what fails up to the last byte sent
        raise Unavailable("idle-code isn't answering") from e
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError) as e:
        raise Unsure(str(e) or type(e).__name__) from e


def thread(ticket: int) -> dict:
    """How a ticket stands: {"state": …, "messages": [{author, text}]}."""
    try:
        with _web.open(f"{URL}/api/threads/{ticket}", timeout=8) as r:
            d = json.load(r)
        return {"state": str(d["thread"]["state"]),
                "messages": [{"author": m["author"], "text": str(m.get("text") or "")} for m in d.get("messages") or []]}
    except urllib.error.HTTPError as e:
        raise (_refusal(e) if e.code < 500 else Unavailable(f"idle-code isn't answering (error {e.code})")) from e
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError) as e:
        raise Unavailable("idle-code isn't answering") from e


def link(project: str, ticket: int | None = None) -> str:
    return f"{LINK}/#/{urllib.parse.quote(project)}" + (f"/{ticket}" if ticket else "")
