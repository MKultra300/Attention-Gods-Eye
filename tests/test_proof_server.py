"""The page Checks as the browser asks for it: who may look, run, write down and take the proof away."""
from __future__ import annotations

import io
import json
import tempfile
import zipfile
from pathlib import Path
from unittest import mock

from attn import proof
from tests.test_server import Served


class Page(Served):
    def test_everybody_may_look_and_the_picture_is_whole(self):
        for role in ("owner", "operator", "reviewer", "readonly"):
            w = self.web if role == "owner" else self.as_(role)
            code, d = self.read(w)
            self.assertEqual(code, 200, role)
        self.assertEqual((len(d["checks"]), len(d["gates"]), d["run"]), (27, 5, None))
        self.assertTrue(all(p["say"] for c in d["checks"] for p in c["parts"] if p["result"] != "pass"))

    def test_what_the_page_reads_stays_small_however_many_computers_have_proved_it(self):
        """It is read again after every change. Each proof and each computer stands in it once, and the parts point to them."""
        names = sorted({n for c in proof.scope()["checks"] for p in c["parts"] for n in p["need"] if not n.startswith(("people:", "read:"))})
        facts = [{"name": n, "result": "pass", "at": self.core.clock.now(), "s": 1.5, "tests": 7, "by": "maker", "say": "", "where": f"Ubuntu 24.04.5 LTS, x86_64, {i} cores, at GitHub"} for n in names for i in range(8)]
        with tempfile.TemporaryDirectory() as t:
            (f := Path(t) / "evidence.json").write_text(json.dumps({"program": proof.program(), "facts": facts}), "utf-8")
            with mock.patch.object(proof, "EVIDENCE", f):
                code, d = self.read(self.web)
        self.assertEqual(code, 200)
        self.assertGreater(d["sum"]["pass"], 3, "the planted proofs count")
        self.assertLess(len(json.dumps(d)), 200_000)
        seen = [d["facts"][i] for c in d["checks"] for p in c["parts"] for i in p["facts"]]
        self.assertLess(len(d["facts"]), len(seen), "one proof can serve several checks")
        self.assertGreater(len({f["name"] for f in seen if f["result"] == "pass"} & set(names)), 200)
        self.assertIn("7 cores", d["places"][next(f for f in seen if f["result"] == "pass")["where"]])

    def read(self, w):
        return w.get(f"{self.W}/checks")[:2]

    def as_(self, role: str):
        self.person(role)
        return self.browser(role)

    def test_the_checks_can_be_started_and_stopped(self):
        w = self.web
        code, d, _ = self.do("proof.run", {"which": "all"}, w)
        self.assertEqual(code, 200, d)
        self.assertGreater(d["result"]["jobs"], 60)
        self.assertIn("nothing is posted", d["said"].lower())
        run = self.read(w)[1]["run"]
        self.assertEqual(run["left"], run["of"])
        self.assertEqual(self.do("proof.run", {"which": "all"}, w)[1]["result"]["jobs"], 0)
        self.assertEqual(self.do("proof.stop", {}, w)[0], 200)
        self.assertIsNone(self.read(w)[1]["run"])

    def test_who_may_start_it(self):
        for role, want in (("operator", 200), ("reviewer", 403), ("readonly", 403)):
            self.assertEqual(self.do("proof.run", {"which": "open"}, self.as_(role))[0], want, role)

    def test_a_person_writes_down_what_people_managed(self):
        w = self.web
        code, f, _ = w.get(f"{self.W}/form/proof.note?ref=A06.f")
        self.assertEqual(code, 200)
        self.assertIn("five seconds", f["fields"][0]["value"][0])
        self.assertEqual(self.do("proof.note", {"ref": "A06.f", "tried": "5", "managed": "4", "who": "Mai", "text": ""}, w)[0], 200)
        d = self.read(w)[1]
        p = next(p for c in d["checks"] if c["id"] == "A06" for p in c["parts"] if p["id"] == "f")
        self.assertEqual((p["result"], d["facts"][p["facts"][0]]["notes"][0]["who"]), ("pass", "Mai"))
        self.assertEqual(self.do("proof.note", {"ref": "A06.f", "tried": "1", "managed": "2", "who": "Mai"}, w)[0], 422)
        self.assertEqual(self.do("proof.note", {"ref": "A05.a", "tried": "1", "managed": "1", "who": "Mai"}, w)[0], 422)

    def test_the_proof_as_a_file(self):
        w = self.web
        code, body, head = w.get(f"{self.W}/checks/proof.zip")
        self.assertEqual(code, 200)
        self.assertIn("attachment", head["Content-Disposition"])
        z = zipfile.ZipFile(io.BytesIO(body))
        self.assertTrue(proof.genuine(json.loads(z.read("list.json"))))
        self.assertEqual(list((self.home / "work").glob("proof-*.zip")), [], "no copy stays behind")
        self.assertEqual(self.as_("readonly").get(f"{self.W}/checks/proof.zip")[0], 403)

    def test_what_a_group_of_tests_wrote(self):
        with self.core.store.tx() as c:
            proof.put(self.core, c, "test_data.Doors", "fail", {"tests": 1, "s": 1.0, "say": "", "out": f"FAIL: in {self.home}/x"})
        w = self.web
        code, body, _ = w.get(f"{self.W}/checks/output/test_data.Doors")
        self.assertEqual(code, 200)
        self.assertIn("FAIL: in", body["text"])
        self.assertNotIn(str(self.home), body["text"])
        self.assertEqual(w.get(f"{self.W}/checks/output/test_data.Nothing")[0], 404)


del Served
