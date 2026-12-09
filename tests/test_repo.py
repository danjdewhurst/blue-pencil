"""Repository checks: the skill, its catalogue, the script, and the manifests stay in step."""

import json
import re
import unittest

from _paths import ROOT, SKILL
import bluepencil as bp

CATALOGUE = (SKILL / "references" / "patterns.md").read_text(encoding="utf-8")
SKILL_MD = (SKILL / "SKILL.md").read_text(encoding="utf-8")
CATALOGUE_IDS = re.findall(r"^### ([A-Z]\d+) ", CATALOGUE, re.MULTILINE)


def frontmatter(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    assert m, "SKILL.md has no front matter"
    fields = {}
    for line in m.group(1).splitlines():
        km = re.match(r"^(\w+):\s*(.*)$", line)
        if km:
            fields[km.group(1)] = km.group(2).strip()
    version = re.search(r'version:\s*"([^"]+)"', m.group(1))
    fields["version"] = version.group(1) if version else None
    return fields


class TestSkill(unittest.TestCase):
    def test_frontmatter(self):
        fm = frontmatter(SKILL_MD)
        self.assertEqual(fm["name"], SKILL.name)
        self.assertRegex(fm["name"], r"^[a-z0-9-]{1,64}$")
        self.assertLessEqual(len(fm["description"]), 1024)
        self.assertEqual(fm["license"], "MIT")

    def test_versions_match(self):
        version = frontmatter(SKILL_MD)["version"]
        plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
        openai = (SKILL / "agents" / "openai.yaml").read_text(encoding="utf-8")
        manifest = json.loads((ROOT / ".release-please-manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(plugin["version"], version)
        self.assertEqual(market["plugins"][0]["version"], version)
        self.assertIn('version: "%s"' % version, openai)
        self.assertEqual(manifest["."], version)
        self.assertEqual((ROOT / "version.txt").read_text(encoding="utf-8").strip(), version)

    def test_referenced_files_exist(self):
        for name in set(re.findall(r"`((?:references|scripts)/[\w./-]+)`", SKILL_MD)):
            self.assertTrue((SKILL / name).exists(), name)
        for name in set(re.findall(r"`(\w+\.md)`", SKILL_MD)):
            if name in {"input.md", "output.md", "draft.md", "sample.md", "edit.md", "source.md"}:
                continue
            self.assertTrue((SKILL / "references" / name).exists() or (SKILL / name).exists(), name)

    def test_no_emphasis_words(self):
        # Capitalised boosters are an uncalibrated signal for current models;
        # the skill gives reasons instead.
        for word in ("MUST", "NEVER", "ALWAYS", "IMPORTANT", "CRITICAL"):
            self.assertNotIn(word, SKILL_MD)


class TestRelease(unittest.TestCase):
    """release-please can find and bump every version string."""

    CONFIG = json.loads((ROOT / "release-please-config.json").read_text(encoding="utf-8"))

    def test_extra_files_carry_the_version(self):
        version = frontmatter(SKILL_MD)["version"]
        for entry in self.CONFIG["packages"]["."]["extra-files"]:
            path = ROOT / entry["path"]
            with self.subTest(path=entry["path"]):
                self.assertTrue(path.exists())
                if entry["type"] == "generic":
                    # The generic updater only rewrites lines with this marker.
                    marked = [line for line in path.read_text(encoding="utf-8").splitlines() if "x-release-please-version" in line]
                    self.assertEqual(len(marked), 1)
                    self.assertIn('"%s"' % version, marked[0])
                else:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    keys = re.findall(r"\.(\w+)|\[(\d+)\]", entry["jsonpath"])
                    for key, index in keys:
                        data = data[int(index)] if index else data[key]
                    self.assertEqual(data, version)

    def test_release_is_published_after_the_zip(self):
        # A draft keeps releases/latest on the previous release until the zip
        # is attached; the tag must still exist for the zip job to check out.
        self.assertIs(self.CONFIG.get("draft"), True)
        self.assertIs(self.CONFIG.get("force-tag-creation"), True)
        workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        zip_job = workflow.split("\n  skill-zip:", 1)[1]
        self.assertIn("needs.release-please.outputs.release_created == 'true'", zip_job)
        upload = zip_job.index("gh release upload")
        publish = zip_job.index('gh release edit "$TAG" --draft=false')
        self.assertLess(zip_job.index("python3 -m unittest"), upload)
        self.assertLess(upload, publish)

    def test_pr_title_rule(self):
        workflow = (ROOT / ".github" / "workflows" / "pr-title.yml").read_text(encoding="utf-8")
        pattern = re.compile(re.search(r"pattern='([^']+)'", workflow).group(1))
        good = ["feat: add P9", "fix(script): skip URLs in A3", "feat!: rename modes", "chore: release 0.2.0", "docs: fix typo"]
        bad = ["Add P9", "feat:add P9", "feature: add P9", "fix(Script): x", "feat:  two spaces", "WIP"]
        for title in good:
            self.assertRegex(title, pattern)
        for title in bad:
            self.assertNotRegex(title, pattern)
        release = json.loads((ROOT / "release-please-config.json").read_text(encoding="utf-8"))
        self.assertRegex(release["pull-request-title-pattern"].replace("${version}", "1.2.3"), pattern)


class TestBrand(unittest.TestCase):
    """The logo, banner, and social preview are self-contained and the right size."""

    def test_svgs_need_no_fonts(self):
        import xml.etree.ElementTree as ET

        for path in sorted((ROOT / "assets").glob("*.svg")) + [SKILL / "assets" / "icon.svg"]:
            with self.subTest(path=path.name):
                text = path.read_text(encoding="utf-8")
                root = ET.fromstring(text)
                self.assertTrue(root.tag.endswith("svg"))
                self.assertIsNotNone(root.get("viewBox"))
                # Text is outlined, so the image does not depend on the
                # viewer's fonts, and nothing is fetched from elsewhere.
                self.assertNotIn("<text", text)
                self.assertNotIn("href=", text)
                self.assertNotRegex(text, r"url\(\s*(?!['\"]?#)")
                self.assertNotIn("@import", text)
                # The icon ships inside the skill, so nothing in it may run.
                for el in root.iter():
                    self.assertNotIn(el.tag.rsplit("}", 1)[-1].lower(), {"script", "foreignobject", "iframe"})
                    self.assertFalse([a for a in el.attrib if a.rsplit("}", 1)[-1].lower().startswith("on")], el.tag)

    def test_social_preview_size(self):
        import struct

        data = (ROOT / "assets" / "social-preview.png").read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        width, height = struct.unpack(">II", data[16:24])
        self.assertEqual((width, height), (1280, 640))
        self.assertLess(len(data), 1_000_000)

    def test_linked_images_exist(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for name in re.findall(r'src="\./([^"]+)"', readme):
            self.assertTrue((ROOT / name).exists(), name)
        openai = (SKILL / "agents" / "openai.yaml").read_text(encoding="utf-8")
        for name in re.findall(r'icon_\w+: "\./([^"]+)"', openai):
            self.assertTrue((SKILL / name).exists(), name)


class TestCatalogue(unittest.TestCase):
    def test_ids_are_unique_and_in_order(self):
        self.assertEqual(len(CATALOGUE_IDS), len(set(CATALOGUE_IDS)))
        by_family = {}
        for i in CATALOGUE_IDS:
            by_family.setdefault(i[0], []).append(int(i[1:]))
        for family, numbers in by_family.items():
            self.assertEqual(numbers, list(range(1, len(numbers) + 1)), family)

    def test_script_ids_are_in_the_catalogue(self):
        script_ids = {r.id for r in bp.ARTEFACT_RULES + bp.PATTERN_RULES} | {"A2", "A8", "F2", "F4", "W1", "R1", "R2", "R3", "R4", "R5", "R6"}
        self.assertEqual(script_ids - set(CATALOGUE_IDS), set())

    def test_skill_index_lists_every_id(self):
        index = SKILL_MD.split("## Pattern index", 1)[1].split("\n## ", 1)[0]
        self.assertEqual(set(CATALOGUE_IDS) - set(re.findall(r"\b([A-Z]\d+)\b", index)), set())

    def test_script_names_match_catalogue_headings(self):
        headings = dict(re.findall(r"^### ([A-Z]\d+) (.+)$", CATALOGUE, re.MULTILINE))
        for rule in bp.ARTEFACT_RULES + bp.PATTERN_RULES:
            with self.subTest(rule=rule.id):
                words = set(rule.name.lower().split()) - {"a", "or", "and", "the", "from", "as", "of"}
                self.assertTrue(words & set(headings[rule.id].lower().replace(",", "").split()), (rule.name, headings[rule.id]))


class TestRepoProse(unittest.TestCase):
    """The repo's own docs pass the script it ships."""

    def test_docs_have_no_artefacts_or_clusters(self):
        # Docs have to name the patterns they teach, so a span in double
        # quotes is a mention, not a use, and is left out.
        quoted = re.compile(r'"[^"\n]*"|\u201c[^\u201d\n]*\u201d')
        for path in [ROOT / "README.md", ROOT / "CONTRIBUTING.md", SKILL / "SKILL.md", ROOT / "evals" / "README.md"]:
            with self.subTest(path=path.name):
                text = quoted.sub(lambda m: " " * len(m.group(0)), path.read_text(encoding="utf-8"))
                res = bp.scan(text)
                self.assertEqual(res["artefacts"], [])
                self.assertEqual(res["clusters"], [])


if __name__ == "__main__":
    unittest.main()
