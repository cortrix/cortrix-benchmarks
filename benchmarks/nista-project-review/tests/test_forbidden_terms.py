"""The published benchmark describes the final version and the test method only: scan every text file for history and local-environment terms."""
import re
import unittest

from helpers import ROOT

TEXT_SUFFIXES = {".py", ".md", ".json", ".sh", ".yml", ".yaml", ".mjs", ".ts", ".js", ".html", ".css", ".sql", ".c", ".txt", ".example", ".csv"}
CJK = re.compile('[' + chr(0x4e00) + '-' + chr(0x9fff) + ']')
# Words that must not appear anywhere in code, documents or prompts (case-insensitive, whole words; a hyphen before the word is allowed).
WORDS = ["legacy\\w*", "development", "repair\\w*", "calibrat\\w*", "gate", "sanitiz\\w*", "pilot\\w*", "campaign\\w*", "contest", "rerun\\w*",
         "hub", "blind", "node45", "frozen", "held-?out", "v2", "v3(?!\\.0)", "v4", "mvp-?team"]
# Phrases and paths that must not appear anywhere, even inside data files.
PHRASES = ["9cb35cc9", "/srv/", "/Use" + "rs/", "/opt/pm-review", "rules-v\\d", "criteria-v\\d", "complete-set", "selection\\.json", "legacy22",
           "question-set-v", "used during development", "earlier questions", "original 22", "tested build", "source commit", "pass 1 ",
           "competition (?:team|entry|event)"]
# Files whose English content quotes the official data or holds interface strings: the generic words may appear there as quoted data.
QUOTED_DATA = {"references/reference-answers.json", "references/judge-criteria.json", "app/pm_mvp/translations.json",
               "questions/questions.json"}
SELF = "tests/test_forbidden_terms.py"


def files():
    for path in sorted(ROOT.rglob("*")):
        if path.is_file() and path.suffix in TEXT_SUFFIXES and "__pycache__" not in path.parts:
            yield path, str(path.relative_to(ROOT))


def word_pattern(word):
    return re.compile(r"(?<![A-Za-z0-9_])" + word + r"(?![A-Za-z0-9_])", re.I)


class ForbiddenTermTests(unittest.TestCase):
    def test_no_history_words(self):
        hits = []
        for path, name in files():
            if name == SELF or name in QUOTED_DATA:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            for word in WORDS:
                for match in word_pattern(word).finditer(text):
                    hits.append(f"{name}: {text[max(0, match.start() - 30):match.end() + 30]!r}")
        self.assertEqual(hits, [], "\n".join(hits[:20]))

    def test_no_history_phrases(self):
        hits = []
        for path, name in files():
            if name == SELF:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            for phrase in PHRASES:
                for match in re.finditer(phrase, text, re.I):
                    hits.append(f"{name}: {phrase}")
        self.assertEqual(hits, [], "\n".join(hits[:20]))

    def test_chinese_only_in_the_application(self):
        """Documents, prompts, runner, tools, tests, questions and references are English; only app/ may hold Chinese interface strings."""
        hits = [name for path, name in files() if not name.startswith("app/") and CJK.search(path.read_text(encoding="utf-8", errors="replace"))]
        self.assertEqual(hits, [])
