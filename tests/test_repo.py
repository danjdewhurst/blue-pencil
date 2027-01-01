"""Repository checks: the skill, its catalogue, the script, and the manifests stay in step."""

import ast
import collections
import json
import os
import re
import subprocess
import unittest
from unittest import mock

from _paths import ROOT, SKILL
from _support import sample_size
import bluepencil as bp

CATALOGUE = (SKILL / "references" / "patterns.md").read_text(encoding="utf-8")
SKILL_MD = (SKILL / "SKILL.md").read_text(encoding="utf-8")
CATALOGUE_IDS = re.findall(r"^### ([A-Z]\d+) ", CATALOGUE, re.MULTILINE)
WORKFLOWS = ROOT / ".github" / "workflows"


class _Yaml:
    """A small parser for the YAML this repo writes: block maps and lists with
    space indents, plain and quoted scalars, [a, b] flow lists, the empty map
    {}, | and > block scalars, and # comments. Plain scalars are strings,
    true, false, null, ~ or decimal ints. It is not a general YAML parser:
    anything outside that subset raises ValueError rather than parse to the
    wrong thing, so a test can rely on what it gets back. That includes plain
    scalars that some YAML version reads as another type (3.10, yes, 0x10, on),
    so quote those. The standard library has no YAML parser, and the tests
    have no dependencies."""

    BLOCK = re.compile(r"^[|>]-?$")
    KEY = re.compile(r"^([^\s#'\"\[\]{}&*!|>%@`,?:-](?:[^:#]|(?<!\s)#)*?):(?:\s+(.*))?$")
    INT = re.compile(r"-?(?:0|[1-9][0-9]*)")
    # Plain scalars that YAML 1.1 (PyYAML) or 1.2 (GitHub) can read as a
    # bool, null, number, date or time, other than the forms above.
    TYPED = re.compile(
        r"(?i:y|n|yes|no|on|off|true|false|null|~|=|<<)"
        r"|[-+]?\.?[0-9].*"
        r"|[-+]?\.(?i:inf|nan)"
    )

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

    def _is_item(self):
        return self._text() == "-" or self._text().startswith("- ")

    def _node(self, indent):
        if self._is_item():
            return self._seq(indent)
        return self._map(indent)

    def _map(self, indent):
        out = {}
        while self._indent() == indent and not self._is_item():
            match = self.KEY.match(self._text())
            if not match:
                raise ValueError("line %d: expected 'key: value'" % (self.i + 1))
            key = match.group(1).strip()
            # GitHub reads YAML 1.2, where "on" is a string.
            if key != "on" and not isinstance(self._scalar(key), str):
                raise ValueError("line %d: key %r is not a string" % (self.i + 1, key))
            if key in out:
                raise ValueError("line %d: duplicate key %r" % (self.i + 1, key))
            self.i += 1
            out[key] = self._value(match.group(2), indent)
        return out

    def _seq(self, indent):
        out = []
        while self._indent() == indent and self._is_item():
            line = self.lines[self.i].rstrip()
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
        if child == indent and self._is_item():
            return self._seq(indent)
        return None

    def _block(self, indent, style):
        start = self.i + 1
        body = []
        while self.i < len(self.lines):
            line = self.lines[self.i]
            if line.strip() and len(line) - len(line.lstrip(" ")) <= indent:
                break
            body.append(line)
            self.i += 1
        while body and not body[-1].strip():
            body.pop()
        if not body:
            raise ValueError("line %d: empty block scalar" % start)
        # The first line with text sets the indent, as in YAML.
        first = next(l for l in body if l.strip())
        margin = len(first) - len(first.lstrip(" "))
        for n, line in enumerate(body):
            if line.strip() and len(line) - len(line.lstrip(" ")) < margin:
                raise ValueError("line %d: block scalar line is less indented" % (start + n))
        body = [l[margin:] for l in body]
        if style[0] == ">":
            # Folding keeps blank lines and more-indented lines in ways this
            # parser does not copy, so it takes only plain runs of lines.
            if any(not l.strip() or l.startswith(" ") for l in body):
                raise ValueError("line %d: folded block with blank or indented lines" % start)
            text = " ".join(body)
        else:
            text = "\n".join(body)
        return text if style.endswith("-") else text + "\n"

    @staticmethod
    def _strip_comment(raw):
        raw = raw.strip()
        if raw.startswith("#"):
            return ""
        if raw[:1] in ("'", '"'):
            end = _Yaml._quote_end(raw)
            tail = raw[end + 1:].strip()
            if tail and not tail.startswith("#"):
                raise ValueError("text after a quoted scalar: %r" % raw)
            return raw[:end + 1]
        return re.split(r"\s#", raw, maxsplit=1)[0].rstrip()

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
    def _flow_items(cls, inner):
        items, item, i = [], "", 0
        while i < len(inner):
            if inner[i] in "'\"" and not item.strip():
                end = i + cls._quote_end(inner[i:])
                item += inner[i:end + 1]
                i = end + 1
            elif inner[i] == ",":
                items.append(item)
                item, i = "", i + 1
            else:
                item += inner[i]
                i += 1
        return items + [item]

    @classmethod
    def _scalar(cls, raw):
        raw = cls._strip_comment(raw)
        if not raw:
            raise ValueError("empty scalar")
        if raw.startswith("'"):
            return raw[1:-1].replace("''", "'")
        if raw.startswith('"'):
            return json.loads(raw)
        if raw.startswith("["):
            if not raw.endswith("]"):
                raise ValueError("unclosed flow list: %r" % raw)
            inner = raw[1:-1].strip()
            if not inner:
                return []
            out = []
            for item in cls._flow_items(inner):
                item = item.strip()
                if not item or (item[0] not in "'\"" and re.search(r"[\[\]{}:#]", item)):
                    raise ValueError("unsupported flow list item %r in %r" % (item, raw))
                out.append(cls._scalar(item))
            return out
        if raw == "{}":
            return {}
        if raw[:1] in "{}[]&*!%@`|>,#?:" or raw == "-" or raw.startswith("- ") or ": " in raw or raw.endswith(":"):
            raise ValueError("unsupported scalar: %r" % raw)
        if raw in ("true", "false"):
            return raw == "true"
        if raw in ("null", "~"):
            return None
        if cls.INT.fullmatch(raw):
            return int(raw)
        if cls.TYPED.fullmatch(raw):
            raise ValueError("plain scalar %r may not be a string; quote it" % raw)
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


