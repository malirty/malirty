#!/usr/bin/env python3
"""Render a six-phase contribution calendar from real GitHub data.

The workflow uses the public GitHub profile calendar. --html-file accepts
the same calendar captured locally for visual verification.
No SVG is written until the complete calendar has passed validation.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import heapq
from html.parser import HTMLParser
import itertools
import math
from pathlib import Path
import random
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo


THEMES = {
    "dark": {
        "empty": "#262a2f",
        "levels": ["#262a2f", "#4b5057", "#777e87", "#afb5bd", "#f1f3f5"],
        "text": "#a8adb4",
        "muted": "#737980",
        "rule": "#343940",
        "snake": "#eef0f3",
        "particle": "#dce0e4",
    },
    "light": {
        "empty": "#e9ebee",
        "levels": ["#e9ebee", "#c8ccd1", "#9ba1a8", "#656c75", "#252a30"],
        "text": "#3d434b",
        "muted": "#6f7780",
        "rule": "#d5d9dd",
        "snake": "#3c434c",
        "particle": "#626a73",
    },
}
CELL = 10
STEP = 13
TILE_ROW = 19
TILE_WIDTH = 760
LEFT = 47
TOP = 57
PERIOD = 45.0
MAX_SNAKE_SEGMENTS = 11
INITIAL_SNAKE_SEGMENTS = 3
SNAKE_GAIT_PERIOD = 1.2
SNAKE_VARIANTS = 10
DIRECTIONS = ((1, 0), (0, 1), (-1, 0), (0, -1))
PARTICLES_PER_CELL = 6
PARTICLE_PATTERNS = ("particle-arc", "particle-curl", "particle-wave")
SNAKE_END = 14.45
SNAKE_ENTRY = .48
MIN_SNAKE_STEP = .17
MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
FLOOR_Y = TOP + 6 * STEP + CELL + 15
README_START = "<!-- BEGIN CONTRIBUTION CALENDAR -->"
README_END = "<!-- END CONTRIBUTION CALENDAR -->"


class CalendarHTML(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.days: list[dict] = []
        self.counts: dict[str, int] = {}
        self.tooltip_for: str | None = None
        self.tooltip_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "tool-tip":
            self.tooltip_for = a.get("for")
            self.tooltip_text = []
        if tag != "td":
            return
        if "ContributionCalendar-day" not in (a.get("class") or ""):
            return
        if a.get("data-date") and a.get("data-level") is not None:
            self.days.append({"date": a["data-date"], "level": int(a["data-level"]), "id": a.get("id")})

    def handle_data(self, data: str) -> None:
        if self.tooltip_for:
            self.tooltip_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag != "tool-tip" or not self.tooltip_for:
            return
        value = re.match(r"(No|[0-9][0-9,]*) contributions? on ", "".join(self.tooltip_text).strip())
        if value:
            count = value[1]
            self.counts[self.tooltip_for] = 0 if count == "No" else int(count.replace(",", ""))
        self.tooltip_for = None


def parse_public_html(html: str) -> list[dict]:
    parser = CalendarHTML()
    parser.feed(html)
    if not parser.days:
        raise RuntimeError("No GitHub contribution cells found in HTML")
    for day in parser.days:
        day["count"] = parser.counts.get(day.pop("id"))
    return parser.days


def load_public_html(path: Path) -> list[dict]:
    return parse_public_html(path.read_text(encoding="utf-8"))


def fetch_public_html(user: str, today: dt.date) -> list[dict]:
    params = urllib.parse.urlencode({"from": dt.date(today.year, 1, 1), "to": today})
    request = urllib.request.Request(
        f"https://github.com/users/{urllib.parse.quote(user, safe='')}/contributions?{params}",
        headers={"User-Agent": "malirty-profile-activity", "Cache-Control": "no-cache", "Accept-Language": "en"},
    )
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            html = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"GitHub public calendar returned HTTP {exc.code}") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"GitHub public calendar network error: {exc.reason}") from None
    return parse_public_html(html)


def validate(days: list[dict], today: dt.date) -> list[dict]:
    first = dt.date(today.year, 1, 1)
    first_sunday = first - dt.timedelta(days=(first.weekday() + 1) % 7)
    levels = {}
    for day in days:
        date = dt.date.fromisoformat(day["date"])
        if not first <= date <= today:
            continue
        if date in levels or day["level"] not in range(5):
            raise RuntimeError(f"Invalid or duplicate contribution cell on {date}")
        levels[date] = (day["level"], day.get("count"))
    result = []
    for offset in range((today - first).days + 1):
        date = first + dt.timedelta(days=offset)
        if date not in levels:
            raise RuntimeError(f"GitHub profile calendar is missing {date}")
        week, weekday = divmod((date - first_sunday).days, 7)
        level, count = levels[date]
        result.append({"date": date.isoformat(), "level": level, "count": count, "x": week, "y": weekday})
    return result


def snake_start(variant: int, width: int) -> tuple[int, int, int]:
    """Begin just outside the grid, facing inwards."""
    if width == 1:
        return (0, -1, 1) if variant % 2 == 0 else (0, 7, 3)
    row = (1, 5, 3, 0, 6)[variant // 2]
    return (-1, row, 0) if variant % 2 == 0 else (width, row, 2)


def route(targets: set[tuple[int, int]], width: int, variant: int = 0) -> list[tuple[int, int]]:
    """Visit every active cell using adjacent steps without reversing direction."""
    x, y, heading = snake_start(variant, width)
    dx, dy = DIRECTIONS[heading]
    path = [(x, y), (x + dx, y + dy)]
    x, y = path[-1]
    remaining = set(targets)
    remaining.discard((x, y))
    visits = {(x, y)}
    turn_order = (0, 1, -1) if variant % 2 == 0 else (0, -1, 1)

    while remaining:
        origin = (x, y, heading)
        costs = {origin: 0}
        parents = {}
        tie = itertools.count()
        queue = [(0, next(tie), origin)]
        destination = None
        while queue:
            cost, _, state = heapq.heappop(queue)
            if cost != costs[state]:
                continue
            sx, sy, direction = state
            if (sx, sy) in remaining:
                destination = state
                break
            for turn in turn_order:
                new_direction = (direction + turn) % 4
                dx, dy = DIRECTIONS[new_direction]
                nx, ny = sx + dx, sy + dy
                if not (0 <= nx < width and 0 <= ny < 7):
                    continue
                next_state = (nx, ny, new_direction)
                next_cost = cost + 10 + (2 if turn else 0) + (3 if (nx, ny) in visits else 0)
                if next_cost < costs.get(next_state, float("inf")):
                    costs[next_state] = next_cost
                    parents[next_state] = state
                    heapq.heappush(queue, (next_cost, next(tie), next_state))
        if destination is None:
            raise ValueError("Snake could not reach every contribution")
        segment = []
        state = destination
        while state != origin:
            segment.append(state)
            state = parents[state]
        for x, y, heading in reversed(segment):
            path.append((x, y))
            visits.add((x, y))
            remaining.discard((x, y))

    # Continue in the current direction until the head leaves the calendar.
    dx, dy = DIRECTIONS[heading]
    while 0 <= x < width and 0 <= y < 7:
        x, y = x + dx, y + dy
        path.append((x, y))
    for _ in range(MAX_SNAKE_SEGMENTS):
        x, y = x + dx, y + dy
        path.append((x, y))
    return path


class AnimationTiming:
    def __init__(self, path_length: float) -> None:
        self.snake_end = max(SNAKE_END, SNAKE_ENTRY + (path_length - 2) * MIN_SNAKE_STEP)
        self.duration = PERIOD + self.snake_end - SNAKE_END
        self.css_duration = f"{self.duration:.3f}s"

    def at(self, seconds: float) -> float:
        if seconds <= SNAKE_ENTRY:
            return seconds
        if seconds <= SNAKE_END:
            progress = (seconds - SNAKE_ENTRY) / (SNAKE_END - SNAKE_ENTRY)
            return SNAKE_ENTRY + progress * (self.snake_end - SNAKE_ENTRY)
        return seconds + self.snake_end - SNAKE_END

    def keyframes(self, name: str, frames: list[tuple[float, str]]) -> str:
        frames.sort(key=lambda item: item[0])
        if any(b[0] <= a[0] for a, b in zip(frames, frames[1:])):
            raise ValueError(f"Non-increasing keyframes: {name}")
        return "@keyframes " + name + "{" + "".join(
            f"{self.at(t) / self.duration * 100:.5f}%{{{style}}}" for t, style in frames
        ) + "}"


def transform(dx: float = 0, dy: float = 0, scale: float = 1, scale_y: float | None = None) -> str:
    height = scale if scale_y is None else scale_y
    return f"transform:translate({dx:.2f}px,{dy:.2f}px) scale({scale:.3f},{height:.3f})"


def snake_time(step: int, path_length: int) -> float:
    return 0.0 if step == 0 else SNAKE_ENTRY + (SNAKE_END - SNAKE_ENTRY) * (step - 1) / (path_length - 2)


def landing_positions(slots: list[tuple[int, int]], floor_y: int = FLOOR_Y) -> dict[tuple[int, int], float]:
    floor = floor_y - CELL / 2
    columns = itertools.groupby(sorted(slots, key=lambda cell: (cell[0], -cell[1])), key=lambda cell: cell[0])
    return {cell: floor - rank * (CELL + 1) for _, column in columns for rank, cell in enumerate(column)}


def particle_keyframes(timing: AnimationTiming) -> list[str]:
    hidden = "opacity:0;transform:translate(0,0) scale(.28)"
    paths = {
        "particle-arc": [
            (27.8, "opacity:.96;transform:translate(calc(var(--x)*.35),calc(var(--y)*.26 - 4px)) scale(1)"),
            (28.95, "opacity:.88;transform:translate(var(--x),calc(var(--y) - 8px)) scale(.88)"),
            (30.45, "opacity:.69;transform:translate(calc(var(--x)*.78),calc(var(--y)*.66 + 8px)) scale(.66)"),
        ],
        "particle-curl": [
            (28.02, "opacity:.94;transform:translate(calc(var(--x)*.24 - var(--y)*.68),calc(var(--y)*.24 + var(--x)*.68)) scale(.96)"),
            (29.12, "opacity:.87;transform:translate(calc(var(--x)*.75),calc(var(--y)*.75)) scale(.84)"),
            (30.43, "opacity:.67;transform:translate(calc(var(--x)*.43 + var(--y)*.44),calc(var(--y)*.43 - var(--x)*.44)) scale(.70)"),
        ],
        "particle-wave": [
            (28.13, "opacity:.92;transform:translate(calc(var(--x)*.5),calc(var(--y)*.19 + 7px)) scale(.94)"),
            (29.38, "opacity:.85;transform:translate(calc(var(--x)*.92),calc(var(--y)*.53 - 6px)) scale(.78)"),
            (30.83, "opacity:.65;transform:translate(calc(var(--x)*.46),calc(var(--y)*.25 + 5px)) scale(.67)"),
        ],
    }
    return [timing.keyframes(name, [
        (0, hidden), (27.49, hidden + ";animation-timing-function:ease-out"),
        *points,
        (32.57, hidden), (45, hidden),
    ]) for name, points in paths.items()]


def render(days: list[dict], theme: str, variant: int = 0) -> str:
    th = THEMES[theme]
    width = max(d["x"] for d in days) + 1
    filled = [d for d in days if d["level"]]
    filled_index = {(d["x"], d["y"]): i for i, d in enumerate(filled)}
    targets = {(d["x"], d["y"]) for d in filled}
    path = route(targets, width, variant)
    timing = AnimationTiming(len(path))
    duration = timing.css_duration
    keyframes = timing.keyframes
    if not targets.issubset(path):
        raise ValueError("Snake route missed a contribution")
    cells = {(d["x"], d["y"]) for d in days}
    contact = {}
    # Every calendar square the head crosses disappears, including empty days.
    for i, p in enumerate(path):
        if p in cells and p not in contact:
            contact[p] = i
    seed_material = f"variant:{variant};" + ";".join(f"{d['date']}:{d['level']}" for d in days)
    rng = random.Random(int(hashlib.sha256(seed_material.encode()).hexdigest()[:16], 16))
    slots = [(d["x"], d["y"]) for d in filled]
    landing = landing_positions(slots)
    shuffled = slots[:]
    rng.shuffle(shuffled)
    if len(slots) > 1 and shuffled == slots:
        shuffled = shuffled[1:] + shuffled[:1]

    gait = (
        (1.08, 2, 0), (1.12, -4, -.3), (1.07, 6, .4),
        (1.13, -2, .6), (1.10, 4, -.6), (1.16, -5, 0),
        (1.09, 7, .3), (1.14, 2, -.5), (1.11, -7, .2),
        (1.18, 0, -.4),
    )[variant]
    peak, rotation, bob = gait
    css = [
        "text{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif}",
        ".mono{font-family:ui-monospace,SFMono-Regular,Consolas,monospace}",
        f".snake-window{{animation:snake-visible {duration} linear infinite}}",
        f".floor{{animation:floor {duration} linear infinite}}",
        keyframes("floor", [(0, "opacity:0"), (21, "opacity:0"), (21.42, "opacity:.72"),
                            (24.15, "opacity:.72"), (25.30, "opacity:0"), (45, "opacity:0")]),
        keyframes("snake-visible", [(0, "opacity:1"), (14.8, "opacity:1"),
                                    (15, "opacity:0"), (45, "opacity:0")]),
        f".snake-gait{{animation:snake-gait {SNAKE_GAIT_PERIOD:g}s ease-in-out infinite}}",
        "@keyframes snake-gait{0%,100%{transform:scale(1) rotate(0deg)}"
        f"25%{{transform:translateY({bob:.1f}px) scale(1.03) rotate({-rotation}deg)}}"
        f"50%{{transform:translateY({-bob:.1f}px) scale({peak:.2f}) rotate({rotation}deg)}}"
        f"75%{{transform:scale(1.02) rotate({-rotation / 2:g}deg)}}}}",
        f".particle{{animation:var(--path) {duration} linear infinite;animation-delay:var(--delay)}}",
        *particle_keyframes(timing),
        "@media (prefers-reduced-motion:reduce){*{animation:none!important}}",
    ]
    empty_cells = []
    active_cells = []
    particles = []
    for day in days:
        x, y, level = day["x"], day["y"], day["level"]
        cx, cy = LEFT + x * STEP + CELL / 2, TOP + y * STEP + CELL / 2
        color = th["levels"][level]
        attributes = f'data-date="{day["date"]}" data-level="{level}"'
        if level == 0:
            if (x, y) in contact:
                eat = snake_time(contact[(x, y)], len(path))
                restore_start = 15.05 + rng.uniform(0, 4.45)
                restore_end = min(20.95, restore_start + rng.uniform(.35, 1.20))
                name = f"e{x}_{y}"
                css.append(f".{name}{{animation:{name} {duration} linear infinite}}")
                css.append(keyframes(name, [
                    (0, "opacity:1"), (max(.001, eat - .015), "opacity:1"),
                    (eat + .10, "opacity:0"), (15, "opacity:0"),
                    (restore_start, "opacity:0"), (restore_end, "opacity:1"),
                    (45, "opacity:1"),
                ]))
                empty_cells.append(f'<rect {attributes} class="{name}" x="{cx-5:g}" y="{cy-5:g}" width="10" height="10" rx="2.4" fill="{color}"/>')
            else:
                empty_cells.append(f'<rect {attributes} x="{cx-5:g}" y="{cy-5:g}" width="10" height="10" rx="2.4" fill="{color}"/>')
            continue
        index = filled_index[(x, y)]
        eat = snake_time(contact[(x, y)], len(path))
        restore_start = 15.05 + rng.uniform(0, 4.45)
        restore_end = min(20.95, restore_start + rng.uniform(.35, 1.20))
        phase = rng.uniform(0, 1.0)
        css.append(f".c{index}{{animation:v{index} {duration} linear infinite,m{index} {duration} ease-in-out infinite}}")
        css.append(keyframes(f"v{index}", [
            (0, "opacity:1"), (max(.001, eat - .015), "opacity:1"),
            (eat + .10, "opacity:0"), (15, "opacity:0"),
            (restore_start, "opacity:0"), (restore_end, "opacity:1"),
            (27, "opacity:1"), (27.35, "opacity:0"),
            (32.65, "opacity:0"), (33, "opacity:1"),
            (39, "opacity:1"), (40 + phase, "opacity:.77"),
            (42 + phase, "opacity:1"), (43.5 + phase / 2, "opacity:.90"),
            (45, "opacity:1"),
        ]))
        drop = landing[(x, y)] - cy
        release = 21.06 + (6 - y) * .097 + .09 * math.sin(x * .42) + .09
        gravity = 205
        impact = release + math.sqrt(2 * drop / gravity)
        bounce_height = min(8, drop * .10)
        bounce_time = math.sqrt(2 * bounce_height / gravity)
        rebound = impact + .065 + bounce_time
        settle = rebound + bounce_time
        return_start = 24.05 + y * .095 + .1 * (x % 4)
        return_end = 26.15 + y * .075
        accelerate = ";animation-timing-function:cubic-bezier(.333,0,.667,.333)"
        brake = ";animation-timing-function:cubic-bezier(.333,.667,.667,1)"
        other_x, other_y = shuffled[index]
        dx, dy = (other_x - x) * STEP, (other_y - y) * STEP
        shuffle_delay = rng.uniform(0, .75)
        css.append(keyframes(f"m{index}", [
            (0, transform()),
            (release, transform() + accelerate),
            (impact, transform(0, drop, 1.08, .84)),
            (impact + .065, transform(0, drop) + brake),
            (rebound, transform(0, drop - bounce_height) + accelerate),
            (settle, transform(0, drop)),
            (return_start, transform(0, drop) + ";animation-timing-function:cubic-bezier(.62,0,.31,1)"),
            (return_end, transform()), (27, transform()),
            (33, transform()), (33 + shuffle_delay, transform()),
            (35.7 + shuffle_delay / 3, transform(dx, dy, .93)),
            (36.8, transform(dx, dy, .93)), (39, transform()),
            (40 + phase, transform(scale=1.09)),
            (42 + phase, transform()),
            (43.5 + phase / 2, transform(scale=1.04)),
            (45, transform()),
        ]))
        active_cells.append(
            f'<g transform="translate({cx:g} {cy:g})"><g class="c{index}">'
            f'<rect {attributes} x="-5" y="-5" width="10" height="10" rx="2.4" fill="{color}"/>'
            '</g></g>'
        )
        particle_count = PARTICLES_PER_CELL + min(4, max(0, 8 - len(filled)))
        angles = rng.uniform(0, math.tau)
        dots = []
        for dot in range(particle_count):
            angle = angles + math.tau * dot / particle_count + rng.uniform(-.13, .13)
            distance = rng.uniform(17, 43) if dot % 3 == 0 else rng.uniform(8, 27)
            px, py = math.cos(angle) * distance, math.sin(angle) * distance * .84
            radius = rng.uniform(.48, .83) if dot % 3 else rng.uniform(.91, 1.30)
            color = th["particle"] if dot % 3 else th["levels"][max(2, level)]
            pattern = PARTICLE_PATTERNS[(dot + x // 4 + y + variant) % len(PARTICLE_PATTERNS)]
            wave_offset = .26 * (1 - x / max(1, width - 1))
            delay = wave_offset + rng.uniform(0, .13)
            dots.append(f'<circle class="particle" r="{radius:.2f}" fill="{color}" opacity="0" '
                        f'style="--x:{px:.2f}px;--y:{py:.2f}px;--delay:-{delay:.3f}s;--path:{pattern}"/>')
        particles.append(f'<g transform="translate({cx:g} {cy:g})">' + "".join(dots) + '</g>')

    # The trail starts outside the clip. Each piece follows the head through the same edge.
    contact_steps = sorted(contact.values())
    snake_count = min(MAX_SNAKE_SEGMENTS, len(contact_steps) + INITIAL_SNAKE_SEGMENTS)
    start_x, start_y, start_heading = snake_start(variant, width)
    initial_dx, initial_dy = DIRECTIONS[start_heading]
    trail = [(start_x - n * initial_dx, start_y - n * initial_dy)
             for n in (3, 2, 1)] + path
    snake_parts = []
    for segment in range(snake_count - 1, -1, -1):
        name = f"snake-move{segment}"
        css.append(f".{name}{{animation:{name} {duration} linear infinite}}")
        frames = []
        for i in range(len(path)):
            x, y = trail[max(0, INITIAL_SNAKE_SEGMENTS + i - segment)]
            t = snake_time(i, len(path))
            frames.append((t, transform(LEFT + x * STEP + 5, TOP + y * STEP + 5)))
        frames.append((45, frames[-1][1]))
        css.append(keyframes(name, frames))
        grow = f"snake-grow{segment}"
        if segment == 0:
            opacity = 1.0
        elif segment == 1:
            opacity = .55
        else:
            opacity = max(.08, .30 * .83 ** (segment - 2))
        if segment < INITIAL_SNAKE_SEGMENTS:
            growth_frames = [(0, f"opacity:{opacity:.3f}"),
                             (14.8, f"opacity:{opacity:.3f}"),
                             (15, "opacity:0"), (45, "opacity:0")]
        else:
            unlock = snake_time(contact_steps[segment - INITIAL_SNAKE_SEGMENTS], len(path))
            unlock = max(.01, unlock)
            growth_frames = [(0, "opacity:0"), (unlock, "opacity:0"),
                             (min(unlock + .18, 14.75), f"opacity:{opacity:.3f}"),
                             (14.8, f"opacity:{opacity:.3f}"),
                             (15, "opacity:0"), (45, "opacity:0")]
        css.append(keyframes(grow, growth_frames))
        animation = f"{grow} {duration} ease-out infinite"
        if segment == 0:
            bites = [(0, "transform:scale(1)")]
            for index in sorted(set(contact.values())):
                at = snake_time(index, len(path))
                before = at - snake_time(index - 1, len(path))
                after = snake_time(index + 1, len(path)) - at
                bites.append((at - before * .2, "transform:scale(1)"))
                bites.append((at, f"transform:scale({1.12 + .006 * variant:.3f})"))
                bites.append((at + after * .4, "transform:scale(1)"))
            bites.extend([(15, "transform:scale(1)"), (45, "transform:scale(1)")])
            css.append(keyframes("snake-head-size", bites))
            animation += f",snake-head-size {duration} ease-in-out infinite"
        css.append(f".snake-piece{segment}{{animation:{animation}}}")
        size = max(2.8, 10 - .72 * segment)
        offset = -size / 2
        gait_delay = 0 if segment == 0 else -(SNAKE_GAIT_PERIOD - .05 * segment)
        snake_parts.append(
            f'<g class="{name}"><g class="snake-gait" style="animation-delay:{gait_delay:.2f}s">'
            f'<rect class="snake-piece{segment}" '
            f'x="{offset:.2f}" y="{offset:.2f}" width="{size:.2f}" height="{size:.2f}" '
            f'rx="{min(1.8, size * .18):.2f}" fill="{th["snake"]}" opacity="0"/></g></g>'
        )
    snake = "".join(snake_parts)

    months = []
    previous_month = None
    for day in days:
        date = dt.date.fromisoformat(day["date"])
        month = (date.year, date.month)
        if month != previous_month:
            months.append((day["x"], MONTHS[date.month - 1]))
            previous_month = month
    labels = "".join(
        f'<text x="{LEFT+x*STEP}" y="49" font-size="9" letter-spacing="1.3" fill="{th["muted"]}">{escape(month)}</text>'
        for x, month in months
    )
    labels += "".join(
        f'<text x="37" y="{TOP+y*STEP+8}" text-anchor="end" font-size="9" fill="{th["muted"]}">{label}</text>'
        for y, label in ((1, "M"), (3, "W"), (5, "F"))
    )
    header_year = days[0]["date"][:4]
    if not days[-1]["date"].endswith("-12-31"):
        header_year += " · YEAR TO DATE"
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="171" '
        'viewBox="0 0 800 171" role="img" aria-labelledby="title desc">'
        '<title id="title">GitHub contribution activity</title>'
        f'<desc id="desc">Real contribution calendar for malirty, {escape(days[0]["date"])} to '
        f'{escape(days[-1]["date"])}. An animation moves through snake, random restore, '
        f'gravity, particles, shuffle, and pulse phases. Snake route {variant + 1} of 10.</desc>'
        '<style>' + "".join(css) + '</style>'
        f'<text x="47" y="21" font-size="13" font-weight="650" letter-spacing="1.1" fill="{th["text"]}">CONTRIBUTION ACTIVITY</text>'
        f'<text class="mono" x="755" y="21" text-anchor="end" font-size="10" letter-spacing="1.1" fill="{th["muted"]}">{header_year}</text>'
        f'<path d="M47 29H755" stroke="{th["rule"]}" stroke-width="1"/>'
        f'<path class="floor" d="M{LEFT} {FLOOR_Y}H{LEFT + (width - 1) * STEP + CELL}" '
        f'stroke="{th["rule"]}" stroke-width="1" opacity="0"/>'
        f'<defs><clipPath id="snake-grid"><rect x="{LEFT}" y="{TOP}" '
        f'width="{(width - 1) * STEP + CELL}" height="{6 * STEP + CELL}"/></clipPath>'
        '<clipPath id="particle-field"><rect x="40" y="53" width="730" height="118"/></clipPath></defs>'
        + labels + "".join(empty_cells) + "".join(active_cells)
        + '<g clip-path="url(#particle-field)">' + "".join(particles) + '</g>'
        + '<g class="snake-window" opacity="0" clip-path="url(#snake-grid)">' + snake + '</g>'
        + '</svg>\n'
    )


def render_atlas(days: list[dict], variant: int) -> str:
    """Keep all tile views on one shared animation clock with lightweight SVG geometry."""
    width = days[-1]["x"] + 1
    height = TOP + 6 * TILE_ROW + CELL + 32
    floor = height - 17
    filled = [day for day in days if day["level"]]
    slots = [(day["x"], day["y"]) for day in filled]
    landings = landing_positions(slots, floor)
    route_cells = route(set(slots), width, variant)

    def center(x, y):
        return LEFT + x * STEP + 5, TOP + y * TILE_ROW + 5

    def path_data(cells):
        return "M" + " L".join(f"{x} {y}" for x, y in map(lambda cell: center(*cell), cells))

    def length(cells):
        return sum(abs(x1 - x2) * STEP + abs(y1 - y2) * TILE_ROW
                   for (x1, y1), (x2, y2) in zip(cells, cells[1:]))

    head_length = length(route_cells)
    entry_length = length(route_cells[:2])
    timing = AnimationTiming(2 + (head_length - entry_length) / STEP)
    duration = timing.css_duration
    frames = timing.keyframes
    start_x, start_y, heading = snake_start(variant, width)
    dx, dy = DIRECTIONS[heading]
    lead_in = MAX_SNAKE_SEGMENTS - 1
    trail = [(start_x - i * dx, start_y - i * dy) for i in range(lead_in, 0, -1)] + route_cells
    trail_length = length(trail)
    unit = STEP if dx else TILE_ROW

    def palette(theme):
        colors = THEMES[theme]
        props = {name: color for name, color in colors.items() if name != "levels"}
        props.update({f"l{i}": color for i, color in enumerate(colors["levels"])})
        return ":root{" + "".join(f"--{name}:{color};" for name, color in props.items()) + "}"

    css = [
        palette("light"), "@media (prefers-color-scheme:dark){" + palette("dark") + "}",
        "text{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif}",
        f".trace{{animation:trace {duration} linear infinite}}",
        frames("trace", [(0, "stroke-dashoffset:100;opacity:1"),
                         (SNAKE_ENTRY, f"stroke-dashoffset:{100 * (1 - entry_length / head_length):.5f};opacity:1"),
                         (SNAKE_END, "stroke-dashoffset:0;opacity:1"), (15, "opacity:1"),
                         (20.95, "opacity:0"), (45, "opacity:0")]),
        f'.snake{{animation:snake-visible {duration} linear infinite}}',
        frames("snake-visible", [(0, "opacity:1"), (SNAKE_END, "opacity:1"),
                                 (15, "opacity:0"), (45, "opacity:0")]),
        f".rest{{animation:rest {duration} linear infinite}}",
        frames("rest", [(0, "opacity:1"), (21.12, "opacity:1"), (21.25, "opacity:0"),
                        (38.8, "opacity:0"), (39, "opacity:1"), (45, "opacity:1")]),
        f".floor{{animation:floor {duration} linear infinite}}",
        frames("floor", [(0, "opacity:0"), (21, "opacity:0"), (21.45, "opacity:.72"),
                         (24.3, "opacity:.72"), (25.6, "opacity:0"), (45, "opacity:0")]),
        f".tile{{animation:tiles {duration} linear infinite}}",
        frames("tiles", [
            (0, "opacity:0;d:var(--home);transform:none"), (21.24, "opacity:0;d:var(--home);transform:none"),
            (21.4, "opacity:1;d:var(--home);transform:none;animation-timing-function:cubic-bezier(.333,0,.667,.333)"),
            (22.24, "opacity:1;d:var(--land);transform:none;animation-timing-function:ease-out"),
            (22.49, "opacity:1;d:var(--land);transform:translateY(-4px)"),
            (22.77, "opacity:1;d:var(--land);transform:none"),
            (24.3, "opacity:1;d:var(--land);transform:none;animation-timing-function:ease-in-out"),
            (26.25, "opacity:1;d:var(--home);transform:none"), (27.10, "opacity:1;d:var(--home)"),
            (27.47, "opacity:0;d:var(--home)"), (32.72, "opacity:0;d:var(--home)"),
            (33.15, "opacity:1;d:var(--home);animation-timing-function:ease-in-out"),
            (35.80, "opacity:1;d:var(--shuffled);animation-timing-function:ease-in-out"),
            (38.85, "opacity:1;d:var(--home)"), (39.1, "opacity:0;d:var(--home)"), (45, "opacity:0;d:var(--home)"),
        ]),
        f".spray{{animation-name:var(--path);animation-duration:{duration};animation-iteration-count:infinite;"
        "animation-delay:var(--delay);animation-timing-function:ease-in-out;transform-origin:400px 110px}",
        "@media (prefers-reduced-motion:reduce){*{animation:none!important}}",
    ]
    for name, shapes in {
        "arc": ("translate(3px,-4px)", "translate(8px,-9px)", "translate(11px,4px)"),
        "curl": ("rotate(1deg)", "rotate(-2deg)", "rotate(1.8deg)"),
        "wave": ("translate(-5px,4px)", "translate(7px,-5px)", "translate(1px,2px)"),
    }.items():
        css.append(frames(name, [(0, "opacity:0;transform:none"), (27.5, "opacity:0;transform:none"),
                                 (28.1, f"opacity:.9;transform:{shapes[0]}"),
                                 (29.3, f"opacity:.82;transform:{shapes[1]}"),
                                 (30.7, f"opacity:.62;transform:{shapes[2]}"),
                                 (32.6, "opacity:0;transform:none"), (45, "opacity:0;transform:none")]))

    shape_paths = [[] for _ in range(5)]
    for day in days:
        x, y = center(day["x"], day["y"])
        shape_paths[day["level"]].append(f"M{x - 5} {y - 5}h10v10h-10z")
    cells = [f'<path d="{"".join(parts)}" fill="var(--l{level})" class="{"rest" if level else "base"}"/>'
             for level, parts in enumerate(shape_paths) if parts]
    rng = random.Random(sum(day["level"] for day in days) + variant)
    shuffled = slots[:]
    rng.shuffle(shuffled)
    motions = [([], [], []) for _ in range(5)]
    dots = {pattern: [] for pattern in ("arc", "curl", "wave")}

    def square(x, y):
        return f"M{x - 5:g} {y - 5:g}h10v10h-10z"

    for index, day in enumerate(filled):
        col, row = slots[index]
        x, y = center(col, row)
        destination = center(*shuffled[index])
        home, landing, shuffled_tiles = motions[day["level"]]
        home.append(square(x, y))
        landing.append(square(x, landings[(col, row)]))
        shuffled_tiles.append(square(*destination))
        for dot in range(PARTICLES_PER_CELL):
            pattern = ("arc", "curl", "wave")[(col // 4 + row + variant + dot) % 3]
            dots[pattern].append(f"M{x + rng.randint(-16, 16)} {y + rng.randint(-13, 13)}h1v1h-1z")

    moved = []
    for level, (home, landing, shuffled_tiles) in enumerate(motions):
        if home:
            key_paths = ";".join(f"--{name}:path('{''.join(parts)}')" for name, parts in
                                 zip(("home", "land", "shuffled"), (home, landing, shuffled_tiles)))
            moved.append(f'<path class="tile" fill="var(--l{level})" opacity="0" style="{key_paths}"/>')
    particles = [f'<path class="spray" d="{"".join(parts)}" fill="var(--particle)" opacity="0" '
                 f'style="--path:{name};--delay:-{i * .11:.2f}s"/>'
                 for i, (name, parts) in enumerate(dots.items()) if parts]

    snake = []
    snake_times = f"0;{timing.at(SNAKE_ENTRY) / timing.duration:.7f};{timing.snake_end / timing.duration:.7f};1"
    for segment in reversed(range(min(MAX_SNAKE_SEGMENTS, max(INITIAL_SNAKE_SEGMENTS, len(filled) + 3)))):
        start = (lead_in - segment) * unit
        end = trail_length - segment * unit
        size = max(3, 10 - .67 * segment)
        opacity = 1 if segment == 0 else .65 * .77 ** (segment - 1)
        positions = ";".join(f"{point / trail_length:.7f}" for point in (start, start + entry_length, end, end))
        snake.append(f'<g><animateMotion dur="{duration}" repeatCount="indefinite" calcMode="linear" '
                     f'keyTimes="{snake_times}" keyPoints="{positions}"><mpath href="#snake-route"/></animateMotion>'
                     f'<rect x="{-size / 2:.2f}" y="{-size / 2:.2f}" width="{size:.2f}" height="{size:.2f}" '
                     f'rx="1.4" fill="var(--snake)" opacity="{opacity:.3f}"/></g>')
    months = []
    for day in days:
        if day["date"].endswith("-01"):
            month = int(day["date"][5:7])
            months.append(f'<text x="{LEFT + day["x"] * STEP}" y="49" fill="var(--muted)">{MONTHS[month - 1]}</text>')
    weekdays = [f'<text x="29" y="{TOP + row * TILE_ROW + 8}" fill="var(--muted)">{label}</text>'
                for row, label in ((1, "M"), (3, "W"), (5, "F"))]
    year = days[0]["date"][:4]
    width_px = (width - 1) * STEP + CELL
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{TILE_WIDTH}" height="{height}" viewBox="0 0 {TILE_WIDTH} {height}">'
        + '<style>' + "".join(css) + f'</style><defs><path id="snake-route" d="{path_data(trail)}"/>'
        f'<mask id="eaten" maskUnits="userSpaceOnUse" x="0" y="0" width="{TILE_WIDTH}" height="{height}">'
        f'<rect width="{TILE_WIDTH}" height="{height}" fill="white"/>'
        f'<path d="{path_data(route_cells)}" class="trace" pathLength="100" fill="none" stroke="black" '
        'stroke-width="11" stroke-dasharray="100" stroke-dashoffset="100"/></mask>'
        f'<clipPath id="grid"><rect x="{LEFT}" y="{TOP}" width="{width_px}" height="{6 * TILE_ROW + CELL}"/></clipPath></defs>'
        f'<text x="{LEFT}" y="21" font-size="13" font-weight="650" letter-spacing="1.1" fill="var(--text)">CONTRIBUTION ACTIVITY</text>'
        f'<text x="755" y="21" text-anchor="end" font-size="10" fill="var(--muted)">{year}</text>'
        f'<path d="M{LEFT} 29H755" stroke="var(--rule)"/><g font-size="9">' + "".join(months + weekdays) + '</g>'
        f'<path class="floor" opacity="0" d="M{LEFT} {floor}h{width_px}" stroke="var(--rule)"/>'
        + '<g mask="url(#eaten)">' + "".join(cells) + '</g>' + "".join(moved) + "".join(particles)
        + '<g clip-path="url(#grid)" class="snake" opacity="0">' + "".join(snake) + '</g></svg>'
    )


def render_tiled_year(days: list[dict], user: str, variant: int, *, current: bool) -> tuple[str, dict[str, str]]:
    year = days[0]["date"][:4]
    width = days[-1]["x"] + 1
    coordinates = {(day["x"], day["y"]): day for day in days}
    rows = [[] for _ in range(7)]
    footer = []
    account = urllib.parse.quote(user, safe="")
    base = f"https://raw.githubusercontent.com/{account}/{account}/refs/heads/output"
    filename = f"activity-{year}-tiles.svg"

    def tile(x: int, y: int, w: int, h: int, title: str = "") -> str:
        tooltip = f' title="{escape(title)}"' if title else ""
        loading = "" if current else ' loading="lazy"'
        return (f'<picture><img src="{base}/{filename}#svgView(viewBox({x},{y},{w},{h}))" width="{w}" height="{h}" '
                f'align="top" alt=""{loading}{tooltip}/></picture>')

    top = tile(0, 0, TILE_WIDTH, TOP)
    for row, cells in enumerate(rows):
        y = TOP + row * TILE_ROW
        cells.append(tile(0, y, LEFT, TILE_ROW))
        for col in range(width):
            day = coordinates.get((col, row))
            title = ""
            if day:
                date = dt.date.fromisoformat(day["date"])
                count = day["count"]
                if count is None or (count == 0) != (day["level"] == 0):
                    raise RuntimeError(f"GitHub profile calendar lacks a valid count for {date}")
                unit = "contribution" if count == 1 else "contributions"
                title = f"{date.day} {date:%B %Y} · {count:,} {unit}"
            cells.append(tile(LEFT + col * STEP, y, STEP, TILE_ROW, title))
        edge = LEFT + width * STEP
        if edge < TILE_WIDTH:
            cells.append(tile(edge, y, TILE_WIDTH - edge, TILE_ROW))
    footer.append(tile(0, TOP + 7 * TILE_ROW, TILE_WIDTH, CELL + 32 - TILE_ROW))

    lines = [top, *("".join(cells) for cells in rows), "".join(footer)]
    opened = " open" if current else ""
    markup = (f'<details name="profile-activity-year"{opened}>\n<summary>{year}</summary>\n'
              '<pre>' + "\n".join(lines) + '</pre>\n</details>')
    return markup, {filename: render_atlas(days, variant)}


def updated_readme(text: str, sections: list[str]) -> str:
    begin, start, rest = text.partition(README_START)
    _, end, after = rest.partition(README_END)
    if not start or not end or README_START in rest or README_END in after:
        raise RuntimeError("Expected one contribution calendar block in README")
    return begin + start + "\n\n" + "\n\n".join(sections) + "\n\n" + end + after


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user", default="malirty")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--html-file", type=Path, help="local GitHub public-calendar HTML for visual QA")
    parser.add_argument("--year", type=int, action="append", help="render this calendar year; may be repeated")
    parser.add_argument("--readme", type=Path, help="update the calendar block in this README with interactive tiles")
    parser.add_argument("--variant", type=int, choices=range(SNAKE_VARIANTS),
                        help="snake route 0-9; defaults to a new route each Kyiv calendar day")
    args = parser.parse_args()
    today = dt.datetime.now(ZoneInfo("Europe/Kyiv")).date()
    years = list(dict.fromkeys(args.year or [today.year]))
    if any(year < 1 or year > today.year for year in years):
        parser.error("--year must be a current or past calendar year")
    if args.html_file and len(years) != 1:
        parser.error("--html-file only supports one calendar year")
    try:
        graphics = {}
        sections = []
        for year in years:
            end = min(today, dt.date(year, 12, 31))
            variant = args.variant if args.variant is not None else end.toordinal() % SNAKE_VARIANTS
            raw_days = load_public_html(args.html_file) if args.html_file else fetch_public_html(args.user, end)
            days = validate(raw_days, end)
            for theme in THEMES:
                svg = render(days, theme, variant)
                if args.year:
                    graphics[f"activity-{year}-{theme}.svg"] = svg
                if year == today.year:
                    graphics[f"activity-{theme}.svg"] = svg
            if args.readme:
                markup, tiles = render_tiled_year(days, args.user, variant, current=year == today.year)
                sections.append(markup)
                graphics.update(tiles)
            print(f"Rendered {year}: {len(days)} real days, {sum(d['level'] > 0 for d in days)} active cells, "
                  f"snake route {variant + 1}/10")
        # Parsing before writing catches invalid XML and keeps prior files intact.
        import xml.etree.ElementTree as ET
        for svg in graphics.values():
            ET.fromstring(svg)
        if args.readme:
            readme = updated_readme(args.readme.read_text(encoding="utf-8"), sections)
        args.output.mkdir(parents=True, exist_ok=True)
        for filename, svg in graphics.items():
            target = args.output / filename
            temporary = target.with_suffix(".svg.tmp")
            temporary.write_text(svg, encoding="utf-8")
            temporary.replace(target)
        if args.readme:
            temporary = args.readme.with_suffix(".md.tmp")
            temporary.write_text(readme, encoding="utf-8")
            temporary.replace(args.readme)
        return 0
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"Activity generation stopped: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
