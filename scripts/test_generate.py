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

    def test_one_comet_rides_one_orbit_that_only_tilts(self) -> None:
        m = generate.compute_metrics(SAMPLE_SNAPSHOT)
        root = ET.fromstring(generate.render_orbit_card(m, "dark"))
        ns = "{http://www.w3.org/2000/svg}"
        moving = [g for g in root.iter(f"{ns}g") if any(c.tag == f"{ns}animateTransform" and c.get("type") == "rotate" for c in g)]
        for arc in (f"M {-generate.ORBIT_REACH:.0f} 0 A", f"M {generate.ORBIT_REACH:.0f} 0 A"):
            lines = [p for g in moving for p in g.iterfind(f"{ns}path") if p.attrib["d"].startswith(arc)]
            self.assertEqual(len(lines), 1)
            self.assertEqual(list(lines[0]), [])
        self.assertEqual(len({tuple(sorted(c.attrib.items())) for g in moving for c in g if c.get("type") == "rotate"}), 1)

        layers = [g for g in root.iter(f"{ns}g") if g.find(f"{ns}animateMotion") is not None]
        self.assertEqual(len(layers), 2)
        scales = {next(layer.iter(f"{ns}animateTransform")).attrib["values"] for layer in layers}
        self.assertEqual(len(scales), 1)
        shown = []
        for layer in layers:
            glow = next(layer.iter(f"{ns}animate"))
            values = [float(v) for v in glow.attrib["values"].split(";")]
            shown.append((values, [float(v) for v in glow.attrib["keyTimes"].split(";")]))
        (back, back_keys), (front, front_keys) = shown
        self.assertEqual((back[:2], back_keys[:3]), ([0, 0], [0, 0.5, 0.5]))
        self.assertEqual((front[-2:], front_keys[-3:]), ([0, 0], [0.5, 0.5, 1]))
        self.assertEqual((front[-3], front[0]), (back[2], back[-1]))
        self.assertGreater(min(back[2:] + front[:-2]), 0.4)

    def test_orbit_turns_smoothly_to_another_tilt_every_lap(self) -> None:
        laps = len(generate.ORBIT_TILTS)
        turn = ET.fromstring(generate.orbit_turn())
        values = [float(v) for v in turn.attrib["values"].split(";")]
        keys = [float(v) for v in turn.attrib["keyTimes"].split(";")]
        self.assertEqual((values[0], keys[0], keys[-1]), (values[-1], 0, 1))
        self.assertEqual(len(turn.attrib["keySplines"].split(";")), len(keys) - 1)
        self.assertEqual(set(turn.attrib["keySplines"].split(";")), {"0.33333 0 0.66667 1"})
        for k in range(laps * 400):
            lap = k / 400
            i = max(j for j, key in enumerate(keys[:-1]) if key <= lap / laps)
            part = (lap / laps - keys[i]) / (keys[i + 1] - keys[i])
            drawn = values[i] + (values[i + 1] - values[i]) * part * part * (3 - 2 * part)
            self.assertAlmostEqual(drawn, generate.orbit_tilt(lap), delta=0.01)
            self.assertLess(abs(generate.orbit_tilt(lap + 1 / 400) - generate.orbit_tilt(lap)), 0.4)
        for lap in range(laps):
            self.assertGreaterEqual(abs(generate.orbit_tilt(lap + 0.9) - generate.orbit_tilt(lap)), 20)

    def test_orbit_line_never_touches_a_label_while_it_tilts(self) -> None:
        longest = 11 * 7.3
        for tilt in range(min(generate.ORBIT_TILTS), max(generate.ORBIT_TILTS) + 1):
            c, s = math.cos(math.radians(tilt)), math.sin(math.radians(tilt))
            for k in range(360):
                u = generate.ORBIT_REACH * math.cos(math.radians(k))
                v = generate.ORBIT_DEPTH * math.sin(math.radians(k))
                px, py = u * c - v * s, u * s + v * c
                for r, deg, anchor in generate.ORBIT_SLOTS:
                    x, y = r * math.cos(math.radians(deg)), r * math.sin(math.radians(deg))
                    left = x + 11.5 if anchor == "start" else x - 11.5 - longest
                    top, bottom = y + 4.2 - 9.2, y + 4.2 + 2.6
                    gap = math.hypot(max(left - px, 0, px - left - longest), max(top - py, 0, py - bottom))
                    self.assertGreater(gap, 2.7)

    def test_pulse_starts_when_the_comet_is_closest(self) -> None:
        laps = len(generate.ORBIT_TILTS)
        cycle = laps * generate.ORBIT_PERIOD
        for r, deg, _ in generate.ORBIT_SLOTS:
            x, y = r * math.cos(math.radians(deg)), r * math.sin(math.radians(deg))
            passes = generate.orbit_passes(x, y)
            self.assertEqual([int(at) for at in passes], list(range(laps)))
            for lap, at in enumerate(passes):
                near = {p[0]: math.dist(p[1:], (x, y)) for p in generate.comet_track() if int(p[0]) == lap}
                self.assertEqual(near[at], min(near.values()))
            pulse = ET.fromstring(generate.pass_pulse("opacity", "0;1;0;0", passes))
            values = pulse.attrib["values"].split(";")
            keys = [float(v) for v in pulse.attrib["keyTimes"].split(";")]
            self.assertEqual((keys[0], keys[-1], len(keys)), (0, 1, len(values)))
            self.assertEqual(keys, sorted(keys))
            begin = float(pulse.attrib["begin"][:-1])
            peaks = [(begin + key * cycle) % cycle for value, key in zip(values, keys) if value == "1"]
            for got, at in zip(peaks, passes, strict=True):
                self.assertAlmostEqual(got, (generate.COMET_LAG + at * generate.ORBIT_PERIOD) % cycle, delta=0.02)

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
