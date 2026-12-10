"""Repository checks: the skill, its catalogue, the script, and the manifests stay in step."""

import json
import re
import shlex
import subprocess
import unittest

from _paths import ROOT, SKILL
import bluepencil as bp

CATALOGUE = (SKILL / "references" / "patterns.md").read_text(encoding="utf-8")
SKILL_MD = (SKILL / "SKILL.md").read_text(encoding="utf-8")
CATALOGUE_IDS = re.findall(r"^### ([A-Z]\d+) ", CATALOGUE, re.MULTILINE)
WORKFLOWS = ROOT / ".github" / "workflows"


class _Yaml:
    """A small parser for the YAML this repo writes: block maps and lists with
    space indents, plain and quoted scalars, [a, b] flow lists, the empty map
    {}, | and > block scalars, and # comments. It is not a general YAML parser:
    anything outside that subset raises ValueError rather than parse to the
    wrong thing, so a test can rely on what it gets back. The standard library
    has no YAML parser, and the tests have no dependencies."""

    BLOCK = re.compile(r"^[|>][+-]?$")
    KEY = re.compile(r"^([^\s#'\"\[\]{}&*!|>%@`-][^:]*?):(?:\s+(.*))?$")

    def __init__(self, text):
        if re.search(r"^ *\t", text, re.MULTILINE):
            raise ValueError("tab indentation")
        self.lines = text.splitlines()
        self.i = 0

    @classmethod
    def load(cls, text):
        parser = cls(text)
        if parser._indent() < 0:
            return None
        value = parser._node(parser._indent())
        if parser._indent() >= 0:
            raise ValueError("line %d: unexpected indent" % (parser.i + 1))
        return value

    def _indent(self):
        while self.i < len(self.lines):
            stripped = self.lines[self.i].strip()
            if stripped and not stripped.startswith("#"):
                line = self.lines[self.i]
                return len(line) - len(line.lstrip(" "))
            self.i += 1
        return -1

    def _text(self):
        return self.lines[self.i].strip()

    def _node(self, indent):
        if self._text() == "-" or self._text().startswith("- "):
            return self._seq(indent)
        return self._map(indent)

    def _map(self, indent):
        out = {}
        while self._indent() == indent and not (self._text() == "-" or self._text().startswith("- ")):
            match = self.KEY.match(self._text())
            if not match:
                raise ValueError("line %d: expected 'key: value'" % (self.i + 1))
            key = match.group(1).strip()
            if key in out:
                raise ValueError("line %d: duplicate key %r" % (self.i + 1, key))
            self.i += 1
            out[key] = self._value(match.group(2), indent)
        return out

    def _seq(self, indent):
        out = []
        while self._indent() == indent and (self._text() == "-" or self._text().startswith("- ")):
            line = self.lines[self.i]
            rest = line.strip()[1:].lstrip(" ")
            if not rest or rest.startswith("#"):
                self.i += 1
                child = self._indent()
                out.append(self._node(child) if child > indent else None)
            elif self.KEY.match(rest):
                # "- key: value" starts a map whose keys line up with "key".
                child = len(line) - len(rest)
                self.lines[self.i] = " " * child + rest
                out.append(self._map(child))
            else:
                self.i += 1
                out.append(self._scalar(rest))
        return out

    def _value(self, raw, indent):
        raw = self._strip_comment(raw or "")
        if self.BLOCK.match(raw):
            return self._block(indent, raw)
        if raw:
            return self._scalar(raw)
        child = self._indent()
        if child > indent:
            return self._node(child)
        if child == indent and (self._text() == "-" or self._text().startswith("- ")):
            return self._seq(indent)
        return None

    def _block(self, indent, style):
        body = []
        while self.i < len(self.lines):
            line = self.lines[self.i]
            if line.strip() and len(line) - len(line.lstrip(" ")) <= indent:
                break
            body.append(line)
            self.i += 1
        while body and not body[-1].strip():
            body.pop()
        margin = min((len(l) - len(l.lstrip(" ")) for l in body if l.strip()), default=0)
        body = [l[margin:] for l in body]
        if style[0] == ">":
            text = re.sub(r"(?<!\n)\n(?!\n)", " ", "\n".join(body))
        else:
            text = "\n".join(body)
        return text if style.endswith("-") else text + "\n"

    @staticmethod
    def _strip_comment(raw):
        raw = raw.strip()
        if raw[:1] in ("'", '"'):
            end = _Yaml._quote_end(raw)
            tail = raw[end + 1:].strip()
            if tail and not tail.startswith("#"):
                raise ValueError("text after a quoted scalar: %r" % raw)
            return raw[:end + 1]
        return re.split(r"\s#", raw, 1)[0].rstrip()

    @staticmethod
    def _quote_end(raw):
        quote, i = raw[0], 1
        while i < len(raw):
            if quote == "'" and raw.startswith("''", i):
                i += 2
            elif quote == '"' and raw[i] == "\\":
                i += 2
            elif raw[i] == quote:
                return i
            else:
                i += 1
        raise ValueError("unclosed quote: %r" % raw)

    @classmethod
    def _scalar(cls, raw):
        raw = cls._strip_comment(raw)
        if raw.startswith("'"):
            return raw[1:-1].replace("''", "'")
        if raw.startswith('"'):
            return json.loads(raw)
        if raw.startswith("["):
            if not raw.endswith("]"):
                raise ValueError("unclosed flow list: %r" % raw)
            inner = raw[1:-1].strip()
            return [cls._scalar(item) for item in re.findall(r"'(?:[^']|'')*'|\"(?:[^\"\\]|\\.)*\"|[^,]+", inner) if item.strip()] if inner else []
        if raw == "{}":
            return {}
        if raw[:1] in "{&*!%@`|>" or ": " in raw or raw.endswith(":"):
            raise ValueError("unsupported scalar: %r" % raw)
        if raw in ("true", "false"):
            return raw == "true"
        if raw in ("null", "~"):
            return None
        if re.fullmatch(r"-?\d+", raw):
            return int(raw)
        return raw