def workflow_paths():
    # GitHub runs both extensions.
    return sorted(list(WORKFLOWS.glob("*.yml")) + list(WORKFLOWS.glob("*.yaml")))


def workflow(name):
    return load_yaml((WORKFLOWS / name).read_text(encoding="utf-8"))


def jobs_and_steps():
    for path in workflow_paths():
        for name, job in load_yaml(path.read_text(encoding="utf-8"))["jobs"].items():
            for step in job.get("steps") or []:
                yield path.name, name, step


def needs(job):
    value = job.get("needs") or []
    return [value] if isinstance(value, str) else value


# An action pinned to a commit, with the release it came from in a comment, as
# both people and Dependabot write it.
PIN = re.compile(r"^\s*(?:-\s+)?uses:\s*(\S+?)@(\S+)(.*)$")
PIN_COMMENT = re.compile(r"^\s+#\s*v\d+(?:\.\d+){0,2}\s*$")
CHECKOUT = r"^actions/checkout@[0-9a-f]{40}$"
# A JSON "$schema" line names the schema's version, not this project's.
SCHEMA = re.compile(r'^\s*"\$schema":\s*"[^"]*",?\s*$')


def version_lines(text, version):
    """The lines of text that hold version, other than action pin comments,
    JSON "$schema" lines, and dependency pins such as fonttools==4.69.1."""
    pattern = re.compile(r"(?<![\d.])(?<!==)%s(?!\.?\d)" % re.escape(version))
    out = []
    for line in text.splitlines():
        pin = PIN.match(line)
        if pin and re.fullmatch(r"[0-9a-f]{40}", pin.group(2)) and PIN_COMMENT.match(pin.group(3)):
            continue
        if SCHEMA.match(line):
            continue
        out += [line] * len(pattern.findall(line))
    return out


