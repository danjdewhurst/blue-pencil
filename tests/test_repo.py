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
        plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
        market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
        openai = (SKILL / "agents" / "openai.yaml").read_text()
        self.assertEqual(plugin["version"], version)
        self.assertEqual(market["plugins"][0]["version"], version)
        self.assertIn('version: "%s"' % version, openai)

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