def load_yaml(text):
    return _Yaml.load(text)


def frontmatter(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    assert m, "SKILL.md has no front matter"
    fields = load_yaml(m.group(1))
    assert isinstance(fields, dict), "front matter is not a mapping"
    fields["version"] = (fields.get("metadata") or {}).get("version")
    return fields


def frontmatter_errors(text, folder):
    """What is wrong with a SKILL.md front matter, under the Agent Skills rules."""
    try:
        fm = frontmatter(text)
    except (AssertionError, ValueError) as e:
        return [str(e)]
    errors = []
    name, description = fm.get("name"), fm.get("description")
    # Lowercase letters, digits, and single hyphens between them, with no
    # hyphen at either end, and the same as the skill's folder.
    if not (isinstance(name, str) and len(name) <= 64 and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name)):
        errors.append("bad name: %r" % (name,))
    elif name != folder:
        errors.append("name %r is not the folder name %r" % (name, folder))
    if not (isinstance(description, str) and description.strip()):
        errors.append("empty description")
    elif len(description) > 1024:
        errors.append("description is %d characters" % len(description))
    return errors


def workflow(name):
    return load_yaml((WORKFLOWS / name).read_text(encoding="utf-8"))


def needs(job):
    value = job.get("needs") or []
    return [value] if isinstance(value, str) else value


