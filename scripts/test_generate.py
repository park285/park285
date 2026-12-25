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

    def test_full_orbit_stays_drawn_while_its_tilt_changes_every_lap(self) -> None:
        lap = generate.COMET_LAP_STEPS
        laps = len(generate.COMET_TILTS)
        rests = [generate.comet_tilt(k * lap) for k in range(laps + 1)]
        self.assertGreaterEqual(laps, 3)
        self.assertEqual(rests[-1] - rests[0], 360)
        for k in range(laps):
            self.assertGreater(rests[k + 1] - rests[k], 45)
            self.assertAlmostEqual(rests[k] % 180, generate.COMET_TILTS[k] % 180)
            self.assertEqual(generate.comet_tilt(k * lap + generate.COMET_SWING_STEPS[0]), rests[k])
            self.assertEqual(generate.comet_tilt(k * lap + generate.COMET_SWING_STEPS[1]), rests[k + 1])

        m = generate.compute_metrics(SAMPLE_SNAPSHOT)
        root = ET.fromstring(generate.render_orbit_card(m, "dark"))
        ns = "{http://www.w3.org/2000/svg}"
        reach, minor = generate.COMET_REACH, generate.COMET_MINOR
        shapes = {p.get("id"): p for p in root.iter(f"{ns}path") if p.get("id")}

        def frames(name: str) -> list[list[float]]:
            values = shapes[name][0].attrib["values"].split(";")
            self.assertEqual(shapes[name].attrib["d"], values[0])
            self.assertEqual(values[0], values[-1])
            return [[float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", v)] for v in values]

        widths = []
        for front, back in zip(frames("orbitFront"), frames("orbitBack"), strict=True):
            r = front[2]
            widths.append(r)
            self.assertEqual(front, [-r, 0, r, minor, 0, 0, 0, r, 0])
            self.assertEqual(back, [r, 0, r, minor, 0, 0, 0, -r, 0])
        self.assertEqual((max(widths), min(widths)), (reach, generate.COMET_TIGHT_REACH))

        parents = {child: parent for parent in root.iter() for child in parent}
        rails = [el for el in root.iter(f"{ns}use") if el.get("stroke") == "url(#orbitDepth)"]
        self.assertEqual(sorted(r.attrib["href"] for r in rails), ["#orbitBack", "#orbitFront", "#stillBack", "#stillFront"])
        spins = []
        for rail in rails:
            self.assertEqual(len(rail), 0)
            self.assertIsNone(parents[rail].find(f"{ns}animate"))
            spin = parents[rail].find(f"{ns}animateTransform")
            if spin is not None:
                spins.append(spin.attrib)
        self.assertEqual(len(spins), 2)
        self.assertEqual(spins[0], spins[1])
        flare = generate.THEMES["dark"]["flare"]
        nuclei = [el.attrib["href"] for el in root.iter(f"{ns}use") if el.get("stroke") == flare]
        self.assertEqual(sorted(nuclei), ["#headBack", "#headFront", "#stillFront"])

    def test_comet_moves_without_a_jump_or_a_kink(self) -> None:
        for i in range(generate.COMET_LAP_STEPS * len(generate.COMET_TILTS)):
            before, here, after = (generate.comet_at(i + d) for d in (-1, 0, 1))
            self.assertLess(math.dist((here.x, here.y), (after.x, after.y)), 1.5)
            incoming = math.atan2(here.y - before.y, here.x - before.x)
            outgoing = math.atan2(after.y - here.y, after.x - here.x)
            self.assertLess(abs(math.remainder(outgoing - incoming, math.tau)), math.radians(5))

    def test_comet_dashes_cover_the_whole_orbit(self) -> None:
        m = generate.compute_metrics(SAMPLE_SNAPSHOT)
        root = ET.fromstring(generate.render_orbit_card(m, "dark"))
        dashes = [el for el in root.iter() if el.get("attributeName") == "stroke-dashoffset"]
        lap, half = generate.COMET_LAP_STEPS, generate.COMET_LAP_STEPS // 2
        handoff = generate.COMET_HANDOFF_STEP
        expected = [
            (half, lap, generate.COMET_TAIL),
            (handoff, lap, 0),
            (0, half, generate.COMET_TAIL),
            (0, handoff, 0),
        ]
        for dash, (begin, end, trail) in zip(dashes, expected, strict=True):
            offsets = [float(v) for v in dash.attrib["values"].split(";")]
            times = [float(v) for v in dash.attrib["keyTimes"].split(";")]
            reach = generate.comet_reach(begin)
            length = generate.orbit_length(reach, end) - generate.orbit_length(reach, begin)
            self.assertAlmostEqual(offsets[0], -length, delta=0.01)
            self.assertGreater(offsets[-1], trail)
            self.assertLessEqual(offsets[-3], trail)
            self.assertEqual(times, sorted(times))
            self.assertEqual((times[0], times[-1], len(times)), (0, 1, len(offsets)))

    def test_comet_head_is_never_cut_by_its_tail_the_core_or_the_card(self) -> None:
        glow = 9.0
        step = generate.COMET_HANDOFF_STEP
        reach = generate.comet_reach(step)
        handoff = generate.orbit_point(reach, step)
        front = [generate.orbit_point(reach, i) for i in range(generate.COMET_LAP_STEPS // 2)]
        self.assertGreater(min(math.dist(p, handoff) for p in front), glow)
        self.assertGreater(math.hypot(*handoff), 26 + glow)
        for i in range(generate.COMET_LAP_STEPS * len(generate.COMET_TILTS)):
            y = 153 + generate.comet_at(i).y
            self.assertGreater(y - glow, 43.5)
            self.assertLess(y + glow, 261)

        m = generate.compute_metrics(SAMPLE_SNAPSHOT)
        svg = generate.render_orbit_card(m, "dark")
        comet = svg.index('href="#headBack"')
        for repo in m.orbit:
            self.assertLess(svg.index(f">{repo.short_name}</text>"), comet)
        self.assertLess(svg.rindex('fill="url(#comaPr)"'), comet)
        self.assertLess(svg.rindex('fill="url(#comaReport)"'), comet)
        self.assertLess(svg.rindex('class="pop-in" style="--i:'), comet)

    def test_pulse_peaks_when_the_comet_is_closest(self) -> None:
        cycle = generate.ORBIT_PERIOD * len(generate.COMET_TILTS)
        origin = generate.comet_at(generate.COMET_START_STEP).time
        track = [generate.comet_at(i) for i in range(generate.COMET_LAP_STEPS * len(generate.COMET_TILTS))]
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

    def test_orbit_never_crosses_a_label_or_a_node_even_while_turning(self) -> None:
        longest = 11 * 7.3
        slots = []
        for idx, (r, deg, anchor) in enumerate(generate.ORBIT_SLOTS):
            x, y = r * math.cos(math.radians(deg)), r * math.sin(math.radians(deg))
            left = x + 11.5 if anchor == "start" else x - 11.5 - longest
            slots.append((x, y, 8.4 if idx == 0 else 6.5, left, y + 4.2 - 9.2, y + 4.2 + 2.6))
        for step in range(0, generate.COMET_LAP_STEPS * len(generate.COMET_TILTS), 10):
            a = math.radians(generate.comet_tilt(step))
            reach = generate.comet_reach(step)
            for i in range(0, generate.COMET_LAP_STEPS, 6):
                lx, ly = generate.orbit_point(reach, i)
                px, py = lx * math.cos(a) - ly * math.sin(a), lx * math.sin(a) + ly * math.cos(a)
                for x, y, halo, left, top, bottom in slots:
                    self.assertGreater(math.dist((px, py), (x, y)), halo + 2)
                    gap = math.hypot(max(left - px, 0, px - left - longest), max(top - py, 0, py - bottom))
                    self.assertGreater(gap, 2)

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
