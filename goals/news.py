"""tagesschau in Einfacher Sprache: the latest episodes, with their transcripts from the subtitles. Weekdays, online
from about 18:00."""
from __future__ import annotations

import html
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime

INDEX = "https://www.tagesschau.de/multimedia/sendung/tagesschau_in_einfacher_sprache"

# The sentence that leads to a story: "Und nun zur nächsten Nachricht.", "Darum geht es auch in der nächsten Nachricht."
NEXT = re.compile(r"[^.!?:]*\b(?:ersten|nächsten|letzten) Nachricht\b\s*[:.]?")
END = re.compile(r"(?:Und )?\b(?:(?:jetzt|nun) kommt das Wetter|das waren unsere Nachrichten)", re.I)


class Unavailable(Exception):
    pass


def _get(url: str) -> str:
    if not url.startswith("https://www.tagesschau.de/"):
        raise Unavailable(f"Unexpected address: {url[:80]}")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30) as r:
            return r.read().decode("utf-8", "replace")
    except OSError as e:
        raise Unavailable(f"tagesschau.de isn't answering ({e})") from e


def _find(x, key: str):
    """The first value of `key` anywhere in nested JSON."""
    if isinstance(x, dict):
        if key in x:
            return x[key]
        x = list(x.values())
    if isinstance(x, list):
        for v in x:
            if (got := _find(v, key)) is not None:
                return got
    return None


def episodes(page: str) -> list[dict]:
    """[{date, minutes, about, video, subtitles}], newest first. Episodes without subtitles are left out."""
    out = {}
    for raw in re.findall(r'data-v="([^"]+)"', page):
        try:
            d = json.loads(html.unescape(raw))
        except json.JSONDecodeError:
            continue
        subs, when = _find(d, "subtitles"), _find(d, "broadcastedOnDateTime")
        if not subs or not when:
            continue
        url = _find(subs, "url")
        videos = [s.get("url", "") for m in (_find(d, "streams") or []) for s in m.get("media", [])]
        day = datetime.fromisoformat(re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", when)).date().isoformat()
        if url:
            out.setdefault(day, {"date": day, "minutes": max(1, round((_find(d, "durationSeconds") or 480) / 60)),
                                 "about": _find(d, "synopsis") or "", "subtitles": url,
                                 "video": next((v for v in videos if re.search(r"\.web[lx]+\.h264\.mp4$", v)), "")})
    return sorted(out.values(), key=lambda e: e["date"], reverse=True)


def stories(xml: str) -> list[str]:
    """The transcript, split into its news stories (greeting, weather and goodbye left out)."""
    lines = [" ".join("".join(p.itertext()).split()) for p in ET.fromstring(xml).iter() if p.tag.endswith("}p")]
    text = re.sub(r"\*[^*]*\*", " ", " ".join(lines))
    text = END.split(text)[0]
    return _long(NEXT.split(text)[1:]) or [" ".join(text.split())]


def _long(parts: list[str]) -> list[str]:
    return [" ".join(p.split()) for p in parts if len(p.split()) > 25]


def run_together(kept: list[str]) -> bool:
    """Whether one of these stories is really two, from before `stories` knew how the next one was announced."""
    return any(len(_long(NEXT.split(s))) > 1 for s in kept)


def latest(seen: set[str]) -> dict | None:
    """The newest episode not in `seen` (dates), with its stories. There's none at weekends and on holidays, so then it's
    an earlier one, as far back as the page goes (about two weeks); None when they've all been seen."""
    for e in episodes(_get(INDEX)):
        if e["date"] not in seen:
            return e | {"stories": stories(_get(e["subtitles"]))}
    return None
