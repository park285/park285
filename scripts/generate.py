#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import os
import subprocess
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

USERNAME = "park285"
DISPLAY_NAME = "kapu"
TAGLINE = "Reproducing edge cases and shipping upstream fixes."
BLOG_URL = "https://blog.holoshi.com"
OSS_URL = "https://blog.holoshi.com/oss/"
RSS_URL = "https://blog.holoshi.com/rss.xml"
MERGED_PRS_URL = (
    f"https://github.com/pulls?q=is%3Apr+author%3A{USERNAME}+-user%3A{USERNAME}+is%3Amerged"
)

GRAPHQL_URL = "https://api.github.com/graphql"
USER_AGENT = f"{USERNAME}-profile-generator/1.0"
CARD_WIDTH = 404

SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, 'Liberation Mono', monospace"

THEMES: dict[str, dict[str, str]] = {
    "light": {
        "canvas": "#ffffff",
        "fg": "#111113",
        "fg2": "#24292f",
        "muted": "#4b515c",
        "subtle": "#6e7681",
        "border": "#cfd6df",
        "divider": "#dfe4ec",
        "track": "#ebeff5",
        "orbit": "#c5ccd8",
        "orbit_inner": "#aeb7c7",
        "radial": "#d5dbe6",
        "tick": "#a5aebf",
        "accent": "#525ac7",
        "accent_soft": "#6f77d8",
        "accent_hi": "#a8aeff",
        "flare": "#343ba6",
        "gold_fill": "#c99b1e",
        "lang_1": "#525ac7",
        "lang_2": "#30353e",
        "lang_3": "#7d8594",
        "lang_4": "#b8c0cd",
        "issue_bar": "#a8b1bf",
    },
    "dark": {
        "canvas": "#0d1117",
        "fg": "#f0f4f8",
        "fg2": "#cfd7e0",
        "muted": "#939da8",
        "subtle": "#747e8a",
        "border": "#303741",
        "divider": "#232932",
        "track": "#1a2028",
        "orbit": "#333c48",
        "orbit_inner": "#414c5c",
        "radial": "#252c37",
        "tick": "#4d5868",
        "accent": "#858eff",
        "accent_soft": "#767ee6",
        "accent_hi": "#cdd1ff",
        "flare": "#cdd1ff",
        "gold_fill": "#dec066",
        "lang_1": "#858eff",
        "lang_2": "#a3acb8",
        "lang_3": "#67707d",
        "lang_4": "#424b57",
        "issue_bar": "#5b6572",
    },
}

ORBIT_PERIOD = 12.0

ORBIT_SLOTS: list[tuple[float, int, str]] = [
    (48.0, -50, "start"),
    (48.0, 50, "start"),
    (48.0, 130, "end"),
    (48.0, -130, "end"),
    (96.0, 0, "start"),
    (96.0, 180, "end"),
    (96.0, -60, "start"),
    (96.0, 120, "end"),
]

ANIM_CSS = """
  <style>
    @keyframes orbitDrift {
      from { stroke-dashoffset: 0; }
      to   { stroke-dashoffset: -49; }
    }
    @keyframes coreSpin {
      to { transform: rotate(-360deg); }
    }
    @keyframes starShimmer {
      0%, 100% { opacity: 1; }
      50%      { opacity: 0.6; }
    }
    @keyframes antBreathe {
      0%, 100% { opacity: 1; }
      50%      { opacity: 0.42; }
    }
    @keyframes glint {
      0%        { transform: translateX(-150px); }
      30%, 100% { transform: translateX(420px); }
    }
    @keyframes dotPing {
      0%        { opacity: 0.55; transform: scale(1); }
      32%, 100% { opacity: 0; transform: scale(3.4); }
    }
    @keyframes fadeIn {
      from { opacity: 0; }
    }
    @keyframes popIn {
      from { opacity: 0; transform: scale(0.3); }
    }
    @keyframes growX {
      from { transform: scaleX(0); }
    }
    @keyframes rollUp {
      from { transform: translateY(var(--roll)); }
    }
    @keyframes drawRing {
      from { stroke-dasharray: 0 100; }
      to   { stroke-dasharray: 100 0; }
    }
    .orbit-inner-track {
      animation: orbitDrift 32s linear infinite;
    }
    .core-ring, .pop-in, .dot-ping {
      transform-box: fill-box;
      transform-origin: center;
    }
    .core-ring { animation: coreSpin 48s linear infinite; }
    .star-shimmer { animation: starShimmer 6.2s ease-in-out infinite; }
    .ant-dot { animation: antBreathe 5.2s ease-in-out infinite; }
    .glint { animation: glint 9s cubic-bezier(0.45, 0, 0.55, 1) 2s infinite backwards; }
    .dot-ping { animation: dotPing 6.2s ease-out 2s infinite backwards; }
    .fade-in { animation: fadeIn 0.6s ease-out calc(var(--i, 0) * 80ms) backwards; }
    .pop-in { animation: popIn 0.7s cubic-bezier(0.34, 1.56, 0.64, 1) calc(var(--i, 0) * 80ms) backwards; }
    .grow-x {
      transform-box: fill-box;
      transform-origin: 0 50%;
      animation: growX 1s cubic-bezier(0.16, 1, 0.3, 1) calc(var(--i, 0) * 80ms) backwards;
    }
    .roll { animation: rollUp 1.5s cubic-bezier(0.16, 1, 0.3, 1) calc(var(--i, 0) * 80ms) backwards; }
    .draw-ring { animation: drawRing 1.4s cubic-bezier(0.65, 0, 0.35, 1) backwards; }
    .still-only { display: none; }
    @media (prefers-reduced-motion: reduce) {
      * { animation: none !important; }
      .motion-only { display: none; }
      .still-only { display: inline; }
    }
  </style>"""

SEARCH_QUERY = """
query($q: String!, $cursor: String) {
  search(query: $q, type: ISSUE, first: 100, after: $cursor) {
    pageInfo {
      hasNextPage
      endCursor
    }
    nodes {
      ... on PullRequest {
        repository {
          nameWithOwner
          isPrivate
          stargazerCount
          primaryLanguage { name }
        }
      }
      ... on Issue {
        repository {
          nameWithOwner
          isPrivate
          stargazerCount
          primaryLanguage { name }
        }
      }
    }
  }
}
"""


@dataclass(frozen=True)
class RepoStat:
    name_with_owner: str
    short_name: str
    merged_prs: int
    issues: int
    language: str
    stars: int = 0

    @property
    def total(self) -> int:
        return self.merged_prs + self.issues


@dataclass(frozen=True)
class CometOrbit:
    heading: float
    reach: float


@dataclass(frozen=True)
class CometPoint:
    time: float
    run: float
    x: float
    y: float


COMET_ECCENTRICITY = 0.52
COMET_MINOR = 14.5
COMET_TAIL = 84.0
COMET_CORE = 21.7
COMET_LAP_STEPS = 720
COMET_START_STEP = 120
PULSE_RISE = 0.3
PULSE_FALL = 1.6
COMET_ORBITS = [
    CometOrbit(heading=-10, reach=70),
    CometOrbit(heading=96, reach=62),
    CometOrbit(heading=190, reach=76),
    CometOrbit(heading=276, reach=62),
]


