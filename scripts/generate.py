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
        "gold_fill": "#dec066",
        "lang_1": "#858eff",
        "lang_2": "#a3acb8",
        "lang_3": "#67707d",
        "lang_4": "#424b57",
        "issue_bar": "#5b6572",
    },
}

ORBIT_SLOTS: list[tuple[float, int, str]] = [
    (54.0, -50, "start"),
    (54.0, 50, "start"),
    (54.0, 130, "end"),
    (54.0, -130, "end"),
    (90.0, 0, "start"),
    (90.0, 180, "end"),
    (90.0, -90, "start"),
    (90.0, 90, "end"),
]

ANIM_CSS = """
  <style>
    @keyframes orbitDrift {
      from { stroke-dashoffset: 0; }
      to   { stroke-dashoffset: -48; }
    }
    @keyframes starShimmer {
      0%, 100% { opacity: 1; }
      50%      { opacity: 0.46; }
    }
    @keyframes antBreathe {
      0%, 100% { opacity: 1; }
      50%      { opacity: 0.42; }
    }
    .orbit-inner-track {
      animation: orbitDrift 32s linear infinite;
    }
    .star-shimmer {
      animation: starShimmer 6.2s ease-in-out infinite;
    }
    .ant-dot {
      animation: antBreathe 5.2s ease-in-out infinite;
    }
    @media (prefers-reduced-motion: reduce) {
      .orbit-inner-track, .star-shimmer, .ant-dot { animation: none !important; }
      .motion-only { display: none; }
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


def render_identity_card(m: ProfileMetrics, mode: str) -> str:
    t = THEMES[mode]
    uid = f"cid_{mode}"
    pr_txt = format_kpi(m.merged_prs)
    repo_txt = format_kpi(m.upstream_repos)
    bug_txt = format_kpi(m.bug_reports)
    note_txt = format_kpi(m.field_notes)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{CARD_WIDTH}" height="270" viewBox="0 0 {CARD_WIDTH} 270" fill="none" role="img" aria-label="{esc(DISPLAY_NAME)} identity and upstream metrics">
  <defs>
    <clipPath id="cardClip_{uid}">
      <rect x="1.5" y="1.5" width="401" height="260" rx="8"/>
    </clipPath>
    <linearGradient id="topRule_{uid}" x1="0" y1="0" x2="{CARD_WIDTH}" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{t["accent"]}" stop-opacity="0.96"/>
      <stop offset="65%" stop-color="{t["accent"]}" stop-opacity="0.65"/>
      <stop offset="100%" stop-color="{t["accent"]}" stop-opacity="0.22"/>
    </linearGradient>
    <linearGradient id="glint_{uid}" x1="-140" y1="0" x2="0" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{t["accent_hi"]}" stop-opacity="0"/>
      <stop offset="50%" stop-color="{t["accent_hi"]}" stop-opacity="0.92"/>
      <stop offset="100%" stop-color="{t["accent_hi"]}" stop-opacity="0"/>
      <animate attributeName="x1" values="-140;460;460" keyTimes="0;0.30;1" dur="9s" repeatCount="indefinite"/>
      <animate attributeName="x2" values="0;600;600" keyTimes="0;0.30;1" dur="9s" repeatCount="indefinite"/>
    </linearGradient>
  </defs>
{ANIM_CSS}
  <g clip-path="url(#cardClip_{uid})">
    <rect x="1.5" y="1.5" width="401" height="260" rx="8" fill="{t["canvas"]}"/>
    <rect x="1.5" y="1.5" width="401" height="3" fill="url(#topRule_{uid})"/>
    <rect class="motion-only" x="1.5" y="1.5" width="401" height="3" fill="url(#glint_{uid})"/>
  </g>
  <rect x="1.5" y="1.5" width="401" height="260" rx="8" stroke="{t["border"]}" stroke-width="1"/>

  <text x="22" y="54" fill="{t["fg"]}" font-family="{SANS}" font-size="38" font-weight="700" letter-spacing="-1.5">{esc(DISPLAY_NAME)}</text>
  <text x="120" y="54" fill="{t["subtle"]}" font-family="{MONO}" font-size="14.5">@{esc(USERNAME)}</text>
  <text x="22" y="80" fill="{t["muted"]}" font-family="{SANS}" font-size="13.5">{esc(TAGLINE)}</text>

  <line x1="22" y1="100.5" x2="382" y2="100.5" stroke="{t["divider"]}" stroke-width="1"/>

  <text x="22" y="147" fill="{t["fg"]}" font-family="{MONO}" font-size="34" font-weight="600" letter-spacing="-1.1">{pr_txt}</text>
  <circle cx="{kpi_accent_x(22, pr_txt):.1f}" cy="135" r="3.2" fill="{t["accent"]}"/>
  <text x="22" y="167" fill="{t["muted"]}" font-family="{SANS}" font-size="13">Merged PRs</text>

  <text x="210" y="147" fill="{t["fg"]}" font-family="{MONO}" font-size="34" font-weight="600" letter-spacing="-1.1">{repo_txt}</text>
  <text x="210" y="167" fill="{t["muted"]}" font-family="{SANS}" font-size="13">Repositories</text>

  <text x="22" y="220" fill="{t["fg"]}" font-family="{MONO}" font-size="34" font-weight="600" letter-spacing="-1.1">{bug_txt}</text>
  {star_4pt(kpi_accent_x(22, bug_txt), 208, 4.9, t["gold_fill"], cls="star-shimmer", style="animation-delay:-1.1s")}
  <text x="22" y="240" fill="{t["muted"]}" font-family="{SANS}" font-size="13">Bug reports</text>

  <text x="210" y="220" fill="{t["fg"]}" font-family="{MONO}" font-size="34" font-weight="600" letter-spacing="-1.1">{note_txt}</text>
  <text x="210" y="240" fill="{t["muted"]}" font-family="{SANS}" font-size="13">Field notes</text>
</svg>
"""


