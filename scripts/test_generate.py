import io
import json
import math
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import generate


SAMPLE_SNAPSHOT = {
    "prs": [
        {"nameWithOwner": "podman-container-tools/podman", "language": "Go", "stars": 25000},
        {"nameWithOwner": "podman-container-tools/podman", "language": "Go", "stars": 25000},
        {"nameWithOwner": "tokio-rs/tokio", "language": "Rust", "stars": 28000},
        {"nameWithOwner": "quinn-rs/quinn", "language": "Rust", "stars": 4500},
        {"nameWithOwner": "valkey-io/valkey-go", "language": "Go", "stars": 500},
        {"nameWithOwner": "rustls/rustls", "language": "Rust", "stars": 7000},
    ],
    "issues": [
        {"nameWithOwner": "tokio-rs/tokio", "language": "Rust", "stars": 28000},
        {"nameWithOwner": "quinn-rs/quinn", "language": "Rust", "stars": 4500},
        {"nameWithOwner": "quinn-rs/quinn", "language": "Rust", "stars": 4500},
        {"nameWithOwner": "golang/go", "language": "Go", "stars": 130000},
        {"nameWithOwner": "jackc/pgx", "language": "Go", "stars": 12000},
        {"nameWithOwner": "valkey-io/valkey-go", "language": "Go", "stars": 500},
        {"nameWithOwner": "firebase/firebase-android-sdk", "language": "Java", "stars": 2400},
        {"nameWithOwner": "rustls/rustls", "language": "Rust", "stars": 7000},
        {"nameWithOwner": "FxEmbed/FxEmbed", "language": "TypeScript", "stars": 3000},
        {"nameWithOwner": "googleapis/go-genai", "language": "Go", "stars": 1000},
    ],
    "field_notes": 7,
}