@dataclass(frozen=True)
class ProfileMetrics:
    merged_prs: int
    upstream_repos: int
    bug_reports: int
    field_notes: int
    footprint: list[RepoStat]
    orbit: list[RepoStat]
    languages: list[tuple[str, int, int]]


def esc(value: str) -> str:
    return html.escape(value, quote=True)


def resolve_github_token() -> str:
    for key in ("GITHUB_TOKEN", "GH_TOKEN"):
        token = os.environ.get(key, "").strip()
        if token:
            return token
    try:
        out = subprocess.check_output(
            ["gh", "auth", "token"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        ).strip()
        if out:
            return out
    except (OSError, subprocess.SubprocessError):
        pass
    raise RuntimeError("Missing GITHUB_TOKEN (and unable to read token from `gh auth token`).")


def graphql_search_repos(query_str: str, token: str) -> list[dict[str, Any]]:
    repos: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        payload = json.dumps(
            {"query": SEARCH_QUERY, "variables": {"q": query_str, "cursor": cursor}}
        ).encode("utf-8")
        req = urllib.request.Request(
            GRAPHQL_URL,
            data=payload,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "User-Agent": USER_AGENT,
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        if body.get("errors"):
            raise RuntimeError(f"GitHub GraphQL error: {body['errors']}")
        search = body["data"]["search"]
        for node in search.get("nodes") or []:
            repo = (node or {}).get("repository")
            if not repo or repo.get("isPrivate"):
                continue
            name_with_owner = repo.get("nameWithOwner", "")
            owner = name_with_owner.split("/", 1)[0]
            if not name_with_owner or owner.lower() == USERNAME.lower():
                continue
            lang = ((repo.get("primaryLanguage") or {}).get("name") or "Other").strip() or "Other"
            stars = int(repo.get("stargazerCount") or 0)
            repos.append({"nameWithOwner": name_with_owner, "language": lang, "stars": stars})
        page = search.get("pageInfo") or {}
        if not page.get("hasNextPage") or not page.get("endCursor"):
            break
        cursor = page["endCursor"]
    return repos


def fetch_rss_item_count(rss_url: str) -> int:
    req = urllib.request.Request(rss_url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=20) as resp:
        xml_bytes = resp.read()
    root = ET.fromstring(xml_bytes)
    return len(root.findall("./channel/item"))


def fetch_live_snapshot(token: str) -> dict[str, Any]:
    pr_query = f"is:pr author:{USERNAME} -user:{USERNAME} is:merged is:public"
    issue_query = f"is:issue author:{USERNAME} -user:{USERNAME} is:public"
    prs = graphql_search_repos(pr_query, token)
    issues = graphql_search_repos(issue_query, token)
    field_notes = fetch_rss_item_count(RSS_URL)
    return {"prs": prs, "issues": issues, "field_notes": field_notes}


def short_repo_name(name_with_owner: str, max_len: int = 11) -> str:
    _, _, repo = name_with_owner.partition("/")
    label = name_with_owner if len(repo) <= 2 else repo
    if len(label) <= max_len:
        return label
    return label[: max_len - 1] + "…"


def hamilton_percentages(counts: list[tuple[str, int]]) -> list[tuple[str, int, int]]:
    total = sum(c for _, c in counts)
    if total <= 0:
        return []
    raw = [(name, c, (c * 100.0) / total) for name, c in counts]
    floored = [(name, c, int(math.floor(p)), p - math.floor(p)) for name, c, p in raw]
    remainder = 100 - sum(fp for _, _, fp, _ in floored)
    order = sorted(
        range(len(floored)),
        key=lambda i: (-floored[i][3], -floored[i][1], floored[i][0].lower()),
    )
    pcts = [fp for _, _, fp, _ in floored]
    for i in order[:remainder]:
        pcts[i] += 1
    return [(floored[i][0], pcts[i], floored[i][1]) for i in range(len(floored))]


def compute_metrics(snapshot: dict[str, Any]) -> ProfileMetrics:
    prs: list[dict[str, Any]] = snapshot.get("prs", [])
    issues: list[dict[str, Any]] = snapshot.get("issues", [])
    field_notes = int(snapshot.get("field_notes", 0))

    pr_counts: Counter[str] = Counter()
    issue_counts: Counter[str] = Counter()
    repo_langs: dict[str, str] = {}
    repo_stars: dict[str, int] = {}
    lang_counts: Counter[str] = Counter()
    lang_pr_counts: Counter[str] = Counter()

    for entry in prs:
        nwo = entry["nameWithOwner"]
        lang = entry.get("language") or "Other"
        pr_counts[nwo] += 1
        repo_langs.setdefault(nwo, lang)
        repo_stars[nwo] = max(repo_stars.get(nwo, 0), int(entry.get("stars") or 0))
        lang_counts[lang] += 1
        lang_pr_counts[lang] += 1

    for entry in issues:
        nwo = entry["nameWithOwner"]
        lang = entry.get("language") or "Other"
        issue_counts[nwo] += 1
        repo_langs.setdefault(nwo, lang)
        repo_stars[nwo] = max(repo_stars.get(nwo, 0), int(entry.get("stars") or 0))
        lang_counts[lang] += 1

    all_nwos = sorted(set(pr_counts) | set(issue_counts))
    stats = [
        RepoStat(
            name_with_owner=nwo,
            short_name=short_repo_name(nwo),
            merged_prs=pr_counts[nwo],
            issues=issue_counts[nwo],
            language=repo_langs.get(nwo, "Other"),
            stars=repo_stars.get(nwo, 0),
        )
        for nwo in all_nwos
    ]

    footprint = sorted(
        stats,
        key=lambda r: (-r.total, -r.merged_prs, -r.stars, r.short_name.lower()),
    )[:6]

    merged_first = sorted(
        [r for r in stats if r.merged_prs > 0],
        key=lambda r: (-r.merged_prs, -r.issues, -r.stars, r.short_name.lower()),
    )
    report_only = sorted(
        [r for r in stats if r.merged_prs == 0],
        key=lambda r: (-r.issues, -r.stars, r.short_name.lower()),
    )
    orbit = (merged_first + report_only)[: len(ORBIT_SLOTS)]

    sorted_langs = sorted(
        lang_counts.items(),
        key=lambda kv: (-kv[1], -lang_pr_counts[kv[0]], kv[0].lower()),
    )
    if len(sorted_langs) > 4:
        top3 = sorted_langs[:3]
        other_sum = sum(c for _, c in sorted_langs[3:])
        merged_langs: list[tuple[str, int]] = []
        added_other = False
        for name, c in top3:
            if name == "Other":
                merged_langs.append(("Other", c + other_sum))
                added_other = True
            else:
                merged_langs.append((name, c))
        if not added_other:
            merged_langs.append(("Other", other_sum))
        lang_input = merged_langs
    else:
        lang_input = sorted_langs

    languages = hamilton_percentages(lang_input)

    return ProfileMetrics(
        merged_prs=len(prs),
        upstream_repos=len(all_nwos),
        bug_reports=len(issues),
        field_notes=field_notes,
        footprint=footprint,
        orbit=orbit,
        languages=languages,
    )


def format_kpi(value: int) -> str:
    return f"{value:02d}" if value < 100 else str(value)


def kpi_accent_x(base_x: float, text: str) -> float:
    return base_x + len(text) * 20.5 + 11.0


def kapu_mark(x: float, y: float, scale: float, fill: str) -> str:
    tx = x - 3.5 * scale
    ty = y - 3.5 * scale
    return (
        f'<g transform="translate({tx:.2f}, {ty:.2f}) scale({scale:.3f})">'
        f'<path d="M3.5 3.5h13v13h-2.5V6H3.5V3.5Z" fill="{fill}"/>'
        f'<path d="M3.5 9.25h8.25v2.5H3.5v-2.5Z" fill="{fill}"/>'
        f"</g>"
    )


def star_4pt(cx: float, cy: float, r: float, fill: str, cls: str = "", style: str = "") -> str:
    ir = r * 0.27
    pts = [
        (cx, cy - r),
        (cx + ir, cy - ir),
        (cx + r, cy),
        (cx + ir, cy + ir),
        (cx, cy + r),
        (cx - ir, cy + ir),
        (cx - r, cy),
        (cx - ir, cy - ir),
    ]
    c_attr = f' class="{cls}"' if cls else ""
    s_attr = f' style="{style}"' if style else ""
    return f'<path{c_attr}{s_attr} d="M{" L".join(f"{px:.2f} {py:.2f}" for px, py in pts)} Z" fill="{fill}"/>'


def antenna_line_mark(cx: float, cy: float, t: dict[str, str]) -> str:
    return (
        f'<g stroke="{t["subtle"]}" stroke-width="1.4" stroke-linecap="round" fill="none">'
        f'<line x1="{cx:.1f}" y1="{cy+7:.1f}" x2="{cx:.1f}" y2="{cy-1:.1f}"/>'
        f'<line x1="{cx:.1f}" y1="{cy-1:.1f}" x2="{cx-6:.1f}" y2="{cy-7:.1f}"/>'
        f'<line x1="{cx:.1f}" y1="{cy-1:.1f}" x2="{cx+6:.1f}" y2="{cy-7:.1f}"/>'
        f'<circle class="ant-dot" cx="{cx:.1f}" cy="{cy-1:.1f}" r="1.8" fill="{t["accent"]}" stroke="none"/>'
        f"</g>"
    )


def polar_arc(cx: float, cy: float, r: float, a0: float, a1: float) -> str:
    r0, r1 = math.radians(a0), math.radians(a1)
    x0, y0 = cx + r * math.cos(r0), cy + r * math.sin(r0)
    x1, y1 = cx + r * math.cos(r1), cy + r * math.sin(r1)
    large = 1 if (a1 - a0) > 180 else 0
    return f"M {x0:.2f} {y0:.2f} A {r:.2f} {r:.2f} 0 {large} 1 {x1:.2f} {y1:.2f}"


def odometer(uid: str, value: int, x: float, y: float, size: float, advance: float, fill: str, order: int = 0) -> str:
    text = format_kpi(value)
    row = size * 1.2
    columns = []
    for col in range(len(text)):
        reached = value // 10 ** (len(text) - 1 - col)
        digits = [n % 10 for n in range(max(0, reached - 19), reached + 1)]
        last = len(digits) - 1
        spans = "".join(
            f'<tspan x="{x + col * advance:.1f}" y="{y - (last - k) * row:g}">{digit}</tspan>'
            for k, digit in enumerate(digits)
        )
        columns.append(f'<text class="roll" style="--roll:{last * row:.1f}px;--i:{order + col}">{spans}</text>')
    window = (
        f'x="{x - 2:.1f}" y="{y - size * 0.98:.1f}" width="{len(text) * advance + 4:.1f}" height="{size * 1.18:.1f}"'
    )
    return (
        f'<linearGradient id="odoFade_{uid}" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0" stop-color="#000"/><stop offset="0.16" stop-color="#fff"/>'
        f'<stop offset="0.87" stop-color="#fff"/><stop offset="1" stop-color="#000"/></linearGradient>'
        f'<mask id="odo_{uid}" maskUnits="userSpaceOnUse" {window}><rect {window} fill="url(#odoFade_{uid})"/></mask>'
        f'<g mask="url(#odo_{uid})" fill="{fill}" font-family="{MONO}" font-size="{size:g}" font-weight="600">'
        f'{"".join(columns)}</g>'
    )


@cache
def comet_track() -> list[CometPoint]:
    # 한 바퀴는 원일점에서 시작한다. 코어를 도는 구간(120~240도)에서 다음 궤도로 매끄럽게 넘어간다.
    track: list[CometPoint] = []
    time = run = 0.0
    for lap, orbit in enumerate(COMET_ORBITS):
        following = COMET_ORBITS[(lap + 1) % len(COMET_ORBITS)]
        turn = (following.heading - orbit.heading) % 360
        for step in range(COMET_LAP_STEPS):
            swing = math.tau * step / COMET_LAP_STEPS
            w = min(1.0, max(0.0, step / COMET_LAP_STEPS * 3 - 1))
            w = w**3 * (w * (6 * w - 15) + 10)
            reach = orbit.reach + (following.reach - orbit.reach) * w
            a = math.radians(orbit.heading + turn * w)
            lx = reach * (COMET_ECCENTRICITY + math.cos(swing))
            ly = COMET_MINOR * math.sin(swing)
            x, y = lx * math.cos(a) - ly * math.sin(a), lx * math.sin(a) + ly * math.cos(a)
            if track:
                run += math.dist((track[-1].x, track[-1].y), (x, y))
            track.append(CometPoint(time, run, x, y))
            period = ORBIT_PERIOD * (reach / 70.0) ** 1.5
            time += period * (1 + COMET_ECCENTRICITY * math.cos(swing)) / COMET_LAP_STEPS
    first = track[0]
    run += math.dist((track[-1].x, track[-1].y), (first.x, first.y))
    track.append(CometPoint(time, run, first.x, first.y))
    return track


def comet_at(index: int) -> CometPoint:
    track = comet_track()
    laps, i = divmod(index, len(track) - 1)
    p, end = track[i], track[-1]
    return CometPoint(p.time + laps * end.time, p.run + laps * end.run, p.x, p.y)


def comet_begin(time: float) -> str:
    cycle = comet_track()[-1].time
    return f"{(time - comet_at(COMET_START_STEP).time) % cycle - cycle:.3f}s"


def key_times(times: list[float]) -> str:
    cycle = comet_track()[-1].time
    return ";".join(f"{t / cycle:.5f}".rstrip("0").rstrip(".") for t in times)


def half_lap_path(start: int, stop: int) -> str:
    # 머리에서 점선이 시작하도록 진행 방향의 반대로 그린다.
    knot = COMET_LAP_STEPS // 30

    def handle(i: int) -> tuple[float, float]:
        before, after = comet_at(i - 1), comet_at(i + 1)
        return (after.x - before.x) * knot / 6, (after.y - before.y) * knot / 6

    last = comet_at(stop)
    parts = [f"M{last.x:.2f} {last.y:.2f}"]
    for i in range(stop, start, -knot):
        p, q = comet_at(i), comet_at(i - knot)
        (px, py), (qx, qy) = handle(i), handle(i - knot)
        parts.append(f"C{p.x - px:.2f} {p.y - py:.2f} {q.x + qx:.2f} {q.y + qy:.2f} {q.x:.2f} {q.y:.2f}")
    return "".join(parts)


def comet_tail(shape: str, color: str, length: float, gap: float, layers: int = 18) -> str:
    # 머리에서 시작하는 점선을 겹쳐, 누적 불투명도와 두께가 꼬리 끝까지 끊김 없이 줄어들게 한다.
    strokes = []
    covered = 0.0
    for i in range(layers, 0, -1):
        target = 0.95 * ((layers - i + 1) / layers) ** 1.6
        dash = length * i / layers
        strokes.append(
            f'<use href="#{shape}" stroke-width="{3.4 * (1 - 0.8 * i / layers):.2f}" '
            f'stroke-dasharray="{dash:.1f} {gap - dash:.1f}" opacity="{1 - (1 - target) / (1 - covered):.3f}"/>'
        )
        covered = target
    return f'<g stroke="{color}">{"".join(strokes)}</g>'


def comet_head(shape: str, t: dict[str, str]) -> str:
    glow = "".join(
        f'<use href="#{shape}" stroke-width="{18 - 1.2 * i:g}" opacity="{0.03 + 0.0022 * i * i:.3f}"/>' for i in range(11)
    )
    return (
        f'<g stroke="{t["accent"]}" stroke-linecap="round" stroke-dasharray="0.1 999">{glow}'
        f'<use href="#{shape}" stroke="{t["flare"]}" stroke-width="4.8"/></g>'
    )


def comet_shapes() -> str:
    half = COMET_LAP_STEPS // 2
    return "".join(
        f'<path id="orbit{k}{side}" d="{half_lap_path(k * COMET_LAP_STEPS + start, k * COMET_LAP_STEPS + start + half)}"/>'
        for k in range(len(COMET_ORBITS))
        for side, start in (("Back", -half), ("Front", 0))
    )


def comet_rail(k: int, side: str, bend: bool) -> str:
    # 코어 밖에서 감아 도는 구간(bend)은 궤도를 갈아탈 때만 보이도록 나머지 궤도 선과 나누어 그린다.
    half = COMET_LAP_STEPS // 2
    turn = k * COMET_LAP_STEPS + (half if side == "Front" else -half)
    step = -1 if side == "Front" else 1
    rim = turn
    while math.hypot(comet_at(rim).x, comet_at(rim).y) > COMET_CORE:
        rim += step
    split = comet_at(turn if side == "Front" else turn + half).run - comet_at(rim).run
    leading = bend == (side == "Front")
    dashes = f"{split:.2f} 999" if leading else f"0 {split:.2f} 999 0"
    return f'<use href="#orbit{k}{side}" stroke-dasharray="{dashes}"/>'


def comet_rails(t: dict[str, str], side: str) -> str:
    laps, half = len(COMET_ORBITS), COMET_LAP_STEPS // 2
    cycle = comet_track()[-1].time

    def turns(k: int) -> float:
        return comet_at(k * COMET_LAP_STEPS + half).time

    def shown(body: str, appear: float, vanish: float) -> str:
        appear -= 2.0
        times = key_times([0.0, 1.5, vanish + 0.8 - appear, vanish + 2.6 - appear, cycle])
        return (
            f'<g opacity="0"><animate attributeName="opacity" values="0;1;1;0;0" keyTimes="{times}" '
            f'dur="{cycle:.3f}s" begin="{comet_begin(appear)}" repeatCount="indefinite"/>{body}</g>'
        )

    rails = [shown(comet_rail(k, side, bend=False), turns(k - 1), turns(k)) for k in range(laps)]
    if side == "Back":
        rails += [
            shown(comet_rail(k, "Front", bend=True) + comet_rail((k + 1) % laps, "Back", bend=True), turns(k), turns(k))
            for k in range(laps)
        ]
    return f'<g stroke="{t["accent_soft"]}" stroke-width="1.15" stroke-opacity="0.55">{"".join(rails)}</g>'


def comet_layer(t: dict[str, str], side: str) -> str:
    # 코어를 돌아 나가는 Back 구간은 코어 아래에, 코어로 들어오는 Front 구간은 코어 위에 그린다.
    laps, half = len(COMET_ORBITS), COMET_LAP_STEPS // 2
    cycle = comet_track()[-1].time
    timing = f'dur="{cycle:.3f}s" repeatCount="indefinite"'
    comets = []
    for k in range(laps):
        shape = f"orbit{k}{side}"
        start = k * COMET_LAP_STEPS - (half if side == "Back" else 0)
        first, last = comet_at(start), comet_at(start + half)
        moments: list[float] = []
        offsets: list[float] = []
        step = start
        while not offsets or offsets[-1] <= COMET_TAIL:
            point = comet_at(step)
            moments.append(point.time - first.time)
            offsets.append(point.run - last.run)
            step += COMET_LAP_STEPS // 60
        comets.append(
            f'<g stroke-dashoffset="{offsets[0]:.2f}"><animate attributeName="stroke-dashoffset" '
            f'values="{";".join(f"{o:.2f}" for o in [*offsets, offsets[-1]])}" keyTimes="{key_times([*moments, cycle])}" '
            f'begin="{comet_begin(first.time)}" {timing}/>'
            f'<animate attributeName="visibility" values="visible;hidden" keyTimes="{key_times([0.0, moments[-1]])}" '
            f'calcMode="discrete" begin="{comet_begin(first.time)}" {timing}/>'
            f'{comet_tail(shape, t["accent"], COMET_TAIL, 999)}{comet_head(shape, t)}</g>'
        )

    depth = [(0.0, 0.88)]
    for k in range(laps):
        depth.append((comet_at(k * COMET_LAP_STEPS + half // 2).time, 1.0))
        depth.append((comet_at(k * COMET_LAP_STEPS + half + half // 2).time, 0.76))
    depth.append((cycle, 0.88))
    return (
        f'{comet_rails(t, side)}<g><animate attributeName="opacity" values="{";".join(f"{v:g}" for _, v in depth)}" '
        f'keyTimes="{key_times([at for at, _ in depth])}" begin="{comet_begin(0.0)}" {timing}/>{"".join(comets)}</g>'
    )


def comet_still(t: dict[str, str], side: str) -> str:
    rail = f'<g stroke="{t["accent_soft"]}" stroke-width="1.15" stroke-opacity="0.55">{comet_rail(0, side, bend=False)}</g>'
    if side == "Back":
        return rail
    offset = comet_at(COMET_START_STEP).run - comet_at(COMET_LAP_STEPS // 2).run
    return (
        f'{rail}<g stroke-dashoffset="{offset:.2f}">'
        f'{comet_tail("orbit0Front", t["accent"], COMET_TAIL, 999)}{comet_head("orbit0Front", t)}</g>'
    )


def comet_passes(px: float, py: float) -> list[float]:
    track = comet_track()[:-1]
    gaps = [math.dist((p.x, p.y), (px, py)) for p in track]
    reach = min(gaps) * 1.5
    return [
        p.time
        for i, p in enumerate(track)
        if gaps[i] <= reach and gaps[i - 1] > gaps[i] <= gaps[(i + 1) % len(gaps)]
    ]


def pass_pulse(attr: str, rest: float, peak: float, end: float, passes: list[float]) -> str:
    cycle = comet_track()[-1].time
    origin = passes[0] - PULSE_RISE
    frames = [(0.0, rest)]
    for at in passes:
        begin = at - PULSE_RISE - origin
        if begin > frames[-1][0]:
            frames.append((begin, rest))
        frames += [(begin + PULSE_RISE, peak), (begin + PULSE_RISE + PULSE_FALL, end)]
    frames.append((cycle, rest if attr != "opacity" else 0.0))
    return (
        f'<animate attributeName="{attr}" values="{";".join(f"{v:g}" for _, v in frames)}" '
        f'keyTimes="{key_times([at for at, _ in frames])}" dur="{cycle:.3f}s" begin="{comet_begin(origin)}" '
        f'repeatCount="indefinite"/>'
    )


def span_highlight(span: tuple[float, float], period: float) -> str:
    start, end = span
    fade = min(0.015, (end - start) / 2)
    keys = ";".join(f"{k:.4f}" for k in (start, start + fade, end - fade, end))
    return (
        f'<animate attributeName="opacity" values="0;0;1;1;0;0" keyTimes="0;{keys};1" '
        f'dur="{period:g}s" repeatCount="indefinite"/>'
    )


def render_identity_card(m: ProfileMetrics, mode: str) -> str:
    t = THEMES[mode]
    uid = f"cid_{mode}"
    pr_txt = format_kpi(m.merged_prs)
    bug_txt = format_kpi(m.bug_reports)
    pr_dot_x = kpi_accent_x(20, pr_txt)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{CARD_WIDTH}" height="263" viewBox="0 0 {CARD_WIDTH} 263" fill="none" role="img" aria-label="{esc(DISPLAY_NAME)} identity and upstream metrics">
  <defs>
    <clipPath id="cardClip_{uid}">
      <rect x="1.5" y="1.5" width="401" height="260" rx="8"/>
    </clipPath>
    <linearGradient id="topRule_{uid}" x1="0" y1="0" x2="{CARD_WIDTH}" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{t["accent"]}" stop-opacity="0.96"/>
      <stop offset="65%" stop-color="{t["accent"]}" stop-opacity="0.65"/>
      <stop offset="100%" stop-color="{t["accent"]}" stop-opacity="0.22"/>
    </linearGradient>
    <linearGradient id="glint_{uid}" x1="0" y1="0" x2="140" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{t["accent_hi"]}" stop-opacity="0"/>
      <stop offset="50%" stop-color="{t["accent_hi"]}" stop-opacity="0.92"/>
      <stop offset="100%" stop-color="{t["accent_hi"]}" stop-opacity="0"/>
    </linearGradient>
  </defs>
{ANIM_CSS}
  <g clip-path="url(#cardClip_{uid})">
    <rect x="1.5" y="1.5" width="401" height="260" rx="8" fill="{t["canvas"]}"/>
    <rect x="1.5" y="1.5" width="401" height="3" fill="url(#topRule_{uid})"/>
    <rect class="motion-only glint" y="1.5" width="140" height="3" fill="url(#glint_{uid})"/>
  </g>
  <rect x="1.5" y="1.5" width="401" height="260" rx="8" stroke="{t["border"]}" stroke-width="1"/>

  <text x="20" y="54" font-family="{SANS}"><tspan fill="{t["fg"]}" font-size="38" font-weight="700" letter-spacing="-1.5">{esc(DISPLAY_NAME)}</tspan><tspan dx="11" fill="{t["subtle"]}" font-family="{MONO}" font-size="14.5">@{esc(USERNAME)}</tspan></text>
  <text x="20" y="80" fill="{t["muted"]}" font-family="{SANS}" font-size="13.5">{esc(TAGLINE)}</text>

  <line x1="20" y1="100.5" x2="384" y2="100.5" stroke="{t["divider"]}" stroke-width="1"/>

  {odometer("prs", m.merged_prs, 20, 147, 34, 19.3, t["fg"])}
  <circle class="motion-only dot-ping" cx="{pr_dot_x:.1f}" cy="135" r="3.2" fill="{t["accent"]}"/>
  <circle cx="{pr_dot_x:.1f}" cy="135" r="3.2" fill="{t["accent"]}"/>
  <text x="20" y="167" fill="{t["muted"]}" font-family="{SANS}" font-size="13">Merged PRs</text>

  {odometer("repos", m.upstream_repos, 210, 147, 34, 19.3, t["fg"], 2)}
  <text x="210" y="167" fill="{t["muted"]}" font-family="{SANS}" font-size="13">Repositories</text>

  {odometer("bugs", m.bug_reports, 20, 220, 34, 19.3, t["fg"], 4)}
  {star_4pt(kpi_accent_x(20, bug_txt), 208, 4.9, t["gold_fill"], cls="star-shimmer", style="animation-delay:-1.1s")}
  <text x="20" y="240" fill="{t["muted"]}" font-family="{SANS}" font-size="13">Bug reports</text>

  {odometer("notes", m.field_notes, 210, 220, 34, 19.3, t["fg"], 6)}
  <text x="210" y="240" fill="{t["muted"]}" font-family="{SANS}" font-size="13">Field notes</text>
</svg>
"""


def render_orbit_card(m: ProfileMetrics, mode: str) -> str:
    t = THEMES[mode]
    cx, cy = 202.0, 153.0
    r_in, r_out = 48.0, 96.0

    tick_lines = []
    for tdeg in (-135, 45):
        tr = math.radians(tdeg)
        x1, y1 = cx + (r_out + 0.5) * math.cos(tr), cy + (r_out + 0.5) * math.sin(tr)
        x2, y2 = cx + (r_out + 6.0) * math.cos(tr), cy + (r_out + 6.0) * math.sin(tr)
        tick_lines.append(
            f'<line class="fade-in" style="--i:12" x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{t["tick"]}" stroke-width="1.2"/>'
        )

    comet_back, comet_front = (
        f'<g class="motion-only fade-in" style="--i:6">{comet_layer(t, side)}</g><g class="still-only">{comet_still(t, side)}</g>'
        for side in ("Back", "Front")
    )
    comet_frame = f'<g transform="translate({cx:g} {cy:g})">'

    radial_lines: list[str] = []
    nodes: list[str] = []
    rings: list[str] = []
    glows: list[str] = []
    max_merged = max((r.merged_prs for r in m.orbit), default=0)
    star_idx = 0
    for idx, repo in enumerate(m.orbit):
        r, deg_a, anchor = ORBIT_SLOTS[idx]
        rad = math.radians(deg_a)
        nx, ny = cx + r * math.cos(rad), cy + r * math.sin(rad)
        passes = comet_passes(nx - cx, ny - cy)
        glow = t["accent"] if repo.merged_prs > 0 else t["gold_fill"]
        if r == r_in:
            x1, y1 = cx + 27.0 * math.cos(rad), cy + 27.0 * math.sin(rad)
            x2, y2 = cx + (r_in - 9.0) * math.cos(rad), cy + (r_in - 9.0) * math.sin(rad)
            spoke = f'x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}"'
            radial_lines.append(f'<line {spoke} stroke="{t["radial"]}" stroke-width="1.05"/>')
            rings.append(
                f'<line {spoke} stroke="{glow}" stroke-width="1.5" stroke-linecap="round" opacity="0">'
                f'{pass_pulse("opacity", 0, 1, 0, passes)}</line>'
            )
        if repo.merged_prs > 0:
            is_primary = idx == 0 and repo.merged_prs >= 2 and repo.merged_prs == max_merged
            halo, dot = (8.4, 3.6) if is_primary else (6.5, 2.9)
            rings.append(
                f'<circle cx="{nx:.1f}" cy="{ny:.1f}" r="{halo}" stroke="{glow}" stroke-width="1.2" opacity="0">'
                f'{pass_pulse("r", halo, halo + 1.5, round(halo * 2.3, 1), passes)}'
                f'{pass_pulse("opacity", 0, 0.7, 0, passes)}</circle>'
            )
            glows.append(
                f'<g opacity="0"><circle cx="{nx:.1f}" cy="{ny:.1f}" r="{halo * 2:.1f}" fill="url(#comaPr)"/>'
                f'<circle cx="{nx:.1f}" cy="{ny:.1f}" r="{dot}" fill="{t["flare"]}"/>'
                f'{pass_pulse("opacity", 0, 1, 0, passes)}</g>'
            )
            node = (
                f'<circle cx="{nx:.1f}" cy="{ny:.1f}" r="{halo}" fill="{t["canvas"]}" stroke="{t["accent"]}" stroke-width="{1.35 if is_primary else 1.2}"/>'
                f'<circle cx="{nx:.1f}" cy="{ny:.1f}" r="{dot}" fill="{t["accent"]}"/>'
            )
            lcol, fw = t["fg"], "600"
        else:
            glows.append(
                f'<g opacity="0"><circle cx="{nx:.1f}" cy="{ny:.1f}" r="13" fill="url(#comaReport)"/>'
                f'{star_4pt(nx, ny, 7.0, t["gold_fill"])}{pass_pulse("opacity", 0, 1, 0, passes)}</g>'
            )
            node = (
                f'<circle cx="{nx:.1f}" cy="{ny:.1f}" r="6.5" fill="{t["canvas"]}"/>'
                f'{star_4pt(nx, ny, 5.0, t["gold_fill"], cls="star-shimmer", style=f"animation-delay:-{star_idx * 2.1:.1f}s")}'
            )
            star_idx += 1
            lcol, fw = t["muted"], "500"

        dx = 11.5 if anchor == "start" else -11.5
        dy = 4.2
        nodes.append(
            f'<g class="pop-in" style="--i:{idx + 4}">{node}</g>'
            f'<text class="fade-in" style="--i:{idx + 5}" x="{nx+dx:.1f}" y="{ny+dy:.1f}" text-anchor="{anchor}" '
            f'fill="{lcol}" stroke="{t["canvas"]}" stroke-width="4" paint-order="stroke" stroke-linejoin="round" '
            f'font-family="{MONO}" font-size="12" font-weight="{fw}">{esc(repo.short_name)}</text>'
        )

    orbit_parts = [
        *tick_lines,
        *radial_lines,
        f'<circle class="orbit-inner-track" cx="{cx:.1f}" cy="{cy:.1f}" r="{r_in:.1f}" pathLength="301" stroke="{t["orbit_inner"]}" stroke-width="1.2" stroke-dasharray="3 4"/>',
        f'<circle class="draw-ring" cx="{cx:.1f}" cy="{cy:.1f}" r="{r_out:.1f}" pathLength="100" stroke="{t["orbit"]}" stroke-width="1.15"/>',
        f'<circle class="core-ring" cx="{cx:.1f}" cy="{cy:.1f}" r="26" pathLength="156" stroke="{t["divider"]}" stroke-width="1.05" stroke-dasharray="8 5"/>',
        f"{comet_frame}{comet_back}</g>",
        f'<g class="pop-in"><circle cx="{cx:.1f}" cy="{cy:.1f}" r="21" fill="{t["canvas"]}" stroke="{t["border"]}" stroke-width="1.35"/>'
        f'{kapu_mark(cx - 9.0, cy - 9.0, 1.38, t["fg"])}</g>',
        f"{comet_frame}{comet_front}</g>",
        f'<g class="motion-only fade-in" style="--i:12">{"".join(rings)}</g>',
        *nodes,
        f'<g class="motion-only fade-in" style="--i:12">{"".join(glows)}</g>',
    ]

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{CARD_WIDTH}" height="263" viewBox="0 0 {CARD_WIDTH} 263" fill="none" role="img" aria-label="{esc(DISPLAY_NAME)} upstream orbit map">
  <defs>
    <radialGradient id="comaPr">
      <stop offset="0" stop-color="{t["accent_hi"]}" stop-opacity="0.95"/>
      <stop offset="0.35" stop-color="{t["accent"]}" stop-opacity="0.45"/>
      <stop offset="1" stop-color="{t["accent"]}" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="comaReport">
      <stop offset="0" stop-color="{t["gold_fill"]}" stop-opacity="0.7"/>
      <stop offset="0.4" stop-color="{t["gold_fill"]}" stop-opacity="0.26"/>
      <stop offset="1" stop-color="{t["gold_fill"]}" stop-opacity="0"/>
    </radialGradient>
    {comet_shapes()}
  </defs>
{ANIM_CSS}
  <rect x="1.5" y="1.5" width="401" height="260" rx="8" fill="{t["canvas"]}" stroke="{t["border"]}" stroke-width="1"/>

  <text x="20" y="30" fill="{t["fg"]}" font-family="{SANS}" font-size="14.5" font-weight="600">Orbit Map</text>
  {antenna_line_mark(377, 25, t)}
  <line x1="20" y1="43.5" x2="384" y2="43.5" stroke="{t["divider"]}" stroke-width="1"/>

  {" ".join(orbit_parts)}

  <circle cx="299" cy="245" r="2.7" fill="{t["accent"]}"/>
  <text x="306" y="249" fill="{t["subtle"]}" font-family="{MONO}" font-size="11">PR</text>
  {star_4pt(336, 245, 3.6, t["gold_fill"])}
  <text x="384" y="249" text-anchor="end" fill="{t["subtle"]}" font-family="{MONO}" font-size="11">Report</text>
</svg>
"""


def render_repos_card(m: ProfileMetrics, mode: str) -> str:
    t = THEMES[mode]
    max_total = max((r.total for r in m.footprint), default=1)
    rows = []
    pr_bars = []
    for idx, repo in enumerate(m.footprint):
        ry = 71 + idx * 29
        bar_x = 114
        bar_max_w = 160
        mw = round((repo.merged_prs / max_total) * bar_max_w)
        iw = round((repo.issues / max_total) * bar_max_w)
        rows.append(
            f'<text x="20" y="{ry}" fill="{t["fg2"]}" font-family="{MONO}" font-size="13.5" font-weight="500">{esc(repo.short_name)}</text>'
        )
        rows.append(
            f'<rect x="{bar_x}" y="{ry-9}" width="{bar_max_w}" height="8.5" rx="2.5" fill="{t["track"]}"/>'
        )
        cur_x = float(bar_x)
        rows.append(f'<g class="grow-x" style="--i:{idx + 1}">')
        if mw > 0:
            w_draw = mw - (2.0 if iw > 0 else 0.0)
            bar = f'x="{cur_x:.1f}" y="{ry-9}" width="{max(3.0, w_draw):.1f}" height="8.5" rx="2.5"'
            rows.append(f'<rect {bar} fill="{t["accent"]}"/>')
            pr_bars.append(f"<rect {bar}/>")
            cur_x += mw
        if iw > 0:
            rows.append(
                f'<rect x="{cur_x + (1.5 if mw > 0 else 0):.1f}" y="{ry-9}" width="{max(3.0, iw - (1.5 if mw > 0 else 0)):.1f}" height="8.5" rx="2.5" fill="{t["issue_bar"]}"/>'
            )
        rows.append("</g>")
        for col_x, count in ((322, repo.merged_prs), (384, repo.issues)):
            rows.append(
                f'<text x="{col_x}" y="{ry}" text-anchor="end" fill="{t["fg2"] if count else t["subtle"]}" '
                f'font-family="{MONO}" font-size="12.5">{count or "–"}</text>'
            )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{CARD_WIDTH}" height="239" viewBox="0 0 {CARD_WIDTH} 239" fill="none" role="img" aria-label="{esc(DISPLAY_NAME)} upstream repositories">
  <defs>
    <clipPath id="prBars">{"".join(pr_bars)}</clipPath>
    <linearGradient id="sheen" x1="0" y1="0" x2="110" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{t["accent_hi"]}" stop-opacity="0"/>
      <stop offset="50%" stop-color="{t["accent_hi"]}" stop-opacity="0.7"/>
      <stop offset="100%" stop-color="{t["accent_hi"]}" stop-opacity="0"/>
    </linearGradient>
  </defs>
{ANIM_CSS}
  <rect x="1.5" y="1.5" width="401" height="236" rx="8" fill="{t["canvas"]}" stroke="{t["border"]}" stroke-width="1"/>
  <text x="20" y="30" fill="{t["fg"]}" font-family="{SANS}" font-size="14.5" font-weight="600">Repositories</text>
  <rect x="295" y="21" width="9" height="9" rx="2" fill="{t["accent"]}"/>
  <text x="322" y="30" text-anchor="end" fill="{t["subtle"]}" font-family="{MONO}" font-size="11">PR</text>
  <rect x="337" y="21" width="9" height="9" rx="2" fill="{t["issue_bar"]}"/>
  <text x="384" y="30" text-anchor="end" fill="{t["subtle"]}" font-family="{MONO}" font-size="11">Issue</text>
  <line x1="20" y1="43.5" x2="384" y2="43.5" stroke="{t["divider"]}" stroke-width="1"/>
  {" ".join(rows)}
  <g class="motion-only" clip-path="url(#prBars)">
    <polygon class="glint" points="40,50 110,50 70,240 0,240" fill="url(#sheen)"/>
  </g>
</svg>
"""


def render_languages_card(m: ProfileMetrics, mode: str) -> str:
    t = THEMES[mode]
    lang_cols = [t["lang_1"], t["lang_2"], t["lang_3"], t["lang_4"]]
    cx, cy, r = 108.0, 140.0, 52.0
    total_cnt = sum(c for _, _, c in m.languages)

    ring_parts = [
        f'<circle class="orbit-inner-track" cx="{cx:.1f}" cy="{cy:.1f}" r="66" pathLength="413" stroke="{t["divider"]}" stroke-width="1" stroke-dasharray="3 4"/>',
    ]
    for td in (45, 135, 225, 315):
        tr = math.radians(td)
        ring_parts.append(
            f'<line x1="{cx+66.5*math.cos(tr):.1f}" y1="{cy+66.5*math.sin(tr):.1f}" '
            f'x2="{cx+71*math.cos(tr):.1f}" y2="{cy+71*math.sin(tr):.1f}" stroke="{t["tick"]}" stroke-width="1.1"/>'
        )

    scan_period = 24.0
    spans: list[tuple[float, float]] = []
    active_parts: list[str] = []
    if not m.languages:
        ring_parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" stroke="{t["track"]}" stroke-width="13" fill="none"/>')
    elif len(m.languages) == 1:
        ring_parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" stroke="{lang_cols[0]}" stroke-width="13" fill="none"/>')
    else:
        ring_parts.append(
            f'<mask id="ringReveal" maskUnits="userSpaceOnUse" x="{cx-64:.0f}" y="{cy-64:.0f}" width="128" height="128">'
            f'<circle class="draw-ring" cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" pathLength="100" stroke="#fff" stroke-width="20" '
            f'transform="rotate(-90 {cx:.1f} {cy:.1f})"/></mask><g mask="url(#ringReveal)">'
        )
        angle = -90.0
        gap = 3.0
        for idx, (_, pct, _) in enumerate(m.languages):
            sweep = max(4.0, (pct / 100.0) * 360.0 - gap)
            col = lang_cols[min(idx, len(lang_cols) - 1)]
            arc = polar_arc(cx, cy, r, angle, angle + sweep)
            ring_parts.append(f'<path d="{arc}" stroke="{col}" stroke-width="13" stroke-linecap="butt" fill="none"/>')
            span = ((angle + 90.0) / 360.0, min(1.0, (angle + 90.0 + sweep) / 360.0))
            spans.append(span)
            active_parts.append(
                f'<path d="{arc}" stroke="{col}" stroke-width="18" opacity="0">{span_highlight(span, scan_period)}</path>'
            )
            angle += sweep + gap
        ring_parts.append("</g>")

    scan_run = math.tau * 66
    ring_parts.append(
        f'<path id="scan" d="M0 -66A66 66 0 0 0 0 66A66 66 0 0 0 0 -66"/>'
        f'<g class="motion-only fade-in" style="--i:18">{"".join(active_parts)}'
        f'<g transform="translate({cx:g} {cy:g})"><g stroke-dashoffset="0"><animate attributeName="stroke-dashoffset" '
        f'values="{-scan_run:.2f};0" dur="{scan_period:g}s" repeatCount="indefinite"/>'
        f'{comet_tail("scan", t["accent"], 96, scan_run)}'
        f'<use href="#scan" stroke="{t["accent"]}" stroke-width="5.2" stroke-linecap="round" stroke-dasharray="0.1 {scan_run - 0.1:.2f}"/>'
        f"</g></g></g>"
    )
    total_x = cx - len(format_kpi(total_cnt)) * 14.4 / 2
    ring_parts.append(odometer("total", total_cnt, total_x, cy + 4, 24, 14.4, t["fg"], 4))
    ring_parts.append(
        f'<text x="{cx:.1f}" y="{cy+21:.1f}" text-anchor="middle" fill="{t["subtle"]}" font-family="{SANS}" font-size="11">total</text>'
    )

    legend_parts = []
    start_y = cy + 5.5 - (len(m.languages) - 1) * 15.5
    for idx, (lname, pct, cnt) in enumerate(m.languages):
        ly = start_y + idx * 31
        col = lang_cols[min(idx, len(lang_cols) - 1)]
        if spans:
            legend_parts.append(
                f'<g class="motion-only fade-in" style="--i:18"><rect x="203" y="{ly-13:.1f}" width="15" height="15" rx="4.5" '
                f'stroke="{col}" stroke-width="1.2" opacity="0">{span_highlight(spans[idx], scan_period)}</rect></g>'
            )
        legend_parts.append(
            f'<rect class="pop-in" style="--i:{idx * 2 + 4}" x="206" y="{ly-10:.1f}" width="9" height="9" rx="2" fill="{col}"/>'
        )
        legend_parts.append(
            f'<text x="223" y="{ly-1:.1f}" fill="{t["fg2"]}" font-family="{SANS}" font-size="13.5" font-weight="500">{esc(lname)}</text>'
        )
        legend_parts.append(
            f'<text x="384" y="{ly-1:.1f}" text-anchor="end" font-family="{MONO}" font-size="12.5">'
            f'<tspan fill="{t["fg"]}" font-weight="600">{pct}%</tspan>'
            f'<tspan fill="{t["subtle"]}"> ({cnt})</tspan></text>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{CARD_WIDTH}" height="239" viewBox="0 0 {CARD_WIDTH} 239" fill="none" role="img" aria-label="{esc(DISPLAY_NAME)} upstream languages">
{ANIM_CSS}
  <rect x="1.5" y="1.5" width="401" height="236" rx="8" fill="{t["canvas"]}" stroke="{t["border"]}" stroke-width="1"/>
  <text x="20" y="30" fill="{t["fg"]}" font-family="{SANS}" font-size="14.5" font-weight="600">Languages</text>
  <text x="384" y="30" text-anchor="end" font-family="{MONO}" font-size="11" fill="{t["subtle"]}">by contribution</text>
  <line x1="20" y1="43.5" x2="384" y2="43.5" stroke="{t["divider"]}" stroke-width="1"/>
  {" ".join(ring_parts)}
  {" ".join(legend_parts)}
</svg>
"""


def short_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:8]


def picture_tag(base: str, hashes: dict[str, str], width: str, alt: str) -> str:
    dh = hashes[f"{base}-dark.svg"]
    lh = hashes[f"{base}-light.svg"]
    return (
        f"<picture>"
        f'<source media="(prefers-color-scheme: dark)" srcset="./assets/{base}-dark.svg?v={dh}">'
        f'<source media="(prefers-color-scheme: light)" srcset="./assets/{base}-light.svg?v={lh}">'
        f'<img src="./assets/{base}-dark.svg?v={dh}" width="{width}" alt="{esc(alt)}">'
        f"</picture>"
    )


def counted(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def repo_alt(repo: RepoStat) -> str:
    parts = [counted(n, noun) for n, noun in ((repo.merged_prs, "PR"), (repo.issues, "issue")) if n]
    return f"{repo.short_name} {' and '.join(parts)}"


def render_readme(hashes: dict[str, str], m: ProfileMetrics) -> str:
    w = str(CARD_WIDTH)
    id_alt = (
        f"{DISPLAY_NAME} (@{USERNAME}): {counted(m.merged_prs, 'merged PR')}, "
        f"{m.upstream_repos} {'repository' if m.upstream_repos == 1 else 'repositories'}, "
        f"{counted(m.bug_reports, 'bug report')}, {counted(m.field_notes, 'field note')}"
    )
    orbit_alt = f"Orbit map of upstream projects: {', '.join(r.short_name for r in m.orbit)}"
    repos_alt = f"Upstream repositories: {', '.join(repo_alt(r) for r in m.footprint)}"
    langs_alt = f"Languages by contribution: {', '.join(f'{name} {pct}%' for name, pct, _ in m.languages)}"
    card_id = picture_tag("card-identity", hashes, w, id_alt)
    card_orbit = picture_tag("card-orbit", hashes, w, orbit_alt)
    card_repos = picture_tag("card-repos", hashes, w, repos_alt)
    card_langs = picture_tag("card-langs", hashes, w, langs_alt)
    return (
        f'<p align="center">\n'
        f'  <a href="{BLOG_URL}">{card_id}</a>\n'
        f'  <a href="{OSS_URL}">{card_orbit}</a>\n'
        f"  <br>\n"
        f'  <a href="{MERGED_PRS_URL}">{card_repos}</a>\n'
        f'  <a href="{OSS_URL}">{card_langs}</a>\n'
        f"</p>\n\n"
        f'<p align="center">\n'
        f'  <a href="{MERGED_PRS_URL}">Merged&nbsp;PRs&nbsp;↗</a>\n'
        f"  &nbsp;·&nbsp;\n"
        f'  <a href="{OSS_URL}">OSS&nbsp;archive&nbsp;↗</a>\n'
        f"  &nbsp;·&nbsp;\n"
        f'  <a href="{BLOG_URL}">Journal&nbsp;↗</a>\n'
        f"</p>\n"
    )


def write_outputs(root: Path, metrics: ProfileMetrics) -> dict[str, str]:
    assets_dir = root / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    files: dict[str, str] = {}
    for mode in ("dark", "light"):
        files[f"card-identity-{mode}.svg"] = render_identity_card(metrics, mode)
        files[f"card-orbit-{mode}.svg"] = render_orbit_card(metrics, mode)
        files[f"card-repos-{mode}.svg"] = render_repos_card(metrics, mode)
        files[f"card-langs-{mode}.svg"] = render_languages_card(metrics, mode)

    hashes: dict[str, str] = {}
    for filename, content in files.items():
        (assets_dir / filename).write_text(content, encoding="utf-8")
        hashes[filename] = short_hash(content)

    (root / "README.md").write_text(render_readme(hashes, metrics), encoding="utf-8")
    return hashes


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate auto-synced GitHub profile SVGs and README.")
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Repository root directory.",
    )
    parser.add_argument("--snapshot-in", type=Path, help="Read metrics snapshot JSON instead of querying live APIs.")
    parser.add_argument("--snapshot-out", type=Path, help="Write fetched live snapshot JSON to path.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.snapshot_in:
        snapshot = json.loads(args.snapshot_in.read_text(encoding="utf-8"))
    else:
        token = resolve_github_token()
        snapshot = fetch_live_snapshot(token)
        if args.snapshot_out:
            args.snapshot_out.parent.mkdir(parents=True, exist_ok=True)
            args.snapshot_out.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False), encoding="utf-8")

    metrics = compute_metrics(snapshot)
    hashes = write_outputs(args.root, metrics)
    print(
        f"Generated profile assets for @{USERNAME}: "
        f"prs={metrics.merged_prs} repos={metrics.upstream_repos} "
        f"issues={metrics.bug_reports} notes={metrics.field_notes} "
        f"identity={hashes['card-identity-dark.svg']} orbit={hashes['card-orbit-dark.svg']} "
        f"repos={hashes['card-repos-dark.svg']} langs={hashes['card-langs-dark.svg']}"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (urllib.error.URLError, RuntimeError, ET.ParseError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