def render_orbit_card(m: ProfileMetrics, mode: str) -> str:
    t = THEMES[mode]
    cx, cy = 202.0, 140.0
    r_in, r_out = 54.0, 90.0
    rx_ell, ry_ell = 108.0, 28.0

    tick_lines = []
    for tdeg in (45, 135, 225, 315):
        tr = math.radians(tdeg)
        x1, y1 = cx + (r_out + 0.5) * math.cos(tr), cy + (r_out + 0.5) * math.sin(tr)
        x2, y2 = cx + (r_out + 6.0) * math.cos(tr), cy + (r_out + 6.0) * math.sin(tr)
        tick_lines.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{t["tick"]}" stroke-width="1.2"/>'
        )

    radial_lines = []
    for idx, _ in enumerate(m.orbit):
        r, deg_a, _ = ORBIT_SLOTS[idx]
        if r == r_in:
            rad = math.radians(deg_a)
            x1, y1 = cx + 27.0 * math.cos(rad), cy + 27.0 * math.sin(rad)
            x2, y2 = cx + (r_in - 9.0) * math.cos(rad), cy + (r_in - 9.0) * math.sin(rad)
            radial_lines.append(
                f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{t["radial"]}" stroke-width="1.05"/>'
            )

    back_arc_d = f"M {-rx_ell:.0f} 0 A {rx_ell:.0f} {ry_ell:.0f} 0 0 1 {rx_ell:.0f} 0"
    front_arc_d = f"M {rx_ell:.0f} 0 A {rx_ell:.0f} {ry_ell:.0f} 0 0 1 {-rx_ell:.0f} 0"
    full_ellipse_d = (
        f"M {rx_ell:.0f} 0 A {rx_ell:.0f} {ry_ell:.0f} 0 0 1 {-rx_ell:.0f} 0 "
        f"A {rx_ell:.0f} {ry_ell:.0f} 0 0 1 {rx_ell:.0f} 0 Z"
    )

    trail_svg = []
    for lag, rad_p, op_hi, op_lo in [
        (0.24, 2.0, 0.52, 0.18),
        (0.50, 1.5, 0.28, 0.08),
        (0.78, 1.05, 0.14, 0.04),
    ]:
        trail_svg.append(
            f'<circle class="motion-only" cx="0" cy="0" r="{rad_p:.2f}" fill="{t["accent"]}">'
            f'<animateMotion dur="16s" begin="-{lag:.2f}s" repeatCount="indefinite" path="{full_ellipse_d}"/>'
            f'<animate attributeName="opacity" values="{op_hi:.2f};{op_hi:.2f};{op_lo:.2f};{op_lo:.2f};{op_hi:.2f}" '
            f'keyTimes="0;0.42;0.58;0.92;1" dur="16s" begin="-{lag:.2f}s" repeatCount="indefinite"/>'
            f"</circle>"
        )

    orbit_parts = [
        *tick_lines,
        *radial_lines,
        f'<circle class="orbit-inner-track" cx="{cx:.1f}" cy="{cy:.1f}" r="{r_in:.1f}" stroke="{t["orbit_inner"]}" stroke-width="1.2" stroke-dasharray="3 4"/>',
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r_out:.1f}" stroke="{t["orbit"]}" stroke-width="1.15"/>',
        f'<g transform="translate({cx:.1f}, {cy:.1f}) rotate(-18)">'
        f'<path d="{back_arc_d}" stroke="{t["accent_soft"]}" stroke-width="1.15" stroke-dasharray="3 4" opacity="0.28" fill="none"/>'
        f"</g>",
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="26" stroke="{t["divider"]}" stroke-width="1.05" stroke-dasharray="8 5">'
        f'<animateTransform attributeName="transform" type="rotate" from="360 {cx:.1f} {cy:.1f}" to="0 {cx:.1f} {cy:.1f}" dur="48s" repeatCount="indefinite"/>'
        f"</circle>",
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="21" fill="{t["canvas"]}" stroke="{t["border"]}" stroke-width="1.35"/>',
        kapu_mark(cx - 9.0, cy - 9.0, 1.38, t["fg"]),
        f'<g transform="translate({cx:.1f}, {cy:.1f}) rotate(-18)">'
        f'<path d="{front_arc_d}" stroke="{t["accent_soft"]}" stroke-width="1.35" opacity="0.58" fill="none"/>'
        f'{"".join(trail_svg)}'
        f"<g>"
        f'<circle cx="0" cy="0" r="6.0" fill="none" stroke="{t["accent"]}" stroke-width="1.0" opacity="0.42"/>'
        f'<circle cx="0" cy="0" r="2.7" fill="{t["accent"]}"/>'
        f'<animateMotion dur="16s" repeatCount="indefinite" path="{full_ellipse_d}"/>'
        f'<animate attributeName="opacity" values="0.95;1;0.45;0.45;0.95" keyTimes="0;0.38;0.58;0.90;1" dur="16s" repeatCount="indefinite"/>'
        f"</g>"
        f'<g class="motion-only">'
        f'{star_4pt(0, 0, 3.3, t["gold_fill"])}'
        f'<animateMotion dur="16s" begin="-8s" repeatCount="indefinite" path="{full_ellipse_d}"/>'
        f'<animate attributeName="opacity" values="0.9;0.95;0.38;0.38;0.9" keyTimes="0;0.38;0.58;0.90;1" dur="16s" begin="-8s" repeatCount="indefinite"/>'
        f"</g>"
        f"</g>",
    ]

    max_merged = max((r.merged_prs for r in m.orbit), default=0)
    star_idx = 0
    for idx, repo in enumerate(m.orbit):
        r, deg_a, anchor = ORBIT_SLOTS[idx]
        rad = math.radians(deg_a)
        nx, ny = cx + r * math.cos(rad), cy + r * math.sin(rad)
        if repo.merged_prs > 0:
            is_primary = idx == 0 and repo.merged_prs >= 2 and repo.merged_prs == max_merged
            if is_primary:
                orbit_parts.append(
                    f'<circle class="motion-only" cx="{nx:.1f}" cy="{ny:.1f}" r="8.4" fill="none" stroke="{t["accent"]}" stroke-width="1.05">'
                    f'<animate attributeName="r" values="8.4;16.2;16.2" keyTimes="0;0.65;1" dur="5.2s" repeatCount="indefinite"/>'
                    f'<animate attributeName="opacity" values="0.48;0;0" keyTimes="0;0.65;1" dur="5.2s" repeatCount="indefinite"/>'
                    f"</circle>"
                )
                orbit_parts.append(
                    f'<circle cx="{nx:.1f}" cy="{ny:.1f}" r="8.4" fill="{t["canvas"]}" stroke="{t["accent"]}" stroke-width="1.35"/>'
                )
                orbit_parts.append(f'<circle cx="{nx:.1f}" cy="{ny:.1f}" r="3.6" fill="{t["accent"]}"/>')
            else:
                orbit_parts.append(
                    f'<circle cx="{nx:.1f}" cy="{ny:.1f}" r="6.5" fill="{t["canvas"]}" stroke="{t["accent"]}" stroke-width="1.2"/>'
                )
                orbit_parts.append(f'<circle cx="{nx:.1f}" cy="{ny:.1f}" r="2.9" fill="{t["accent"]}"/>')
            lcol, fw = t["fg"], "600"
        else:
            orbit_parts.append(f'<circle cx="{nx:.1f}" cy="{ny:.1f}" r="6.5" fill="{t["canvas"]}"/>')
            delay = f"-{star_idx * 2.1:.1f}s"
            star_idx += 1
            orbit_parts.append(
                star_4pt(nx, ny, 5.0, t["gold_fill"], cls="star-shimmer", style=f"animation-delay:{delay}")
            )
            lcol, fw = t["muted"], "500"

        dx = 11.5 if anchor == "start" else -11.5
        dy = 4.2
        if deg_a == -90:
            dx, dy = 11.0, 3.8
        elif deg_a == 90:
            dx, dy = -11.0, 4.2
        orbit_parts.append(
            f'<text x="{nx+dx:.1f}" y="{ny+dy:.1f}" text-anchor="{anchor}" '
            f'fill="{lcol}" stroke="{t["canvas"]}" stroke-width="5" paint-order="stroke" stroke-linejoin="round" '
            f'font-family="{MONO}" font-size="12" font-weight="{fw}">{esc(repo.short_name)}</text>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{CARD_WIDTH}" height="270" viewBox="0 0 {CARD_WIDTH} 270" fill="none" role="img" aria-label="{esc(DISPLAY_NAME)} upstream orbit map">
{ANIM_CSS}
  <rect x="1.5" y="1.5" width="401" height="260" rx="8" fill="{t["canvas"]}" stroke="{t["border"]}" stroke-width="1"/>

  <text x="20" y="30" fill="{t["fg"]}" font-family="{SANS}" font-size="14" font-weight="600">Orbit Map</text>
  {antenna_line_mark(382, 25, t)}

  {" ".join(orbit_parts)}

  <circle cx="312" cy="246" r="2.7" fill="{t["accent"]}"/>
  <text x="320" y="250" fill="{t["subtle"]}" font-family="{MONO}" font-size="10.5">PR</text>
  {star_4pt(347, 246, 3.6, t["gold_fill"])}
  <text x="356" y="250" fill="{t["subtle"]}" font-family="{MONO}" font-size="10.5">Report</text>
</svg>
"""


def render_repos_card(m: ProfileMetrics, mode: str) -> str:
    t = THEMES[mode]
    max_total = max((r.total for r in m.footprint), default=1)
    rows = []
    for idx, repo in enumerate(m.footprint):
        ry = 71 + idx * 29
        bar_x = 114
        bar_max_w = 166
        mw = round((repo.merged_prs / max_total) * bar_max_w)
        iw = round((repo.issues / max_total) * bar_max_w)
        if repo.merged_prs and repo.issues:
            meta = (
                f'<tspan fill="{t["fg2"]}">{repo.merged_prs}</tspan><tspan fill="{t["subtle"]}"> PR · </tspan>'
                f'<tspan fill="{t["fg2"]}">{repo.issues}</tspan><tspan fill="{t["subtle"]}"> iss</tspan>'
            )
        elif repo.merged_prs:
            unit = " PRs" if repo.merged_prs > 1 else " PR"
            meta = f'<tspan fill="{t["fg2"]}">{repo.merged_prs}</tspan><tspan fill="{t["subtle"]}">{unit}</tspan>'
        else:
            meta = f'<tspan fill="{t["fg2"]}">{repo.issues}</tspan><tspan fill="{t["subtle"]}"> iss</tspan>'

        rows.append(
            f'<text x="20" y="{ry}" fill="{t["fg2"]}" font-family="{MONO}" font-size="13.5" font-weight="500">{esc(repo.short_name)}</text>'
        )
        rows.append(
            f'<rect x="{bar_x}" y="{ry-9}" width="{bar_max_w}" height="8.5" rx="2.5" fill="{t["track"]}"/>'
        )
        cur_x = float(bar_x)
        if mw > 0:
            w_draw = mw - (2.0 if iw > 0 else 0.0)
            rows.append(
                f'<rect x="{cur_x:.1f}" y="{ry-9}" width="{max(3.0, w_draw):.1f}" height="8.5" rx="2.5" fill="{t["accent"]}"/>'
            )
            cur_x += mw
        if iw > 0:
            rows.append(
                f'<rect x="{cur_x + (1.5 if mw > 0 else 0):.1f}" y="{ry-9}" width="{max(3.0, iw - (1.5 if mw > 0 else 0)):.1f}" height="8.5" rx="2.5" fill="{t["issue_bar"]}"/>'
            )
        rows.append(f'<text x="384" y="{ry}" text-anchor="end" font-family="{MONO}" font-size="12">{meta}</text>')

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{CARD_WIDTH}" height="244" viewBox="0 0 {CARD_WIDTH} 244" fill="none" role="img" aria-label="{esc(DISPLAY_NAME)} upstream repositories">
  <rect x="1.5" y="1.5" width="401" height="236" rx="8" fill="{t["canvas"]}" stroke="{t["border"]}" stroke-width="1"/>
  <text x="20" y="30" fill="{t["fg"]}" font-family="{SANS}" font-size="14.5" font-weight="600">Repositories</text>
  <text x="384" y="30" text-anchor="end" font-family="{MONO}" font-size="11">
    <tspan fill="{t["accent"]}">■</tspan><tspan fill="{t["subtle"]}"> PR  </tspan>
    <tspan fill="{t["issue_bar"]}">■</tspan><tspan fill="{t["subtle"]}"> Issue</tspan>
  </text>
  <line x1="20" y1="43.5" x2="384" y2="43.5" stroke="{t["divider"]}" stroke-width="1"/>
  {" ".join(rows)}
</svg>
"""


def render_languages_card(m: ProfileMetrics, mode: str) -> str:
    t = THEMES[mode]
    lang_cols = [t["lang_1"], t["lang_2"], t["lang_3"], t["lang_4"]]
    cx, cy, r = 108.0, 140.0, 52.0
    total_cnt = sum(c for _, _, c in m.languages)

    ring_parts = [
        f'<circle class="orbit-inner-track" cx="{cx:.1f}" cy="{cy:.1f}" r="66" stroke="{t["divider"]}" stroke-width="1" stroke-dasharray="3 4"/>',
    ]
    for td in (45, 135, 225, 315):
        tr = math.radians(td)
        ring_parts.append(
            f'<line x1="{cx+66.5*math.cos(tr):.1f}" y1="{cy+66.5*math.sin(tr):.1f}" '
            f'x2="{cx+71*math.cos(tr):.1f}" y2="{cy+71*math.sin(tr):.1f}" stroke="{t["tick"]}" stroke-width="1.1"/>'
        )

    if not m.languages:
        ring_parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" stroke="{t["track"]}" stroke-width="13" fill="none"/>')
    elif len(m.languages) == 1:
        ring_parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" stroke="{lang_cols[0]}" stroke-width="13" fill="none"/>')
    else:
        angle = -90.0
        gap = 3.0
        for idx, (_, pct, _) in enumerate(m.languages):
            sweep = max(4.0, (pct / 100.0) * 360.0 - gap)
            col = lang_cols[min(idx, len(lang_cols) - 1)]
            ring_parts.append(
                f'<path d="{polar_arc(cx, cy, r, angle, angle + sweep)}" stroke="{col}" stroke-width="13" stroke-linecap="butt" fill="none"/>'
            )
            angle += sweep + gap

    ring_parts.append(
        f'<text x="{cx:.1f}" y="{cy+4:.1f}" text-anchor="middle" fill="{t["fg"]}" font-family="{MONO}" font-size="24" font-weight="600">{format_kpi(total_cnt)}</text>'
    )
    ring_parts.append(
        f'<text x="{cx:.1f}" y="{cy+21:.1f}" text-anchor="middle" fill="{t["subtle"]}" font-family="{SANS}" font-size="11">total</text>'
    )

    legend_parts = []
    start_y = 95
    for idx, (lname, pct, cnt) in enumerate(m.languages):
        ly = start_y + idx * 31
        col = lang_cols[min(idx, len(lang_cols) - 1)]
        legend_parts.append(f'<rect x="206" y="{ly-10}" width="9" height="9" rx="2" fill="{col}"/>')
        legend_parts.append(
            f'<text x="223" y="{ly-1}" fill="{t["fg2"]}" font-family="{SANS}" font-size="13.5" font-weight="500">{esc(lname)}</text>'
        )
        legend_parts.append(
            f'<text x="384" y="{ly-1}" text-anchor="end" font-family="{MONO}" font-size="12.5">'
            f'<tspan fill="{t["fg"]}" font-weight="600">{pct}%</tspan>'
            f'<tspan fill="{t["subtle"]}"> ({cnt})</tspan></text>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{CARD_WIDTH}" height="244" viewBox="0 0 {CARD_WIDTH} 244" fill="none" role="img" aria-label="{esc(DISPLAY_NAME)} upstream languages">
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


def render_readme(hashes: dict[str, str]) -> str:
    w = str(CARD_WIDTH)
    card_id = picture_tag("card-identity", hashes, w, f"{DISPLAY_NAME} identity and upstream metrics")
    card_orbit = picture_tag("card-orbit", hashes, w, f"{DISPLAY_NAME} upstream orbit map")
    card_repos = picture_tag("card-repos", hashes, w, f"{DISPLAY_NAME} upstream repositories")
    card_langs = picture_tag("card-langs", hashes, w, f"{DISPLAY_NAME} upstream languages")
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

    (root / "README.md").write_text(render_readme(hashes), encoding="utf-8")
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
