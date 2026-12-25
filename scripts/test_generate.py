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

    def test_single_comet_changes_orbit_every_lap(self) -> None:
        orbits = generate.COMET_ORBITS
        track = generate.comet_track()
        self.assertGreaterEqual(len(orbits), 3)
        for k, orbit in enumerate(orbits):
            far = track[k * generate.COMET_LAP_STEPS]
            a = math.radians(orbit.heading)
            reach = orbit.reach * (1 + generate.COMET_ECCENTRICITY)
            self.assertAlmostEqual(far.x, reach * math.cos(a), places=6)
            self.assertAlmostEqual(far.y, reach * math.sin(a), places=6)
            self.assertGreater((orbits[(k + 1) % len(orbits)].heading - orbit.heading) % 360, 45)
        m = generate.compute_metrics(SAMPLE_SNAPSHOT)
        root = ET.fromstring(generate.render_orbit_card(m, "dark"))
        nuclei = [el for el in root.iter() if el.get("stroke") == generate.THEMES["dark"]["flare"]]
        stills = [el for el in nuclei if el.get("href") == "#orbit0Front"]
        self.assertEqual(len(nuclei), 2 * len(orbits) + 1)
        self.assertEqual(len(stills), 2)

    def test_comet_changes_orbit_without_a_jump_or_a_kink(self) -> None:
        track = generate.comet_track()
        steps = len(track) - 1
        for i in range(steps):
            before, here, after = (generate.comet_at(i + d) for d in (-1, 0, 1))
            self.assertLess(math.dist((here.x, here.y), (after.x, after.y)), 1.0)
            self.assertGreater(after.time, here.time)
            incoming = math.atan2(here.y - before.y, here.x - before.x)
            outgoing = math.atan2(after.y - here.y, after.x - here.x)
            self.assertLess(abs(math.remainder(outgoing - incoming, math.tau)), math.radians(4))
            speeds = [
                (b.run - a.run) / (b.time - a.time) for a, b in ((before, here), (here, after))
            ]
            self.assertLess(max(speeds) / min(speeds), 1.06)

    def test_comet_dash_runs_along_the_drawn_orbit(self) -> None:
        m = generate.compute_metrics(SAMPLE_SNAPSHOT)
        root = ET.fromstring(generate.render_orbit_card(m, "dark"))
        ns = "{http://www.w3.org/2000/svg}"
        shapes: dict[str, tuple[tuple[float, float], tuple[float, float], float]] = {}
        for path in root.iter(f"{ns}path"):
            if not path.get("id", "").startswith("orbit"):
                continue
            nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", path.attrib["d"])]
            pts = list(zip(nums[::2], nums[1::2]))
            length, prev = 0.0, pts[0]
            for a, b, c, d in zip(pts[0::3], pts[1::3], pts[2::3], pts[3::3]):
                for n in range(1, 41):
                    u = n / 40
                    w = ((1 - u) ** 3, 3 * u * (1 - u) ** 2, 3 * u * u * (1 - u), u**3)
                    cur = tuple(sum(k * p[axis] for k, p in zip(w, (a, b, c, d))) for axis in (0, 1))
                    length += math.dist(prev, cur)
                    prev = cur
            shapes[path.attrib["id"]] = (pts[0], pts[-1], length)
        laps = len(generate.COMET_ORBITS)
        self.assertEqual(len(shapes), 2 * laps)
        for k in range(laps):
            self.assertLess(math.dist(shapes[f"orbit{k}Front"][1], shapes[f"orbit{k}Back"][0]), 0.02)
            self.assertLess(math.dist(shapes[f"orbit{k}Front"][0], shapes[f"orbit{(k + 1) % laps}Back"][1]), 0.02)
        runs = 0
        for group in root.iter(f"{ns}g"):
            dash = group.find(f"{ns}animate[@attributeName='stroke-dashoffset']")
            if dash is None:
                continue
            shape = next(el for el in group.iter(f"{ns}use")).attrib["href"][1:]
            offsets = [float(v) for v in dash.attrib["values"].split(";")]
            self.assertAlmostEqual(-offsets[0], shapes[shape][2], delta=0.05)
            self.assertGreater(offsets[-1], generate.COMET_TAIL)
            self.assertEqual(offsets, sorted(offsets))
            self.assertEqual(len(offsets), len(dash.attrib["keyTimes"].split(";")))
            runs += 1
        self.assertEqual(runs, len(shapes))

    def test_comet_speeds_up_near_the_core(self) -> None:
        for k in range(len(generate.COMET_ORBITS)):
            start = k * generate.COMET_LAP_STEPS

            def speed(step: int) -> float:
                a, b = generate.comet_at(start + step - 5), generate.comet_at(start + step + 5)
                return (b.run - a.run) / (b.time - a.time)

            self.assertGreater(speed(generate.COMET_LAP_STEPS // 2), 5 * speed(0))

    def test_pulse_peaks_when_the_comet_is_closest(self) -> None:
        cycle = generate.comet_track()[-1].time
        origin = generate.comet_at(generate.COMET_START_STEP).time
        for r, deg, _ in generate.ORBIT_SLOTS:
            x, y = r * math.cos(math.radians(deg)), r * math.sin(math.radians(deg))
            closest = min(generate.comet_track(), key=lambda p: math.dist((p.x, p.y), (x, y)))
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

    def test_comet_never_runs_under_a_label(self) -> None:
        halo, longest = 2.0, 11 * 7.3
        for r, deg, anchor in generate.ORBIT_SLOTS:
            x, y = r * math.cos(math.radians(deg)), r * math.sin(math.radians(deg))
            left = x + 11.5 if anchor == "start" else x - 11.5 - longest
            top, bottom = y + 4.2 - 9.2, y + 4.2 + 2.6
            for p in generate.comet_track():
                gap = math.hypot(max(left - p.x, 0, p.x - left - longest), max(top - p.y, 0, p.y - bottom))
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