class TestSkill(unittest.TestCase):
    def test_frontmatter(self):
        self.assertEqual(frontmatter_errors(SKILL_MD, SKILL.name), [])
        self.assertEqual(frontmatter(SKILL_MD)["license"], "MIT")

    def test_frontmatter_rules(self):
        def doc(name="blue-pencil", description="Edit prose."):
            return "---\nname: %s\ndescription: %s\nlicense: MIT\n---\n\n# Body\n" % (name, description)

        self.assertEqual(frontmatter_errors(doc(), "blue-pencil"), [])
        self.assertEqual(frontmatter_errors(doc(description='"Edit: prose."'), "blue-pencil"), [])
        # A folded description is read in full, not only its first line.
        lines = ["Edit prose line %02d." % n for n in range(10)]
        folded = doc(description=">-\n" + "\n".join("  " + line for line in lines))
        self.assertEqual(frontmatter_errors(folded, "blue-pencil"), [])
        self.assertEqual(frontmatter(folded)["description"], " ".join(lines))

        lines = ["Edit prose line %02d." % n for n in range(60)]
        folded_long = " ".join(lines)
        literal_long = "\n".join(lines) + "\n"
        self.assertGreater(len(folded_long), 1024)
        # Each name case uses the name as the folder too, so only the name
        # rule can fail.
        bad = [
            ("folded description", doc(description=">-\n" + "\n".join("  " + line for line in lines)), "blue-pencil",
             "description is %d characters" % len(folded_long)),
            ("literal description", doc(description="|\n" + "\n".join("  " + line for line in lines)), "blue-pencil",
             "description is %d characters" % len(literal_long)),
            ("empty description", doc(description=""), "blue-pencil", "empty description"),
            ("blank description", doc(description="''"), "blue-pencil", "empty description"),
            ("list description", doc(description="[a, b]"), "blue-pencil", "empty description"),
            ("double hyphen", doc(name="blue--pencil"), "blue--pencil", "bad name: 'blue--pencil'"),
            ("trailing hyphen", doc(name="blue-pencil-"), "blue-pencil-", "bad name: 'blue-pencil-'"),
            ("leading hyphen", doc(name="-blue-pencil"), "-blue-pencil", "bad name: '-blue-pencil'"),
            ("capitals", doc(name="Blue-Pencil"), "Blue-Pencil", "bad name: 'Blue-Pencil'"),
            ("long name", doc(name="a" * 65), "a" * 65, "bad name: '%s'" % ("a" * 65)),
            ("wrong folder", doc(name="blue"), "blue-pencil", "name 'blue' is not the folder name 'blue-pencil'"),
            ("colon in plain scalar", doc(description="Edit: prose."), "blue-pencil", "unsupported scalar: 'Edit: prose.'"),
        ]
        for label, text, folder, reason in bad:
            with self.subTest(label):
                self.assertEqual(frontmatter_errors(text, folder), [reason])

    def test_versions_match(self):
        version = frontmatter(SKILL_MD)["version"]
        plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
        portable = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        cursor = json.loads((ROOT / ".cursor-plugin" / "plugin.json").read_text(encoding="utf-8"))
        gemini = json.loads((ROOT / "gemini-extension.json").read_text(encoding="utf-8"))
        openai = (SKILL / "agents" / "openai.yaml").read_text(encoding="utf-8")
        manifest = json.loads((ROOT / ".release-please-manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(plugin["version"], version)
        self.assertEqual(market["plugins"][0]["version"], version)
        for other in (portable, cursor, gemini):
            self.assertEqual(other["version"], version)
        self.assertIn('version: "%s"' % version, openai)
        self.assertEqual(manifest["."], version)
        self.assertEqual((ROOT / "version.txt").read_text(encoding="utf-8").strip(), version)

    def test_referenced_files_exist(self):
        for name in set(re.findall(r"`[^`\n]*?((?:references|scripts)/[\w./-]+)", SKILL_MD)):
            self.assertTrue((SKILL / name).exists(), name)
        for name in set(re.findall(r"`(\w+\.md)`", SKILL_MD)):
            if name in {"input.md", "output.md", "draft.md", "sample.md", "edit.md", "source.md"}:
                continue
            self.assertTrue((SKILL / "references" / name).exists() or (SKILL / name).exists(), name)

    def test_description_has_the_trigger_words(self):
        description = frontmatter(SKILL_MD)["description"].lower()
        for trigger in ("copy edit", "de-ai", "slop", "chatgpt", "detector", "proofreading", "drafts"):
            self.assertIn(trigger, description)

    def test_mode_references(self):
        modes = SKILL_MD.split("## Choose the lightest sufficient mode\n", 1)[1].split("\n## ", 1)[0]
        self.assertEqual(re.findall(r"^- \*\*(.+?)\*\*", modes, re.MULTILINE),
                         ["Proofread", "Light edit", "Rewrite", "Strict", "Draft", "Review"])
        refs = SKILL / "references"
        voice = (refs / "voice.md").read_text(encoding="utf-8")
        genres = (refs / "genres.md").read_text(encoding="utf-8")
        cards = genres.strip().split("\n## ")[1:]
        keys = re.findall(r"^## (\w+)", genres.lower(), re.MULTILINE)
        self.assertEqual(len(keys), len(cards))
        self.assertEqual(len(keys), len(set(keys)))
        self.assertTrue(set(keys).isdisjoint({"none", *bp._GENRE_ALIASES}))
        self.assertIn("- GENRE: " + ", ".join(keys + ["none"]), SKILL_MD.splitlines())
        self.assertIn("- MODE: " + ", ".join(bp._GUIDE_MODES), SKILL_MD.splitlines())
        draft_sections = voice[voice.index("## Drafting from notes"):].strip()
        for mode in bp._GUIDE_MODES:
            rules = bp._guide(mode, "none")
            self.assertNotIn("## Email", rules)
            for key, card in zip(keys, cards):
                with self.subTest(mode=mode, genre=key):
                    self.assertEqual(bp._guide(mode, key), "## " + card.strip() + "\n\n" + rules)
        self.assertEqual(bp._guide("draft", "none"), draft_sections)

        self.assertIn("## Matching a writer's voice", voice.splitlines())
        self.assertIn("`references/voice.md`", SKILL_MD)
        self.assertIn("## Making it specific without inventing", draft_sections)
        self.assertIn("## Sentence craft", draft_sections)
        self.assertNotIn("## Matching a writer's voice", draft_sections)
        light = bp._guide("light", "email")
        self.assertIn("## Keep these", light)
        self.assertEqual(re.findall(r"^### (\w+) ", light, re.MULTILINE),
                         [i for i in CATALOGUE_IDS if i.startswith("A")] + ["W6"])
        self.assertTrue(bp._guide("review", "email").endswith(CATALOGUE.strip()))
        for mode in ("rewrite", "strict"):
            guide = bp._guide(mode, "none")
            self.assertNotIn("## Reviews", guide)
            self.assertEqual(guide, CATALOGUE[CATALOGUE.index("## A Artefacts"):].strip(), mode)
        self.assertIn("## Reviews", CATALOGUE.splitlines())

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
        "plugin.json": {"type": "json", "jsonpath": "$.version"},
        ".cursor-plugin/plugin.json": {"type": "json", "jsonpath": "$.version"},
        "gemini-extension.json": {"type": "json", "jsonpath": "$.version"},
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
        # extra-files; otherwise the next release leaves it behind. In a
        # version file, every copy has to be one that release-please bumps.
        try:
            listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("needs a git checkout")
        version = frontmatter(SKILL_MD)["version"]
        found = {}
        for name in listed.decode("utf-8").split("\0"):
            if not name or name == "CHANGELOG.md":
                continue
            try:
                text = (ROOT / name).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            lines = version_lines(text, version)
            if lines:
                found[name] = lines
        self.assertEqual(set(found), set(self.VERSION_FILES))
        for name, how in self.VERSION_FILES.items():
            with self.subTest(path=name):
                if how and how["type"] == "generic":
                    # The generic updater only rewrites lines with the marker.
                    for line in found[name]:
                        self.assertIn("x-release-please-version", line)
                else:
                    # The json updater rewrites one path; version.txt and the
                    # manifest hold the version once.
                    self.assertEqual(len(found[name]), 1, found[name])

    def test_version_scan(self):
        # The scan uses a version that this repo cannot reach, so the test
        # does not depend on the current one.
        text = "\n".join([
            "see v9999.0.0.",
            "version: 9999.0.0",
            "a 9999.0.0 b 9999.0.0",
            "fonttools==9999.0.0",
            "  - uses: org/action@%s # v9999.0.0" % ("a" * 40),
            "  - uses: org/action@v9999.0.0",
            "plugin install blue-pencil@9999.0.0",
            '  "$schema": "https://example.org/schemas/9999.0.0/plugin.schema.json",',
            '  "schema": "https://example.org/schemas/9999.0.0/plugin.schema.json",',
            "19999.0.0 9999.0.01 9999.0.0.1 0.9999.0.0",
        ])
        self.assertEqual(
            version_lines(text, "9999.0.0"),
            ["see v9999.0.0.", "version: 9999.0.0", "a 9999.0.0 b 9999.0.0", "a 9999.0.0 b 9999.0.0", "  - uses: org/action@v9999.0.0", "plugin install blue-pencil@9999.0.0", '  "schema": "https://example.org/schemas/9999.0.0/plugin.schema.json",'],
        )

    PERMISSIONS = {
        "ci.yml": ({"contents": "read"}, {"test": "inherit", "yaml-parser": "inherit"}),
        "pr-title.yml": ({}, {"conventional-commit": "inherit"}),
        "release.yml": ({}, {
            "test": {"contents": "read"},
            "release-please": {"contents": "write", "issues": "write", "pull-requests": "write"},
            "skill-zip": {"contents": "write"},
        }),
    }

    def test_permissions(self):
        self.assertEqual({path.name for path in workflow_paths()}, set(self.PERMISSIONS))
        for name, (top, jobs) in self.PERMISSIONS.items():
            with self.subTest(workflow=name):
                data = workflow(name)
                self.assertEqual(data["permissions"], top)
                self.assertEqual({job: value.get("permissions", "inherit") for job, value in data["jobs"].items()}, jobs)

    def test_no_shell_or_defaults(self):
        # A shell such as "bash {0}" drops -e, so a failing command in a
        # multi-line run no longer fails the step.
        for path in workflow_paths():
            data = load_yaml(path.read_text(encoding="utf-8"))
            self.assertNotIn("defaults", data, path.name)
            for name, job in data["jobs"].items():
                self.assertNotIn("defaults", job, (path.name, name))
        for path, job, step in jobs_and_steps():
            self.assertNotIn("shell", step, (path, job, step.get("name")))

    def test_checkouts_drop_credentials(self):
        checkouts = [(path, job, step) for path, job, step in jobs_and_steps() if step.get("uses", "").startswith("actions/checkout@")]
        self.assertTrue(checkouts)
        for path, job, step in checkouts:
            self.assertIs(step["with"]["persist-credentials"], False, (path, job))

    def test_release_waits_for_ci(self):
        data = workflow("release.yml")
        self.assertEqual(set(data), {"name", "on", "permissions", "concurrency", "jobs"})
        self.assertEqual(data["on"], {"push": {"branches": ["main"]}})
        jobs = data["jobs"]
        self.assertEqual(jobs["test"], {"permissions": {"contents": "read"}, "uses": "./.github/workflows/ci.yml", "with": {"full": True}})
        self.assertIn("workflow_call", workflow("ci.yml")["on"])
        job = jobs["release-please"]
        self.assertEqual(set(job), {"needs", "runs-on", "timeout-minutes", "permissions", "outputs", "steps"})
        self.assertEqual(needs(job), ["test"])
        (release,) = job["steps"]
        self.assertEqual(set(release), {"id", "uses", "with"})
        self.assertRegex(release["uses"], r"^googleapis/release-please-action@[0-9a-f]{40}$")
        self.assertEqual(release["with"], {"config-file": "release-please-config.json", "manifest-file": ".release-please-manifest.json"})
        self.assertEqual(job["outputs"], {
            "release_created": "${{ steps.%s.outputs.release_created }}" % release["id"],
            "tag_name": "${{ steps.%s.outputs.tag_name }}" % release["id"],
        })

    def test_sample_size_follows_stress_flag(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("BLUE_PENCIL_STRESS", None)
            self.assertEqual(sample_size(6000), 6000)
            os.environ["BLUE_PENCIL_STRESS"] = "0"
            self.assertEqual(sample_size(6000), 300)
            self.assertEqual(sample_size(10), 1)
            for value in ("1", "true"):
                os.environ["BLUE_PENCIL_STRESS"] = value
                self.assertEqual(sample_size(6000), 6000)

    def test_ci_runs_the_tests(self):
        data = workflow("ci.yml")
        self.assertEqual(set(data), {"name", "on", "permissions", "concurrency", "jobs"})
        self.assertEqual(data["on"], {"push": {"branches": ["main"]}, "pull_request": None, "workflow_call": {"inputs": {"full": {"type": "boolean", "required": True}}}})
        self.assertEqual(set(data["jobs"]), {"test", "yaml-parser"})
        # No job or step has if: or continue-on-error, and each run step has
        # only a name, a command and maybe env.
        test = data["jobs"]["test"]
        self.assertEqual(set(test), {"runs-on", "timeout-minutes", "strategy", "steps"})
        self.assertIs(test["strategy"]["fail-fast"], False)
        self.assertEqual(test["strategy"]["matrix"], {
            "os": ["windows-latest"],
            "python-version": """${{ fromJSON(inputs.full && '["3.10","3.13"]' || '["3.13"]') }}""",
            "include": [
                {"os": "ubuntu-latest", "python-version": "3.10"},
                {"os": "ubuntu-latest", "python-version": "3.13"},
                {"os": "ubuntu-latest", "python-version": "3.9"},
            ],
        })
        # The fetch has no token, so there is none to leave behind for the
        # tests. If a git command fails there is no FETCH_HEAD, so the step
        # fails even in PowerShell, which reports only the last command.
        checkout, python, uv, *runs = test["steps"]
        self.assertEqual(checkout, {
            "name": "Check out the commit",
            "run": "git init -q\ngit fetch -q --depth=1 ${{ github.server_url }}/${{ github.repository }} ${{ github.sha }}\ngit checkout -q FETCH_HEAD\n",
        })
        self.assertEqual([s["uses"].partition("@")[0] for s in (python, uv)], ["actions/setup-python", "astral-sh/setup-uv"])
        self.assertEqual(python, {"uses": python["uses"], "with": {"python-version": "3.13"}})
        self.assertEqual(uv, {"uses": uv["uses"], "with": {
            "version": "latest-known", "python-version": "${{ matrix.python-version }}", "enable-cache": False}})
        self.assertEqual(runs, [
            {
                "name": "Unit and repo tests",
                "env": {"BLUE_PENCIL_STRESS": "${{ (inputs.full || (matrix.os != 'windows-latest' && matrix.python-version != '3.10')) && '1' || '0' }}"},
                "run": "uv run --no-project scripts/test.py -v",
            },
            {"name": "Reference rewrites pass their checks", "run": "uv run --no-project evals/check.py --all evals/examples"},
            {"name": "Script runs as a CLI", "run": "uv run --no-project skills/blue-pencil/scripts/bluepencil.py scan README.md --fail-on artefacts"},
        ])
        # One job installs PyYAML and requires the parser cross-check to run.
        yaml_job = data["jobs"]["yaml-parser"]
        self.assertEqual(set(yaml_job), {"runs-on", "timeout-minutes", "steps"})
        actions = [s for s in yaml_job["steps"] if "run" not in s]
        self.assertEqual([s["uses"].partition("@")[0] for s in actions], ["actions/checkout", "actions/setup-python"])
        self.assertEqual(actions[0], {"uses": actions[0]["uses"], "with": {"persist-credentials": False}})
        self.assertEqual(actions[1], {"uses": actions[1]["uses"], "with": {"python-version": "3.13"}})
        install, quick = [s for s in yaml_job["steps"] if "run" in s]
        self.assertEqual(set(install), {"name", "run"})
        self.assertRegex(install["run"], r"^python -m pip install --only-binary pyyaml pyyaml==\d+\.\d+\.\d+$")
        self.assertEqual(quick, {
            "name": "Quick local test runner",
            "env": {"BLUE_PENCIL_REQUIRE_PYYAML": "1"},
            "run": "python scripts/test.py",
        })

    def test_zip_job(self):
        # The zip is built only for a new release, from the tested tag, and
        # the release is published only after the zip is attached. A draft
        # keeps releases/latest on the previous release until then; the tag
        # must still exist for the zip job to check out.
        self.assertIs(self.CONFIG.get("draft"), True)
        self.assertIs(self.CONFIG.get("force-tag-creation"), True)
        job = workflow("release.yml")["jobs"]["skill-zip"]
        # No if: always() or failure(), no continue-on-error, and no shell or
        # env that changes how the steps run: each step runs only if every
        # step before it passed. bash on Linux stops at the first failing
        # command in a step.
        self.assertEqual(set(job), {"needs", "if", "runs-on", "timeout-minutes", "permissions", "steps"})
        self.assertEqual(needs(job), ["release-please"])
        self.assertEqual(job["if"], "needs.release-please.outputs.release_created == 'true'")
        self.assertEqual(job["runs-on"], "ubuntu-latest")
        tag = "${{ needs.release-please.outputs.tag_name }}"
        checkout, *steps = job["steps"]
        self.assertEqual(set(checkout), {"uses", "with"})
        self.assertRegex(checkout["uses"], CHECKOUT)
        self.assertEqual(checkout["with"], {"ref": tag, "persist-credentials": False})
        env = {"GH_TOKEN": "${{ github.token }}", "TAG": tag}
        self.assertEqual(steps, [
            {"name": "Test the tagged commit", "run": "python3 scripts/test.py -v\npython3 evals/check.py --all evals/examples\n"},
            {"name": "Build the skill zip", "run": "git archive --format=zip --prefix=blue-pencil/ -o blue-pencil-skill.zip HEAD:skills/blue-pencil\nsha256sum blue-pencil-skill.zip > blue-pencil-skill.zip.sha256\n"},
            {"name": "Attach it to the release", "env": env, "run": 'gh release upload "$TAG" blue-pencil-skill.zip blue-pencil-skill.zip.sha256 --clobber --repo "$GITHUB_REPOSITORY"'},
            {"name": "Publish the release", "env": env, "run": 'gh release edit "$TAG" --draft=false --repo "$GITHUB_REPOSITORY"'},
        ])

    def test_actions_are_pinned(self):
        # Third-party actions are pinned to a full commit SHA, with the
        # release it came from in a comment, and each action is at the same
        # commit in every workflow.
        def pin(line):
            m = PIN.match(line)
            if not m or m.group(1).startswith("./"):
                return None
            self.assertRegex(m.group(2), r"^[0-9a-f]{40}$", line)
            self.assertRegex(m.group(3), PIN_COMMENT, line)
            return m.group(1), m.group(2)

        sha = "0123456789abcdef0123456789abcdef01234567"
        # Dependabot keeps the comment and writes the release it moved to.
        for line in ["- uses: a/b@%s # v9999.0.1" % sha, "  uses: a/b@%s  # v9999" % sha]:
            self.assertEqual(pin(line), ("a/b", sha))
        for line in ["- uses: a/b@v9999", "- uses: a/b@main # v9999.0.0", "- uses: a/b@%s" % sha, "- uses: a/b@%s # latest" % sha]:
            with self.assertRaises(AssertionError):
                pin(line)

        pins = {}
        for path in workflow_paths():
            for line in path.read_text(encoding="utf-8").splitlines():
                with self.subTest(path=path.name, line=line):
                    found = pin(line)
                if found:
                    pins.setdefault(found[0], set()).add(found[1])
        for action, refs in pins.items():
            self.assertEqual(len(refs), 1, (action, refs))
        self.assertTrue(pins)

    def pr_title_pattern(self):
        text = (WORKFLOWS / "pr-title.yml").read_text(encoding="utf-8")
        return re.compile(re.search(r"pattern='([^']+)'", text).group(1))

    def test_pr_title_rule(self):
        pattern = self.pr_title_pattern()
        good = ["feat: add P9", "fix(script): skip URLs in A3", "feat!: rename modes", "chore: release 9999.0.0", "docs: fix typo"]
        bad = ["Add P9", "feat:add P9", "feature: add P9", "fix(Script): x", "feat:  two spaces", "WIP"]
        for title in good:
            self.assertRegex(title, pattern)
        for title in bad:
            self.assertNotRegex(title, pattern)
        self.assertRegex(self.CONFIG["pull-request-title-pattern"].replace("${version}", "9999.0.0"), pattern)

    def test_dependabot(self):
        # Dependabot updates the pinned actions only, a week after each
        # release, with PR titles that pass the title check.
        config = load_yaml((ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
        self.assertEqual(config["version"], 2)
        (update,) = config["updates"]
        self.assertEqual(update["package-ecosystem"], "github-actions")
        self.assertEqual(update["directory"], "/")
        self.assertGreaterEqual(update["cooldown"]["default-days"], 7)
        prefix = update["commit-message"]["prefix"]
        self.assertRegex("%s: bump actions/checkout from 9999.0.0 to 9999.0.1" % prefix, self.pr_title_pattern())
        self.assertNotRegex(prefix, r"^(feat|fix|perf|revert)\b")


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
      - uses: org/action@abc # v9999.0.0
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
- z
"""

    def test_sample(self):
        data = load_yaml(self.SAMPLE)
        self.assertEqual(data["on"], {"push": {"branches": ["main", "release/x"]}})
        self.assertEqual(data["permissions"], {})
        self.assertEqual(data["list"], ["x", "z"])
        build = data["jobs"]["build"]
        self.assertEqual(build["needs"], ["a", "b"])
        self.assertEqual(build["if"], "needs.a.outputs.ok == 'true'")
        self.assertEqual(build["timeout-minutes"], 5)
        uses, script, folded, plain = build["steps"]
        self.assertEqual(uses, {"uses": "org/action@abc", "with": {"flag": False, "text": "it's"}})
        self.assertEqual(script["run"], 'echo "a: b" # kept\n\n# kept too\nexit 1\n')
        self.assertEqual(folded, {"name": "Folded", "run": "one two"})
        self.assertEqual(plain, "plain")

    def test_comments_after_a_key(self):
        self.assertEqual(load_yaml("a: # note\nb: 1"), {"a": None, "b": 1})
        self.assertEqual(load_yaml("a: # note\n  b: 1"), {"a": {"b": 1}})
        self.assertEqual(load_yaml("- a: 1   \n  b: 2"), [{"a": 1, "b": 2}])

    def test_quoted_scalars_stay_strings(self):
        for raw in ["3.10", "1.5", "True", "Null", "yes", "on", "0x10", "+1", "1_000", "010", "- b", "#x"]:
            with self.subTest(raw=raw):
                self.assertEqual(load_yaml("a: '%s'" % raw), {"a": raw})
                self.assertEqual(load_yaml('a: ["%s"]' % raw), {"a": [raw]})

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
            "x # y: z",
            "just text",
            # Plain scalars that YAML reads as another type.
            "a: 3.10",
            "a: 1.5",
            "a: .5",
            "a: 1e3",
            "a: .inf",
            "a: True",
            "a: FALSE",
            "a: Null",
            "a: yes",
            "a: off",
            "a: 0x10",
            "a: 0o10",
            "a: 010",
            "a: +1",
            "a: 1_000",
            "a: 12:30",
            "a: 2026-12-10",
            "a: [x, 1.5]",
            "3.10: a",
            "true: a",
            # Block scalars this parser does not copy.
            "a: >\n  x\n\n  y",
            "a: >-\n  x\n    y",
            "a: |+\n  x",
            "a: |2\n  x",
            "a: |\nb: 1",
            "a: |\n    x\n  y",
            # Flow and block forms outside the subset.
            "a: - b",
            "a: -",
            "a: [x]]",
            "a: [[x]]",
            "a: [x, , y]",
            "a: [x,]",
            "a: [b: 1]",
            "- - a",
            "a: ? b",
            "a: , b",
        ]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    load_yaml(text)

    def test_matches_pyyaml_on_the_repo(self):
        try:
            import yaml
        except ImportError:
            # CI runs this test in a job that installs PyYAML and sets this,
            # so the check cannot skip there unnoticed. Other runs skip it.
            if os.environ.get("BLUE_PENCIL_REQUIRE_PYYAML"):
                raise
            self.skipTest("PyYAML is not installed")
        paths = [p for p in sorted(ROOT.rglob("*.y*ml")) if p.suffix in (".yml", ".yaml") and ".git" not in p.relative_to(ROOT).parts]
        self.assertTrue(set(workflow_paths()) <= set(paths))
        self.assertIn(ROOT / ".github" / "dependabot.yml", paths)
        self.assertIn(SKILL / "agents" / "openai.yaml", paths)
        def expected(text):
            data = yaml.safe_load(text)
            if True in data:
                # YAML 1.1 reads the workflow key "on" as true.
                data["on"] = data.pop(True)
            return data

        for path in paths:
            with self.subTest(path=str(path.relative_to(ROOT))):
                text = path.read_text(encoding="utf-8")
                self.assertEqual(load_yaml(text), expected(text))
        fm = re.match(r"---\n(.*?)\n---\n", SKILL_MD, re.DOTALL).group(1)
        self.assertEqual(load_yaml(fm), expected(fm))
        # The parser's own sample reads the same as PyYAML too.
        self.assertEqual(load_yaml(self.SAMPLE), expected(self.SAMPLE))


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

    def test_shipped_svgs_are_inert(self):
        # .gitattributes marks the icon as generated, so review collapses its
        # diff, but it ships in the skill zip. Read the raw text, not the
        # parsed tree, so odd spacing or case cannot hide anything.
        paths = sorted((SKILL / "assets").glob("*.svg")) + sorted((ROOT / "assets").glob("*.svg"))
        self.assertIn(SKILL / "assets" / "icon.svg", paths)
        for path in paths:
            with self.subTest(path=str(path.relative_to(ROOT))):
                text = path.read_text(encoding="utf-8")
                self.assertNotRegex(text, r"(?i)<\s*(?:[\w-]+:)?(?:script|foreignobject|iframe|object|embed)\b")
                self.assertNotRegex(text, r"(?i)[\s\"'/]on[a-z]+\s*=")
                self.assertNotRegex(text, r"(?i)javascript\s*:")
                # Links may only point inside the file.
                self.assertNotRegex(text, r"(?i)\bhref\s*=\s*(?![\"']#)")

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

    def test_plugin_manifests(self):
        # Each host's manifest names the same plugin, and its logo paths,
        # relative to the repo root, exist.
        def load(path):
            return json.loads((ROOT / path).read_text(encoding="utf-8"))
        portable = load("plugin.json")
        cursor = load(".cursor-plugin/plugin.json")
        manifests = [portable, cursor, load("gemini-extension.json"), load(".claude-plugin/plugin.json")]
        for data in manifests:
            self.assertEqual(data["name"], "blue-pencil")
        market = load(".agents/plugins/marketplace.json")
        self.assertEqual([p["name"] for p in market["plugins"]], ["blue-pencil"])
        claude_market = load(".claude-plugin/marketplace.json")
        self.assertEqual([p["name"] for p in claude_market["plugins"]], ["blue-pencil"])
        # Claude Code resolves the source from the repo root.
        source = ROOT / claude_market["plugins"][0]["source"]
        for name in (".claude-plugin/plugin.json", "skills/blue-pencil/SKILL.md"):
            self.assertTrue((source / name).is_file(), name)
        self.assertEqual(market["plugins"][0]["source"], {"source": "local", "path": "./"})
        interface = portable["extensions"]["com.openai"]["interface"]
        for name in (interface["composerIcon"], interface["logo"], cursor["logo"]):
            self.assertTrue((ROOT / name).is_file(), name)


class TestCatalogue(unittest.TestCase):
    def test_script_defines_each_global_once(self):
        # A second _SMALL_WORDS once replaced the first and broke F2.
        tree = ast.parse((SKILL / "scripts" / "bluepencil.py").read_text(encoding="utf-8"))
        names = collections.Counter()
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                names[node.name] += 1
            elif isinstance(node, ast.Assign):
                names.update(n.id for target in node.targets for n in ast.walk(target) if isinstance(n, ast.Name))
        self.assertEqual([n for n, count in names.items() if count > 1], [])

    def test_catalogue_preserves_every_id_in_order(self):
        index = SKILL_MD.split("## Pattern index\n", 1)[1].split("\n\n", 1)[0]
        ranges = re.findall(r"([A-Z])1–(\d+) (\w+)", index)
        families = re.findall(r"^## ([A-Z]) (\w+)$", CATALOGUE, re.MULTILINE)
        self.assertEqual([(key, label) for key, _, label in ranges],
                         [(key, label.lower()) for key, label in families])
        expected = [f"{key}{n}" for key, last, _ in ranges for n in range(1, int(last) + 1)]
        self.assertEqual(CATALOGUE_IDS, expected)

    def test_script_ids_are_in_the_catalogue(self):
        script_ids = {r.id for r in bp.ARTEFACT_RULES + bp.PATTERN_RULES} | {"A2", "A8", "F2", "F4", "W1", "R1", "R2", "R3", "R4", "R5", "R6"}
        self.assertEqual(script_ids - set(CATALOGUE_IDS), set())

    def test_skill_ids_are_in_the_catalogue(self):
        ids = set(re.findall(r"\b([A-Z]\d+)\b", SKILL_MD))
        self.assertIn("W6", ids)
        self.assertEqual(ids - set(CATALOGUE_IDS), set())

    def test_genre_card_ids_are_in_the_catalogue(self):
        genres = (SKILL / "references" / "genres.md").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"\b([A-Z]\d+)\b", genres)) - set(CATALOGUE_IDS), set())

    def test_script_names_match_catalogue_headings(self):
        headings = dict(re.findall(r"^### ([A-Z]\d+) (.+)$", CATALOGUE, re.MULTILINE))
        for rule in bp.ARTEFACT_RULES + bp.PATTERN_RULES:
            with self.subTest(rule=rule.id):
                self.assertEqual(rule.name.lower(), headings[rule.id].lower())

    def test_v4_lists_every_drift_metric(self):
        # V4 tells the agent which compare metrics flag, and in which
        # direction. A metric added to DRIFT_KEYS, or a changed direction,
        # must change V4 too.
        names = {
            "contractions_per_100w": "contractions",
            "first_person_per_100w": "first person",
            "hedges_per_100w": "hedges",
            "stance_words_per_100w": "stance words",
            "mean_word_length": "mean word length",
            "sentence_mean": "mean sentence length",
            "questions_per_100s": "questions",
            "exclamations_per_100s": "exclamation marks",
            "parentheses_per_100s": "brackets",
        }
        directions = {"down": "drops", "up": "rises", "any": "either direction"}
        numbers = "zero one two three four five six seven eight nine ten eleven twelve".split()
        v4 = CATALOGUE.split("### V4 ", 1)[1].split("\n## ", 1)[0]
        self.assertIn("flags %s metrics" % numbers[len(bp.DRIFT_KEYS)], v4)
        bullets = re.findall(r"^- (.+)$", v4, re.MULTILINE)
        for key, direction in bp.DRIFT_KEYS:
            with self.subTest(metric=key):
                self.assertIn(key, names, "name the new metric here and in V4")
                rx = re.compile(r"(?<![\w-])" + re.escape(names[key]) + r"(?![\w-])")
                found = [b for b in bullets if rx.search(b)]
                self.assertEqual(len(found), 1, (names[key], bullets))
                self.assertIn(directions[direction], found[0])
        # compare() decides some directions in its own code, not from
        # DRIFT_KEYS, so check the behaviour against V4 too.
        word_length = [b for b in bullets if "mean word length" in b][0]
        short = "I fixed the bug and ran the test. It was a big job but it is done now."
        longer = "I remedied the malfunction and executed the verification. It was a substantial undertaking but it is concluded."
        flags = {}
        for name, old, new in (("rise", short, longer), ("fall", longer, short)):
            drift = {d["metric"]: d for d in bp.compare(old, new)["drift"]}
            self.assertNotEqual(drift["mean_word_length"]["before"], drift["mean_word_length"]["after"], name)
            flags[name] = drift["mean_word_length"]["flag"]
        stated = "rise" if "rises" in word_length else "fall" if "drops" in word_length else "either"
        self.assertEqual(flags, {"rise": stated in ("rise", "either"), "fall": stated in ("fall", "either")}, word_length)


class TestRepoProse(unittest.TestCase):
    """The repo's own docs pass the script it ships."""

    def test_docs_have_no_artefacts_or_clusters(self):
        # Docs have to name the patterns they teach, so a span in double
        # quotes is a mention, not a use, and is left out.
        quoted = re.compile(r'"[^"\n]*"|\u201c[^\u201d\n]*\u201d')
        for path in [ROOT / "README.md", ROOT / "CONTRIBUTING.md", ROOT / "AGENTS.md", ROOT / "docs" / "compare.md",
                     SKILL / "SKILL.md", ROOT / "evals" / "README.md"]:
            with self.subTest(path=path.name):
                text = quoted.sub(lambda m: " " * len(m.group(0)), path.read_text(encoding="utf-8"))
                res = bp.scan(text)
                self.assertEqual(res["artefacts"], [])
                self.assertEqual(res["clusters"], [])

    def test_compare_warnings_are_documented(self):
        doc = (ROOT / "docs" / "compare.md").read_text(encoding="utf-8")
        for key in bp.compare("", ""):
            if key.endswith("_warnings"):
                self.assertIn("| `%s` |" % key, doc)


if __name__ == "__main__":
    unittest.main()