class TestSkill(unittest.TestCase):
    def test_frontmatter(self):
        self.assertEqual(frontmatter_errors(SKILL_MD, SKILL.name), [])
        self.assertEqual(frontmatter(SKILL_MD)["license"], "MIT")

    def test_frontmatter_rules(self):
        def doc(name="blue-pencil", description="Edit prose."):
            return "---\nname: %s\ndescription: %s\nlicense: MIT\n---\n\n# Body\n" % (name, description)

        self.assertEqual(frontmatter_errors(doc(), "blue-pencil"), [])
        self.assertEqual(frontmatter_errors(doc(description='"Edit: prose."'), "blue-pencil"), [])
        bad = {
            "folded description": doc(description=">-\n  " + "word " * 400),
            "literal description": doc(description="|\n  " + "word " * 400),
            "empty description": doc(description=""),
            "blank description": doc(description="''"),
            "list description": doc(description="[a, b]"),
            "double hyphen": doc(name="blue--pencil"),
            "trailing hyphen": doc(name="blue-pencil-"),
            "leading hyphen": doc(name="-blue-pencil"),
            "capitals": doc(name="Blue-Pencil"),
            "long name": doc(name="a" * 65),
            "wrong folder": doc(name="blue"),
            "colon in plain scalar": doc(description="Edit: prose."),
        }
        for label, text in bad.items():
            with self.subTest(label):
                self.assertNotEqual(frontmatter_errors(text, "blue-pencil"), [])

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

    # Files that hold the version, and how release-please bumps each one. The
    # simple strategy rewrites version.txt itself, and the manifest is
    # release-please's own record; the rest have to be extra-files.
    VERSION_FILES = {
        "version.txt": None,
        ".release-please-manifest.json": None,
        "skills/blue-pencil/SKILL.md": {"type": "generic"},
        "skills/blue-pencil/agents/openai.yaml": {"type": "generic"},
        ".claude-plugin/plugin.json": {"type": "json", "jsonpath": "$.version"},
        ".claude-plugin/marketplace.json": {"type": "json", "jsonpath": "$.plugins[0].version"},
    }

    def test_every_version_file_is_bumped(self):
        self.assertEqual(self.CONFIG["release-type"], "simple")
        self.assertEqual(set(self.CONFIG["packages"]), {"."})
        extra = {}
        for entry in self.CONFIG["packages"]["."]["extra-files"]:
            extra[entry["path"]] = {k: v for k, v in entry.items() if k != "path"}
        expected = {path: how for path, how in self.VERSION_FILES.items() if how}
        self.assertEqual(extra, expected)

    def test_no_other_file_holds_the_version(self):
        # A new file that carries the version has to be added to
        # VERSION_FILES and, unless release-please bumps it natively, to
        # extra-files; otherwise the next release leaves it behind.
        try:
            listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("needs a git checkout")
        version = re.compile(r"(?<![\w.])%s(?![\w.])" % re.escape(frontmatter(SKILL_MD)["version"]))
        found = set()
        for name in listed.decode("utf-8").split("\0"):
            if not name or name == "CHANGELOG.md":
                continue
            try:
                text = (ROOT / name).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            if version.search(text):
                found.add(name)
        self.assertEqual(found, set(self.VERSION_FILES))

    def test_release_waits_for_ci(self):
        jobs = workflow("release.yml")["jobs"]
        self.assertEqual(jobs["test"]["uses"], "./.github/workflows/ci.yml")
        self.assertIn("workflow_call", workflow("ci.yml")["on"])
        self.assertEqual(needs(jobs["release-please"]), ["test"])
        for name in ("test", "release-please"):
            self.assertNotIn("if", jobs[name], name)
        release = jobs["release-please"]["steps"][0]
        self.assertTrue(release["uses"].startswith("googleapis/release-please-action@"))
        self.assertEqual(release["with"]["config-file"], "release-please-config.json")
        self.assertEqual(release["with"]["manifest-file"], ".release-please-manifest.json")
        self.assertEqual(jobs["release-please"]["outputs"]["release_created"], "${{ steps.%s.outputs.release_created }}" % release["id"])
        self.assertEqual(jobs["release-please"]["outputs"]["tag_name"], "${{ steps.%s.outputs.tag_name }}" % release["id"])

    def test_ci_runs_the_tests(self):
        test = workflow("ci.yml")["jobs"]["test"]
        runs = [s["run"].strip() for s in test["steps"] if "run" in s]
        self.assertEqual(runs[:2], ["python -m unittest discover -s tests -v", "python evals/check.py --all evals/examples"])
        self.assertIs(test["strategy"]["fail-fast"], False)
        for s in [test] + test["steps"]:
            self.assertNotIn("continue-on-error", s)
            self.assertNotIn("if", s)

    def test_zip_job(self):
        # The zip is built only for a new release, from the tested tag, and
        # the release is published only after the zip is attached. A draft
        # keeps releases/latest on the previous release until then; the tag
        # must still exist for the zip job to check out.
        self.assertIs(self.CONFIG.get("draft"), True)
        self.assertIs(self.CONFIG.get("force-tag-creation"), True)
        job = workflow("release.yml")["jobs"]["skill-zip"]
        self.assertEqual(needs(job), ["release-please"])
        self.assertEqual(job["if"], "needs.release-please.outputs.release_created == 'true'")
        self.assertNotIn("continue-on-error", job)
        checkout = job["steps"][0]
        self.assertTrue(checkout["uses"].startswith("actions/checkout@"))
        self.assertEqual(checkout["with"]["ref"], "${{ needs.release-please.outputs.tag_name }}")
        self.assertIs(checkout["with"]["persist-credentials"], False)
        names = [s.get("name") for s in job["steps"][1:]]
        self.assertEqual(names, ["Test the tagged commit", "Build the skill zip", "Attach it to the release", "Publish the release"])
        # Each step runs only if every step before it passed: no if:
        # always() or failure(), and no continue-on-error.
        for s in job["steps"]:
            self.assertNotIn("if", s, s.get("name"))
            self.assertNotIn("continue-on-error", s, s.get("name"))
        test, build, upload, publish = (s["run"].strip().splitlines() for s in job["steps"][1:])
        self.assertEqual(test, ["python3 -m unittest discover -s tests", "python3 evals/check.py --all evals/examples"])
        self.assertEqual(len(build), 1)
        self.assertEqual(
            shlex.split(build[0]),
            ["git", "archive", "--format=zip", "--prefix=blue-pencil/", "-o", "blue-pencil-skill.zip", "HEAD:skills/blue-pencil"],
        )
        self.assertEqual(upload, ['gh release upload "$TAG" blue-pencil-skill.zip --clobber --repo "$GITHUB_REPOSITORY"'])
        self.assertEqual(publish, ['gh release edit "$TAG" --draft=false --repo "$GITHUB_REPOSITORY"'])
        for s in job["steps"][3:]:
            self.assertEqual(s["env"]["TAG"], "${{ needs.release-please.outputs.tag_name }}")

    def test_actions_are_pinned(self):
        # Third-party actions are pinned to a full commit SHA, with the
        # release it came from in a comment, and each action is at the same
        # commit in every workflow.
        pins = {}
        for path in sorted(WORKFLOWS.glob("*.yml")):
            for line in path.read_text(encoding="utf-8").splitlines():
                m = re.match(r"^\s*(?:-\s+)?uses:\s*(\S+)(.*)$", line)
                if not m or m.group(1).startswith("./"):
                    continue
                with self.subTest(path=path.name, uses=m.group(1)):
                    action, _, ref = m.group(1).partition("@")
                    self.assertRegex(ref, r"^[0-9a-f]{40}$")
                    self.assertRegex(m.group(2), r"^ # v\d+\.\d+\.\d+$")
                    pins.setdefault(action, set()).add(ref + m.group(2))
        for action, refs in pins.items():
            self.assertEqual(len(refs), 1, (action, refs))
        self.assertTrue(pins)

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


