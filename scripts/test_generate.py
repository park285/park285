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

    def test_pulse_fires_when_the_comet_reaches_the_node(self) -> None:
        for orbit in generate.COMET_ORBITS:
            for deg in (40, 90, 180, 290):
                swing = math.radians(deg)
                found, at = generate.nearest_pass(*generate.orbit_point(orbit, swing), generate.COMET_ORBITS)
                self.assertIs(found, orbit)
                self.assertAlmostEqual(
                    (at / orbit.period + orbit.phase) % 1.0, generate.orbit_time(orbit, swing), places=3
                )

    def test_comet_heads_stay_on_their_rails(self) -> None:
        m = generate.compute_metrics(SAMPLE_SNAPSHOT)
        root = ET.fromstring(generate.render_orbit_card(m, "dark"))
        ns = "{http://www.w3.org/2000/svg}"
        parents = {child: parent for parent in root.iter() for child in parent}

        def compose(a: tuple[float, ...], b: tuple[float, ...]) -> tuple[float, ...]:
            return (
                a[0] * b[0] + a[2] * b[1],
                a[1] * b[0] + a[3] * b[1],
                a[0] * b[2] + a[2] * b[3],
                a[1] * b[2] + a[3] * b[3],
                a[0] * b[4] + a[2] * b[5] + a[4],
                a[1] * b[4] + a[3] * b[5] + a[5],
            )

        def rotation(deg: float) -> tuple[float, ...]:
            a = math.radians(deg)
            return (math.cos(a), math.sin(a), -math.sin(a), math.cos(a), 0, 0)

        def matrix(el: ET.Element, clock: float) -> tuple[float, ...]:
            out: tuple[float, ...] = (1, 0, 0, 1, 0, 0)
            for name, args in re.findall(r"(\w+)\(([^)]*)\)", el.get("transform", "")):
                v = [float(n) for n in args.split()]
                if name == "rotate":
                    out = compose(out, rotation(v[0]))
                elif name == "scale":
                    out = compose(out, (v[0], 0, 0, v[-1], 0, 0))
                else:
                    out = compose(out, (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0))
            spin = el.find(f"{ns}animateTransform[@type='rotate']")
            if spin is not None:
                values = [float(n) for n in spin.attrib["values"].split(";")]
                times = [float(n) for n in spin.attrib["keyTimes"].split(";")]
                self.assertEqual(times, sorted(times))
                self.assertEqual((times[0], times[-1]), (0, 1))
                at = (clock - float(spin.attrib["begin"][:-1])) / float(spin.attrib["dur"][:-1]) % 1.0
                k = next(i for i in range(1, len(times)) if at <= times[i])
                mix = (at - times[k - 1]) / (times[k] - times[k - 1])
                out = compose(out, rotation(values[k - 1] + (values[k] - values[k - 1]) * mix))
            return out

        comets = [g for g in root.iter(f"{ns}g") if g.get("mask") == "url(#orbitDepth)"]
        self.assertEqual(len(comets), len(generate.COMET_ORBITS))
        for frame in comets:
            rail = frame.find(f"{ns}ellipse")
            moving = frame.find(f"{ns}g[@class='motion-only fade-in']")
            assert rail is not None and moving is not None
            head = next(el for el in moving.iter(f"{ns}circle"))
            for clock in (0.0, 1.7, 5.3, 9.9, 14.2, 31.4):
                chain: tuple[float, ...] = (1, 0, 0, 1, 0, 0)
                node = parents[head]
                while node is not frame:
                    chain = compose(matrix(node, clock), chain)
                    node = parents[node]
                x = (chain[4] - float(rail.attrib["cx"])) / float(rail.attrib["rx"])
                y = chain[5] / float(rail.attrib["ry"])
                self.assertAlmostEqual(math.hypot(x, y), 1.0, places=4)
                upright = compose(matrix(frame, clock), chain)
                for got, want in zip(upright[:4], (1, 0, 0, 1)):
                    self.assertAlmostEqual(got, want, places=4)

    def test_comets_follow_distinct_paths_and_speed_up_near_the_core(self) -> None:
        orbits = generate.COMET_ORBITS
        self.assertEqual(len({o.heading for o in orbits}), len(orbits))
        self.assertEqual(len({o.period for o in orbits}), len(orbits))
        for orbit in orbits:
            near_core = generate.orbit_time(orbit, math.radians(270)) - generate.orbit_time(orbit, math.radians(90))
            self.assertLess(near_core, 0.4)

    def test_comet_rails_never_run_under_a_label(self) -> None:
        halo, longest = 2.0, 11 * 7.3
        rails = [generate.orbit_point(o, math.tau * k / 720) for o in generate.COMET_ORBITS for k in range(720)]
        for r, deg, anchor in generate.ORBIT_SLOTS:
            x, y = r * math.cos(math.radians(deg)), r * math.sin(math.radians(deg))
            left = x + 11.5 if anchor == "start" else x - 11.5 - longest
            top, bottom = y + 4.2 - 9.2, y + 4.2 + 2.6
            for px, py in rails:
                gap = math.hypot(max(left - px, 0, px - left - longest), max(top - py, 0, py - bottom))
                self.assertGreater(gap, halo)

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