class GenerateProfileTests(unittest.TestCase):
    def test_metrics_aggregation_and_rounding(self) -> None:
        m = generate.compute_metrics(SAMPLE_SNAPSHOT)
        self.assertEqual(m.merged_prs, 6)
        self.assertEqual(m.upstream_repos, 10)
        self.assertEqual(m.bug_reports, 10)
        self.assertEqual(m.field_notes, 7)
        self.assertEqual(
            [r.short_name for r in m.footprint],
            ["quinn", "podman", "tokio", "rustls", "valkey-go", "golang/go"],
        )
        self.assertEqual(sum(pct for _, pct, _ in m.languages), 100)
        self.assertEqual(
            [(name, pct) for name, pct, _ in m.languages],
            [("Go", 44), ("Rust", 44), ("Java", 6), ("TypeScript", 6)],
        )
        self.assertEqual(len(m.orbit), 8)
        self.assertEqual(m.orbit[0].short_name, "podman")
        self.assertEqual(m.orbit[5].short_name, "golang/go")
        self.assertEqual(m.orbit[6].short_name, "pgx")

    def test_many_languages_collapse_to_top3_plus_other(self) -> None:
        snap = {
            "prs": [
                {"nameWithOwner": "a/r1", "language": "Rust"},
                {"nameWithOwner": "a/r2", "language": "Go"},
                {"nameWithOwner": "a/r3", "language": "Python"},
                {"nameWithOwner": "a/r4", "language": "Java"},
                {"nameWithOwner": "a/r5", "language": "TypeScript"},
            ],
            "issues": [],
            "field_notes": 1,
        }
        m = generate.compute_metrics(snap)
        self.assertEqual(len(m.languages), 4)
        self.assertEqual(m.languages[-1][0], "Other")
        self.assertEqual(sum(pct for _, pct, _ in m.languages), 100)

    def test_short_repo_name_handles_short_and_long(self) -> None:
        self.assertEqual(generate.short_repo_name("golang/go"), "golang/go")
        self.assertEqual(generate.short_repo_name("podman-container-tools/podman"), "podman")
        truncated = generate.short_repo_name("firebase/firebase-android-sdk", max_len=11)
        self.assertLessEqual(len(truncated), 11)
        self.assertTrue(truncated.endswith("…"))

    def test_generated_modular_svgs_are_valid_xml_and_deterministic(self) -> None:
        m = generate.compute_metrics(SAMPLE_SNAPSHOT)
        with tempfile.TemporaryDirectory() as tmp1, tempfile.TemporaryDirectory() as tmp2:
            h1 = generate.write_outputs(Path(tmp1), m)
            h2 = generate.write_outputs(Path(tmp2), m)
            self.assertEqual(h1, h2)
            self.assertEqual(len(h1), 8)
            for name in h1:
                svg_text = (Path(tmp1) / "assets" / name).read_text(encoding="utf-8")
                root = ET.fromstring(svg_text)
                self.assertTrue(root.tag.endswith("svg"))
                self.assertEqual(root.attrib.get("width"), str(generate.CARD_WIDTH))
                for ch in svg_text:
                    self.assertFalse(0xAC00 <= ord(ch) <= 0xD7A3)
            readme = (Path(tmp1) / "README.md").read_text(encoding="utf-8")
            for base in ("card-identity", "card-orbit", "card-repos", "card-langs"):
                self.assertIn(f"{base}-dark.svg?v={h1[f'{base}-dark.svg']}", readme)
                self.assertIn(f"{base}-light.svg?v={h1[f'{base}-light.svg']}", readme)
            self.assertIn(f'width="{generate.CARD_WIDTH}"', readme)

    def test_single_language_uses_full_circle_ring(self) -> None:
        snap = {"prs": [{"nameWithOwner": "tokio-rs/tokio", "language": "Rust"}], "issues": [], "field_notes": 1}
        m = generate.compute_metrics(snap)
        svg = generate.render_languages_card(m, "dark")
        root = ET.fromstring(svg)
        self.assertTrue(root.tag.endswith("svg"))
        self.assertIn('r="52.0"', svg)

    def test_graphql_search_excludes_private_and_own_repos(self) -> None:
        payload = {
            "data": {
                "search": {
                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                    "nodes": [
                        {
                            "repository": {
                                "nameWithOwner": "acme/private-internal",
                                "isPrivate": True,
                                "stargazerCount": 999,
                                "primaryLanguage": {"name": "Rust"},
                            }
                        },
                        {
                            "repository": {
                                "nameWithOwner": f"{generate.USERNAME}/own-repo",
                                "isPrivate": False,
                                "stargazerCount": 50,
                                "primaryLanguage": {"name": "Rust"},
                            }
                        },
                        {
                            "repository": {
                                "nameWithOwner": "tokio-rs/tokio",
                                "isPrivate": False,
                                "stargazerCount": 28000,
                                "primaryLanguage": {"name": "Rust"},
                            }
                        },
                    ],
                }
            }
        }
        fake_resp = mock.MagicMock()
        fake_resp.__enter__.return_value = io.BytesIO(json.dumps(payload).encode("utf-8"))
        with mock.patch("urllib.request.urlopen", return_value=fake_resp):
            repos = generate.graphql_search_repos("is:pr", "dummy-token")
        self.assertEqual(
            repos,
            [{"nameWithOwner": "tokio-rs/tokio", "language": "Rust", "stars": 28000}],
        )

    def test_reduced_motion_stops_every_moving_element(self) -> None:
        m = generate.compute_metrics(SAMPLE_SNAPSHOT)
        for fn in (
            generate.render_identity_card,
            generate.render_orbit_card,
            generate.render_repos_card,
            generate.render_languages_card,
        ):
            svg = fn(m, "dark")
            self.assertRegex(svg, r"prefers-reduced-motion: reduce\) \{\s+\* \{ animation: none !important; \}")
            root = ET.fromstring(svg)
            parents = {child: parent for parent in root.iter() for child in parent}
            for el in root.iter():
                if el.tag.rsplit("}", 1)[-1] not in ("animate", "animateMotion", "animateTransform"):
                    continue
                classes: set[str] = set()
                node = el
                while node in parents:
                    node = parents[node]
                    classes.update(node.get("class", "").split())
                self.assertIn("motion-only", classes)

    def test_drifting_dashes_loop_without_a_jump(self) -> None:
        m = generate.compute_metrics(SAMPLE_SNAPSHOT)
        for fn in (generate.render_orbit_card, generate.render_languages_card):
            svg = fn(m, "dark")
            (drift,) = map(int, re.findall(r"stroke-dashoffset: -(\d+);", svg))
            tracks = [el for el in ET.fromstring(svg).iter() if el.get("class") == "orbit-inner-track"]
            self.assertTrue(tracks)
            for el in tracks:
                period = sum(int(v) for v in el.attrib["stroke-dasharray"].split())
                self.assertEqual(drift % period, 0)
                self.assertEqual(int(el.attrib["pathLength"]) % period, 0)

    def test_odometer_rests_on_the_real_value(self) -> None:
        for value in (0, 6, 10, 99, 128):
            root = ET.fromstring(f'<svg>{generate.odometer("k", value, 20, 147, 34, 19.3, "#fff")}</svg>')
            resting = [el.text or "" for el in root.iter("tspan") if float(el.attrib["y"]) == 147]
            self.assertEqual("".join(resting), generate.format_kpi(value))

    def test_one_orbit_keeps_its_size_and_only_turns(self) -> None:
        m = generate.compute_metrics(SAMPLE_SNAPSHOT)
        root = ET.fromstring(generate.render_orbit_card(m, "dark"))
        ns = "{http://www.w3.org/2000/svg}"
        parents = {child: parent for parent in root.iter() for child in parent}
        flare = generate.THEMES["dark"]["flare"]
        on_orbit = [el for el in root.iter(f"{ns}use") if el.attrib["href"] == "#cometOrbit"]
        for paint in ("url(#orbitDepth)", flare):
            shown = {"motion-only": 0, "still-only": 0}
            for el in on_orbit:
                if el.get("stroke") != paint:
                    continue
                while el in parents:
                    el = parents[el]
                    for name in shown.keys() & set(el.get("class", "").split()):
                        shown[name] += 1
            self.assertEqual(shown, {"motion-only": 1, "still-only": 1})

        moving = set()
        for el in on_orbit:
            while el in parents:
                moving |= {(c.attrib["attributeName"], c.get("type")) for c in el if c.tag.startswith(f"{ns}animate")}
                el = parents[el]
        self.assertEqual(moving, {("transform", "rotate"), ("stroke-dashoffset", None)})

    def test_orbit_turns_to_a_new_tilt_every_lap(self) -> None:
        lap, whole = generate.COMET_LAP_STEPS, generate.COMET_LAPS * generate.COMET_LAP_STEPS
        tilts = [generate.comet_tilt(k * lap - 1) for k in range(1, generate.COMET_LAPS + 1)]
        self.assertEqual(len(set(tilts)), generate.COMET_LAPS)
        for before, after in zip([tilts[-1], *tilts], tilts):
            self.assertGreaterEqual(abs(after - before), 20)

        turn = ET.fromstring(generate.comet_turn())
        values = [float(v) for v in turn.attrib["values"].split(";")]
        splines = [[float(v) for v in spline.split()] for spline in turn.attrib["keySplines"].split(";")]
        self.assertEqual(len(splines), len(values) - 1)
        for step in range(whole):
            k, part = divmod(step * len(splines) / whole, 1)
            x1, y1, x2, y2 = splines[int(k)]
            # 첫 제어점과 끝 제어점의 x가 1/3, 2/3이면 곡선의 매개변수가 시간과 같다.
            self.assertLess(abs(x1 - 1 / 3) + abs(x2 - 2 / 3), 1e-4)
            eased = 3 * (1 - part) ** 2 * part * y1 + 3 * (1 - part) * part**2 * y2 + part**3
            drawn = values[int(k)] + (values[int(k) + 1] - values[int(k)]) * eased
            self.assertAlmostEqual(drawn, generate.comet_tilt(step), delta=0.01)

        ride = ET.fromstring(generate.comet_ride())
        lag = float(turn.attrib["begin"][:-1]) - float(ride.attrib["begin"][:-1])
        self.assertAlmostEqual(math.remainder(lag, generate.ORBIT_PERIOD), 0, delta=0.002)

    def test_comet_moves_without_a_jump(self) -> None:
        whole = generate.COMET_LAPS * generate.COMET_LAP_STEPS
        points = [generate.comet_at(i) for i in range(-1, whole + 2)]
        self.assertAlmostEqual(math.dist((points[1].x, points[1].y), (points[-2].x, points[-2].y)), 0)
        for before, here, after in zip(points, points[1:], points[2:]):
            arrive = (here.x - before.x, here.y - before.y)
            leave = (after.x - here.x, after.y - here.y)
            self.assertLess(math.hypot(*leave), 4.5)
            self.assertLess(math.dist(arrive, leave), 0.25)

    def test_comet_dash_runs_along_the_whole_orbit(self) -> None:
        m = generate.compute_metrics(SAMPLE_SNAPSHOT)
        root = ET.fromstring(generate.render_orbit_card(m, "dark"))
        ns = "{http://www.w3.org/2000/svg}"
        orbit = next(p for p in root.iter(f"{ns}path") if p.get("id") == "cometOrbit")
        self.assertRegex(orbit.attrib["d"], r"^M[-\d. L]+Z$")
        spots = [[float(v) for v in spot.split()] for spot in orbit.attrib["d"][1:-1].split("L")]
        self.assertEqual(len(spots), generate.COMET_LAP_STEPS)
        for x, y in spots:
            self.assertAlmostEqual(math.hypot(x / generate.COMET_REACH, y / generate.CORE_RING), 1, delta=0.001)

        whole = generate.orbit_lengths()[-1]
        self.assertAlmostEqual(sum(math.dist(a, b) for a, b in zip(spots, [*spots[1:], spots[0]])), whole, delta=0.1)
        self.assertAlmostEqual(float(orbit.attrib["pathLength"]), whole, delta=0.05)
        dash = next(el for el in root.iter() if el.get("attributeName") == "stroke-dashoffset")
        offsets = [float(v) for v in dash.attrib["values"].split(";")]
        self.assertEqual(len(offsets), generate.COMET_LAP_STEPS + 1)
        self.assertAlmostEqual(offsets[0], -whole, delta=0.01)
        self.assertEqual(offsets[-1], 0)
        self.assertEqual(offsets, sorted(offsets))
        periods = [
            sum(map(float, el.attrib["stroke-dasharray"].split()))
            for el in root.iter()
            if el.get("stroke-dasharray") and any(c.get("href") == "#cometOrbit" for c in [el, *el])
        ]
        self.assertGreater(len(periods), 2)
        for period in periods:
            self.assertAlmostEqual(period, float(orbit.attrib["pathLength"]), delta=0.001)

    def test_comet_head_is_never_hidden_or_cut(self) -> None:
        glow = 9.0
        for i in range(generate.COMET_LAPS * generate.COMET_LAP_STEPS):
            here = generate.comet_at(i)
            self.assertGreater(math.hypot(here.x, here.y) - 2.4, 21)
            self.assertGreater(153 + here.y - glow, 43.5)
            self.assertLess(153 + here.y + glow, 261)

        m = generate.compute_metrics(SAMPLE_SNAPSHOT)
        svg = generate.render_orbit_card(m, "dark")
        comet = svg.index('href="#cometOrbit"')
        for repo in m.orbit:
            self.assertLess(svg.index(f">{repo.short_name}</text>"), comet)
        for below in ('class="pop-in"', 'fill="url(#comaPr)"', 'fill="url(#comaReport)"'):
            self.assertLess(svg.rindex(below), comet)

    def test_pulse_peaks_when_the_comet_is_closest(self) -> None:
        cycle = generate.ORBIT_PERIOD * generate.COMET_LAPS
        origin = generate.comet_at(generate.COMET_START_STEP).time
        track = [generate.comet_at(i) for i in range(generate.COMET_LAPS * generate.COMET_LAP_STEPS)]
        for r, deg, _ in generate.ORBIT_SLOTS:
            x, y = r * math.cos(math.radians(deg)), r * math.sin(math.radians(deg))
            closest = min(track, key=lambda p: math.dist((p.x, p.y), (x, y)))
            passes = generate.comet_passes(x, y)
            self.assertTrue(any(math.isclose(at, closest.time) for at in passes))
            pulse = ET.fromstring(generate.pass_pulse("opacity", 0, 1, 0, passes))
            values = pulse.attrib["values"].split(";")
            times = [float(v) for v in pulse.attrib["keyTimes"].split(";")]
            self.assertEqual((times[0], times[-1]), (0, 1))
            self.assertEqual(times, sorted(times))
            begin = float(pulse.attrib["begin"][:-1])
            peaks = [(begin + at * cycle + origin) % cycle for v, at in zip(values, times) if v == "1"]
            for got, want in zip(peaks, passes, strict=True):
                self.assertAlmostEqual(got, want % cycle, delta=0.01)

    def test_orbit_never_sweeps_over_a_label_or_a_node(self) -> None:
        m = generate.compute_metrics(SAMPLE_SNAPSHOT)
        root = ET.fromstring(generate.render_orbit_card(m, "dark"))
        texts = {el.text: el for el in root.iter("{http://www.w3.org/2000/svg}text")}
        longest = 11 * 7.3
        outer = max(r for r, _, _ in generate.ORBIT_SLOTS)
        slots = []
        for idx, (repo, (r, deg, anchor)) in enumerate(zip(m.orbit, generate.ORBIT_SLOTS, strict=True)):
            x, y = r * math.cos(math.radians(deg)), r * math.sin(math.radians(deg))
            start, base = float(texts[repo.short_name].attrib["x"]) - 202, float(texts[repo.short_name].attrib["y"]) - 153
            left = start if anchor == "start" else start - longest
            slots.append((x, y, 8.4 if idx == 0 else 6.5, left, base - 9.2, base + 2.6))
            if r < outer:
                end = abs(start) + len(repo.short_name) * 7.3
                self.assertLess(max(math.hypot(end, base), math.hypot(end, base - 8.4)), outer - 0.5)
        # 기울기가 바뀌는 동안에도 궤도 선 전체가 이름과 점을 비켜 가야 한다.
        shape = [generate.orbit_point(i) for i in range(0, generate.COMET_LAP_STEPS, 2)]
        for tilt in range(min(generate.COMET_TILTS), max(generate.COMET_TILTS) + 1):
            c, s = math.cos(math.radians(tilt)), math.sin(math.radians(tilt))
            for u, v in shape:
                px, py = u * c - v * s, u * s + v * c
                for x, y, halo, left, top, bottom in slots:
                    self.assertGreater(math.dist((px, py), (x, y)), halo + 3)
                    gap = math.hypot(max(left - px, 0, px - left - longest), max(top - py, 0, py - bottom))
                    self.assertGreater(gap, 3)

    def test_outer_orbit_labels_stay_outside_the_ring(self) -> None:
        outer = max(r for r, _, _ in generate.ORBIT_SLOTS)
        for r, deg, anchor in generate.ORBIT_SLOTS:
            if r != outer:
                continue
            x, y = r * math.cos(math.radians(deg)), r * math.sin(math.radians(deg))
            start = x + (11.5 if anchor == "start" else -11.5)
            for corner_y in (y - 5.0, y + 5.0):
                self.assertGreater(math.hypot(start, corner_y), outer + 1.0)

    def test_readme_alt_text_carries_the_numbers(self) -> None:
        m = generate.compute_metrics(SAMPLE_SNAPSHOT)
        with tempfile.TemporaryDirectory() as tmp:
            generate.write_outputs(Path(tmp), m)
            readme = (Path(tmp) / "README.md").read_text(encoding="utf-8")
        self.assertIn("6 merged PRs, 10 repositories, 10 bug reports, 7 field notes", readme)
        self.assertIn("quinn 1 PR and 2 issues", readme)
        self.assertIn("Go 44%", readme)

    def test_empty_snapshot_does_not_crash(self) -> None:
        m = generate.compute_metrics({"prs": [], "issues": [], "field_notes": 0})
        for fn in (
            generate.render_identity_card,
            generate.render_orbit_card,
            generate.render_repos_card,
            generate.render_languages_card,
        ):
            ET.fromstring(fn(m, "dark"))
            ET.fromstring(fn(m, "light"))


if __name__ == "__main__":
    unittest.main()
