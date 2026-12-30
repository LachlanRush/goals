"""tagesschau in Einfacher Sprache: the latest episodes, with their transcripts from the subtitles. Weekdays, online
from about 18:00."""
from __future__ import annotations

import html
import json
import logging
import re
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
from array import array
from datetime import datetime
from itertools import accumulate
from math import log10

from . import claude

log = logging.getLogger("goals.news")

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


def sentences(xml: str) -> list[str]:
    """The transcript, a sentence each. What announces a story is always one of its own."""
    lines = [" ".join(" ".join(p.itertext()).split()) for p in ET.fromstring(xml).iter() if p.tag.endswith("}p")]
    text = re.sub(r"\*[^*]*\*", " ", " ".join(lines))
    text = NEXT.sub(lambda m: f"\n{m.group().strip()}\n", text)
    return [s.strip() for s in re.split(r"(?<=[.!?:])\s+|\n", text) if s.strip()]


def captions(xml: str) -> list[dict]:
    """The subtitles with their times: [{start, end (seconds), text}]. Without sounds (* Gong *)."""
    out = []
    for p in (p for p in ET.fromstring(xml).iter() if p.tag.endswith("}p")):
        lines = [""]
        for x in p.iter():
            if x.tag.endswith("}br"):
                lines.append("")
            lines[-1] += f" {x.text or ''} "
        text = "\n".join(t for x in lines if (t := " ".join(re.sub(r"\*[^*]*\*", " ", x).split())))
        try:
            start, end = (_seconds(p.get(k, "")) for k in ("begin", "end"))
        except ValueError:
            continue
        if text and end > start:
            out.append({"start": start, "end": end, "text": text})
    return out


def _seconds(clock: str) -> float:
    h, m, s = clock.split(":")
    return round(int(h) * 3600 + int(m) * 60 + float(s), 3)


def vtt(cues: list[dict]) -> str:
    """Captions as the file a browser's video player reads."""
    clock = lambda s: f"{int(s // 3600):02}:{int(s // 60 % 60):02}:{s % 60:06.3f}"
    return "WEBVTT\n\n" + "\n".join(f"{clock(x['start'])} --> {clock(x['end'])}\n{html.escape(x['text'], quote=False)}\n" for x in cues)


def subtitles(day: str) -> list[dict]:
    """An episode's captions; none once it's no longer on the page (about two weeks)."""
    e = next((e for e in episodes(_get(INDEX)) if e["date"] == day), None)
    return captions(_get(e["subtitles"])) if e else []


STEP, REACH = 0.02, 8   # seconds: how finely the sound is looked at, and how far off the subtitles may be


def late(video: str, cues: list[dict]) -> float:
    """How many seconds behind the video the subtitles are; negative if they're ahead. tagesschau's own are off by an amount
    that's different in every episode (3.5 s ahead to 1.3 s behind). 0 if the sound doesn't clearly say."""
    if not re.match(r"https://[\w.-]+\.ard-mcdn\.de/", video):
        raise Unavailable(f"Unexpected address: {video[:80]}")
    import av
    with tempfile.TemporaryFile() as f:
        try:
            with urllib.request.urlopen(urllib.request.Request(video, headers={"User-Agent": "Mozilla/5.0"}), timeout=30) as r:
                while part := r.read(1 << 20):
                    f.write(part)
                if f.tell() < int(r.headers.get("Content-Length") or 0):
                    raise OSError("it stopped halfway")
        except OSError as e:
            raise Unavailable(f"The video isn't answering ({e})") from e
        f.seek(0)
        try:
            levels = loudness(f)
        except (av.FFmpegError, IndexError) as e:   # it won't be any different the next time
            log.warning("no sound to time the subtitles by in %s: %s", video, e)
            return 0.0
    return behind(levels, cues)


def loudness(file) -> list[float]:
    """How loud a video is, every STEP seconds."""
    import av
    rate = 8000
    n, out, rest = round(rate * STEP), [], array("h")
    with av.open(file) as f:
        mono = av.AudioResampler(format="s16", layout="mono", rate=rate)
        for frame in f.decode(f.streams.audio[0]):
            for x in mono.resample(frame):
                rest.frombytes(bytes(x.planes[0])[:x.samples * 2])
            whole = len(rest) - len(rest) % n
            out += [log10(1 + sum(map(abs, rest[i:i + n])) / n) for i in range(0, whole, n)]
            del rest[:whole]
    return out


