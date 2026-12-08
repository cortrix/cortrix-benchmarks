import collections
import hashlib
import unittest

import helpers  # noqa: F401
import common
import sample_cells

CELL = {"title": "Example Co - Services Agreement", "tag": "cuad-0123456789ab", "category": "Parties",
        "question": 'Highlight the parts (if any) of this contract related to "Parties" that should be reviewed by a lawyer. '
                    'Details: The two or more parties who signed the “contract”',
        "description": "The two or more parties who signed the “contract”"}


class PromptTests(unittest.TestCase):
    def test_template_hashes(self):
        for name, digest in (("task-cortrix.md", "159897dd2bf340f0e88b7792b9fbfaa6638518d63e0db5230bd07c07a60f92ce"),
                             ("task-native.md", "99595701651d211aa175e801daeb362ed3fde05066bd44080ed7a21bc849983c")):
            self.assertEqual(hashlib.sha256((common.PROMPTS_DIR / name).read_bytes()).hexdigest(), digest, name)

    def test_tuned_first_call_and_prompt(self):
        prompt, call = common.cortrix_prompt(CELL, "tuned")
        self.assertEqual(call, {"query": "Parties", "namespaces": [CELL["tag"]], "granularity": "chunk", "top_k": 16,
                                "parent_expand_top_k": 5, "parent_max_bytes": 32768, "rerank": False})
        self.assertIn('cortrix_query(query="Parties", namespaces=["cuad-0123456789ab"], granularity="chunk", top_k=16, '
                      'rerank=false, parent_expand_top_k=5, parent_max_bytes=32768)', prompt)
        self.assertIn("always with the same namespaces, rerank, parent_expand_top_k and parent_max_bytes as the first call, if you need", prompt)
        self.assertIn('The two or more parties who signed the "contract"', prompt)  # agent_text replaced the curly quotes
        self.assertIn('{"spans": [{"text": "<verbatim passage>", "level": <1-5>}]}', prompt)

    def test_default_first_call_and_prompt(self):
        prompt, call = common.cortrix_prompt(CELL, "default")
        self.assertEqual(call["query"], common.agent_text(CELL["question"]))
        self.assertTrue(call["query"].isascii())
        self.assertEqual(set(call), {"query", "namespaces", "granularity", "top_k"})
        self.assertIn("always with the same namespaces, if you need", prompt)
        self.assertEqual(common.first_call_text(call)[:22], 'cortrix_query(query="H')

    def test_native_prompt_and_wrap(self):
        prompt = common.native_prompt(CELL)
        self.assertIn("Its full text is the file contract.txt in the current directory. Use only the Read, Grep and Glob tools.", prompt)
        text = "a " * 800 + "\nshort\n" + "x" * 2500
        wrapped = common.wrap(text)
        self.assertTrue(all(len(line) <= 1000 for line in wrapped.split("\n")))
        self.assertEqual("".join(wrapped.split()), "".join(text.split()))  # no character other than a cut space changes

    def test_tag(self):
        self.assertEqual(common.tag_for("x"), "cuad-" + hashlib.sha1(b"x").hexdigest()[:12])

    def test_instance_slices(self):
        tags = [f"cuad-{i:012d}" for i in range(102)]
        self.assertEqual(common.shard_count(102, 2), 51)
        self.assertEqual([common.instance_index(t, tags, 2) for t in (tags[0], tags[50], tags[51], tags[101])], [0, 0, 1, 1])
        self.assertEqual({common.instance_index(t, tags, 1) for t in tags[:10]}, {0})


class SampleTests(unittest.TestCase):
    def setUp(self):
        self.cells = common.load_cells()

    def test_published_cells(self):
        c = self.cells
        self.assertEqual(len(c), 840)
        self.assertEqual([x["qa_id"] for x in c], sorted(x["qa_id"] for x in c))
        self.assertEqual(len({x["qa_id"] for x in c}), 840)
        self.assertTrue(all(x["tag"] == common.tag_for(x["title"]) and x["qa_id"] == f"{x['title']}__{x['category']}" for x in c))
        self.assertEqual(len({x["tag"] for x in c}), 102)
        per_contract = collections.Counter(x["tag"] for x in c)
        self.assertEqual(set(per_contract.values()), {8, 9})
        per_category = collections.Counter(x["category"] for x in c)
        self.assertEqual(len(per_category), 41)
        self.assertEqual(sorted(collections.Counter(per_category.values()).items()), [(20, 21), (21, 20)])
        self.assertFalse(any("answer" in k for x in c for k in x), "cells must not carry gold answers")

    def test_draw_reproduces_the_published_cells(self):
        tags = sorted({x["tag"] for x in self.cells})
        cats = sorted({x["category"] for x in self.cells})
        drawn = sample_cells.draw(tags, cats)
        self.assertEqual(sorted(drawn), sorted((x["tag"], x["category"]) for x in self.cells))
        self.assertEqual(drawn, sample_cells.draw(tags, cats))  # deterministic


if __name__ == "__main__":
    unittest.main()