class TestYaml(unittest.TestCase):
    """The YAML subset parser the release tests rely on."""

    SAMPLE = """\
# comment
on:
  push:
    branches: [main, "release/x"]
permissions: {}
jobs:
  build:
    needs: [a, b]
    if: needs.a.outputs.ok == 'true'
    timeout-minutes: 5
    steps:
      - uses: org/action@abc # v1.2.3
        with:
          flag: false
          text: 'it''s'
      - name: Script
        run: |
          echo "a: b" # kept

          # kept too
          exit 1
      -
        name: Folded
        run: >-
          one
          two

      - plain
list:
- x
- y
"""

    def test_sample(self):
        data = load_yaml(self.SAMPLE)
        self.assertEqual(data["on"], {"push": {"branches": ["main", "release/x"]}})
        self.assertEqual(data["permissions"], {})
        self.assertEqual(data["list"], ["x", "y"])
        build = data["jobs"]["build"]
        self.assertEqual(build["needs"], ["a", "b"])
        self.assertEqual(build["if"], "needs.a.outputs.ok == 'true'")
        self.assertEqual(build["timeout-minutes"], 5)
        uses, script, folded, plain = build["steps"]
        self.assertEqual(uses, {"uses": "org/action@abc", "with": {"flag": False, "text": "it's"}})
        self.assertEqual(script["run"], 'echo "a: b" # kept\n\n# kept too\nexit 1\n')
        self.assertEqual(folded, {"name": "Folded", "run": "one two"})
        self.assertEqual(plain, "plain")

    def test_rejects_what_it_cannot_parse(self):
        for text in [
            "a: b: c",
            "a: 1\na: 2",
            "a:\n\tb: 1",
            "a: 1\n  b: 2",
            "a: 'x' y",
            "a: {b: 1}",
            "a: &anchor 1",
            "a: [1, 2",
            "a: 'open",
            "just text",
        ]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    load_yaml(text)

    def test_matches_pyyaml_on_the_repo(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML is not installed")
        paths = sorted(WORKFLOWS.glob("*.yml")) + [SKILL / "agents" / "openai.yaml"]
        for path in paths:
            with self.subTest(path=path.name):
                text = path.read_text(encoding="utf-8")
                expected = yaml.safe_load(text)
                if True in expected:
                    # YAML 1.1 reads the workflow key "on" as true.
                    expected["on"] = expected.pop(True)
                self.assertEqual(load_yaml(text), expected)
        fm = re.match(r"---\n(.*?)\n---\n", SKILL_MD, re.DOTALL).group(1)
        self.assertEqual(load_yaml(fm), yaml.safe_load(fm))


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