def behind(levels: list[float], cues: list[dict]) -> float:
    """The shift at which there's most to hear while a subtitle shows, and so least between them. It has to stand out from all the others."""
    total, reach = [0.0, *accumulate(levels)], round(REACH / STEP)
    upto = lambda seconds, by: total[min(len(levels), max(0, round(seconds / STEP) - by))]
    heard = {by: sum(upto(x["end"], by) - upto(x["start"], by) for x in cues) for by in range(-reach, reach + 1)}
    best = max(heard, key=heard.get)
    usual = sum(heard.values()) / len(heard)
    others = max(v for by, v in heard.items() if abs(by - best) > 1 / STEP)
    if heard[best] - usual <= 2 * (others - usual) or abs(best) == reach:
        log.warning("the subtitles' times can't be checked against the sound")
        return 0.0
    return round(best * STEP, 2)


def announced(said: list[str]) -> list[range]:
    """The stories, by how the presenter announces them (greeting, weather and goodbye left out)."""
    end = next((i for i, s in enumerate(said) if END.search(s)), len(said))
    starts = [i + 1 for i, s in enumerate(said[:end]) if NEXT.fullmatch(s)]
    out = [range(a, b - 1) for a, b in zip(starts, [*starts[1:], end + 1])]
    return [r for r in out if sum(len(said[i].split()) for i in r) > 25] or [range(end)]


SPLIT = {"type": "object", "properties": {"articles": {"type": "array", "minItems": 1, "items": {"type": "object", "properties": {
    "first": {"type": "integer", "description": "The number of its first sentence"},
    "last": {"type": "integer", "description": "The number of its last sentence"},
    "title": {"type": "string", "description": "Its topic in simple German, a noun phrase of at most 5 words, without saying "
                                               "what happened (Ein berühmter Schauspieler, not: Schauspieler gestorben)"}},
    "required": ["first", "last", "title"]}}}, "required": ["articles"]}
SPLITTER = """You get the transcript of a German news programme, one numbered sentence a line. Separate it into its articles, \
in order: each piece of news is one article, from its first sentence to its last.

- The presenter usually announces the next article ("Und nun zur nächsten Nachricht."), but sometimes in other words or not \
at all. Go by what it's about: where the programme turns to another piece of news, a new article starts, even if both are \
about the same person, party or place.
- Explanations, a film, an interview, reactions and background to the same news belong to its article. Don't split those off.
- Leave out the greeting, the announcements, the weather and the goodbye. Every other sentence is in exactly one article."""


def separate(said: list[str]) -> tuple[list[str], list[str]]:
    """(stories, their titles). By Claude, which also finds one that's announced in new words, held to the ones the presenter
    clearly announces. If it can't, or it misses one, by the announcements alone, without titles."""
    known = announced(said)
    try:
        got, _ = claude.run("\n".join(f"{i}. {s}" for i, s in enumerate(said, 1)), system=SPLITTER, schema=SPLIT,
                            model=claude.MARKER, timeout=180)
        found = [range(x["first"] - 1, x["last"]) for x in got["articles"]]
        if why := _wrong(found, known, said):
            raise claude.Failed(why)
        titles = [x["title"].strip() for x in got["articles"]]
    except (claude.Failed, OSError) as e:
        log.warning("articles separated by their announcements only: %s", e)
        found, titles = known, [""] * len(known)
    return [" ".join(said[i] for i in r) for r in found], titles


def _wrong(found: list[range], known: list[range], said: list[str]) -> str:
    """What can't be right about these articles, or ''."""
    if not found or any(not r or r.start < 0 or r.stop > len(said) for r in found) or any(
            a.stop > b.start for a, b in zip(found, found[1:])):
        return "sentences that aren't there, or are in two articles"
    if any(NEXT.fullmatch(said[i]) or END.search(said[i]) for r in found for i in r):
        return "an article that runs on into the next one, or the weather"
    if any(not any(r.start in k for r in found) for k in known):
        return "an announced article is missing"
    return ""


def latest(seen: set[str]) -> dict | None:
    """The newest episode not in `seen` (dates), with its stories. There's none at weekends and on holidays, so then it's
    an earlier one, as far back as the page goes (about two weeks); None when they've all been seen."""
    for e in episodes(_get(INDEX)):
        if e["date"] not in seen:
            stories, titles = separate(sentences(_get(e["subtitles"])))
            log.warning("Tagesschau of %s: %d articles", e["date"], len(stories))   # in the journal, to check a quiz by
            return e | {"stories": stories, "titles": titles}
    return None
