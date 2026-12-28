"""Added features over real HTTP: handing work out and in, the frame a feature lives in, and who may do what."""
from __future__ import annotations

import base64
import hashlib
import http.client
import json
import re
import zipfile
from io import BytesIO

from attn import work
from attn.change.center import Center
from tests.feature_kit import V1, bundle, second
from tests.support import PASS
from tests.test_server import Served

ASK = "Show me how many editions there are for each language. Let me keep notes. Count them in the background."


class ChangeServed(Served):
    def setUp(self) -> None:
        super().setUp()
        self.center = Center(self.core)

    def send(self, data: bytes, web=None, **headers):
        w = web or self.web
        return w.ask("POST", f"{self.W}/upload", raw=data, headers={"Content-Type": "application/octet-stream", **headers})

    def ok(self, r):
        self.assertEqual(r[0], 200, r[1])
        return r[1]

    def with_task(self, cid: str, path) -> bytes:
        with zipfile.ZipFile(path) as z:
            files = {n: z.read(n) for n in z.namelist()}
        files["feature.json"] = json.dumps({**json.loads(files["feature.json"]), "task": self.center.task(self.ws, cid)}).encode()
        b = BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            for n, x in files.items():
                z.writestr(n, x)
        return b.getvalue()

    def candidate(self, path=None) -> str:
        cid = self.ok(self.do("change.ask", {"text": ASK}))["change"]
        up = self.ok(self.send(self.with_task(cid, path or bundle())))
        self.ok(self.do("change.return", {"id": cid, "upload": up["upload"]}))
        self.checked(cid)
        return cid

    def checked(self, cid: str) -> None:
        self.assertEqual(self.web.get(f"{self.W}/change/{cid}")[1]["state"], "checking")
        self.assertEqual(work.one(self.core, "t", ["change.check"]), "done")
        v = self.ok(self.web.get(f"{self.W}/change/{cid}"))
        self.assertEqual(v["state"], "candidate", v["evidence"]["tests"])

    def live(self, path=None, people=None) -> str:
        cid = self.candidate(path)
        self.again()
        self.ok(self.do("change.approve", {"id": cid, "to": "some" if people else "all", "people": people or [], "phrase": PASS}))
        return cid

    def fill(self) -> str:
        """One edition in review."""
        from attn.data import assets
        from attn.kernel.clock import new_id
        from attn.kernel.db import ins
        now = self.clock.now()
        with self.core.store.tx() as c:
            s = ins(c, "story", id=new_id("st"), workspace_id=self.ws, slug=new_id("x"), kind="storm", title="A story", category="space", state="verified", trace_id="t", created_at=now, updated_at=now)
            return ins(c, "edition", id=new_id("ed"), workspace_id=self.ws, story_id=s, lang="en", revision=1, state="review", script={"kind": "storm", "edits": {}, "title": "The storm is here"}, meta={"title": "The storm is here"},
                       voice={"asset": assets.default_voice(c, self.ws, "en"), "sid": 6}, created_at=now, updated_at=now)

    def suggested(self) -> tuple[str, str]:
        """A feature that suggested another title for that edition."""
        ed = self.fill()
        code = V1.replace('    if name == "note":', '    if name == "suggest": return host.propose(data["id"], {"title": "A calmer headline"}, "Shorter and calmer")\n    if name == "note":')
        self.live(bundle({"main.py": code}, permissions=["editions.read", "store", "jobs", "edition.propose"]))
        return ed, self.ok(self.web.post(f"{self.W}/feature/tally/call", {"name": "suggest", "data": {"id": ed}}))["value"]["proposal"]


class Way(ChangeServed):
    def test_from_a_sentence_to_a_feature_people_use(self):
        self.person("operator")
        op = self.browser("operator")
        cid = self.ok(self.do("change.ask", {"text": ASK}, op))["change"]
        v = self.ok(op.get(f"{self.W}/change/{cid}"))
        self.assertEqual((v["state"], v["plan"]["by"]), ("planned", "rules"))
        self.ok(self.do("change.plan", {"id": cid, "version": v["version"], "title": "Count by language"}, op))
        self.assertEqual(self.do("change.plan", {"id": cid, "version": v["version"], "title": "Other"}, op)[0], 409)
        self.ok(self.do("change.work", {"id": cid}, op))
        s, z, h = op.get(f"{self.W}/change/{cid}/work.zip")
        self.assertEqual(s, 200)
        self.assertIn("attachment", h["Content-Disposition"])
        self.assertIn("TASK.md", zipfile.ZipFile(BytesIO(z)).namelist())
        up = self.ok(self.send(self.with_task(cid, bundle()), op))
        self.ok(self.do("change.return", {"id": cid, "upload": up["upload"]}, op))
        self.checked(cid)
        self.assertEqual(self.do("change.trial", {"id": cid}, op)[0], 403, "only the owner tries what nobody approved")
        self.again()
        key = self.ok(self.do("change.trial", {"id": cid}))["key"]
        self.assertEqual(self.ok(self.web.post(f"{self.W}/feature/{key}/call", {"name": "show", "data": {}}))["value"]["notes"], [])
        self.assertEqual(op.post(f"{self.W}/feature/{key}/call", {"name": "show"})[0], 404)
        self.ok(self.do("change.reject", {"id": cid, "why": "Bigger numbers please"}))
        up = self.ok(self.send(self.with_task(cid, second())))
        self.ok(self.do("change.return", {"id": cid, "upload": up["upload"]}))
        self.checked(cid)
        self.assertEqual(self.do("change.approve", {"id": cid, "to": "all", "phrase": "wrong wrong wrong"})[0], 403)
        self.ok(self.do("change.approve", {"id": cid, "to": "all", "phrase": PASS}))
        self.assertEqual([f["key"] for f in self.ok(op.get(f"{self.W}/features"))["features"]], ["tally"])
        self.assertIn("counts", self.ok(op.post(f"{self.W}/feature/tally/call", {"name": "show"}))["value"])
        self.ok(self.do("change.undo", {"id": cid}))
        self.assertEqual(self.ok(op.get(f"{self.W}/features"))["features"], [])

    def test_the_list_shows_changes_and_features_with_their_state(self):
        cid = self.live()
        r = self.ok(self.web.get(f"{self.W}/changes"))
        self.assertEqual([(c["id"], c["state"]) for c in r["changes"]], [(cid, "full")])
        f = r["features"][0]
        self.assertEqual((f["key"], f["state"], f["blocked"]), ("tally", "enabled", ""))
        self.assertIn("form", self.ok(self.web.get(f"{self.W}/change/{cid}"))["evidence"]["tests"][0]["group"])

    def test_off_on_remove_export(self):
        self.live()
        self.ok(self.web.post(f"{self.W}/feature/tally/call", {"name": "note", "data": {"text": "keep me"}}))
        self.ok(self.do("feature.off", {"key": "tally", "why": "slow"}))
        s, b, _ = self.web.post(f"{self.W}/feature/tally/call", {"name": "show"})
        self.assertEqual((s, b["error"]), (409, "feature_off"))
        self.again()
        self.ok(self.do("feature.on", {"key": "tally"}))
        self.ok(self.web.post(f"{self.W}/feature/tally/call", {"name": "show"}))
        self.ok(self.do("feature.remove", {"key": "tally", "data": False}))
        s, b, h = self.web.get(f"{self.W}/feature/tally/export")
        self.assertIn("keep me", json.dumps(b))
        self.ok(self.do("feature.remove", {"key": "tally", "data": True}))
        self.assertNotIn("keep me", json.dumps(self.web.get(f"{self.W}/feature/tally/export")[1]))

    def test_help_names_the_feature_while_it_is_there(self):
        self.live()
        h = self.ok(self.web.get(f"{self.W}/help"))
        self.assertIn("Counts editions per language", json.dumps(h["features"]))
        rec = lambda x: next(g["text"] for g in x["guides"] if g["key"] == "recovery")
        self.assertIn("Tally 1.0.0", rec(h))
        self.again()
        self.ok(self.do("feature.remove", {"key": "tally"}))
        h = self.ok(self.web.get(f"{self.W}/help"))
        self.assertEqual(h["features"], [])
        self.assertNotIn("Tally", rec(h))

    def test_the_picture_all_pages_share_names_it_for_those_who_may_use_it(self):
        self.person("readonly")
        self.live()
        self.assertEqual([(f["key"], f["title"]) for f in self.ok(self.web.get(f"{self.W}/state"))["features"]], [("tally", "Tally")])
        self.assertEqual(self.ok(self.browser("readonly").get(f"{self.W}/state"))["features"], [])

    def test_what_a_feature_did_wrong_is_said_in_plain_words(self):
        self.live()
        s, b, _ = self.web.post(f"{self.W}/feature/tally/call", {"name": "nonsense"})
        self.assertEqual((s, b["error"]), (409, "feature_failed"))
        self.assertIn("Tally", b["message"])
        self.assertNotIn("/home", b["message"])


class Words(ChangeServed):
    """What a page shows about a change is for people: names instead of numbers, and differences one can read."""

    def test_people_appear_with_their_names_and_not_as_numbers(self):
        cid = self.live()
        self.ok(self.do("feature.off", {"key": "tally", "why": "for lunch"}))
        v = self.ok(self.web.get(f"{self.W}/change/{cid}"))
        shown = json.dumps([v["created_by"], v["events"], v["approval"]["people"], v["evidence"]["tries"]])
        self.assertNotIn(self.owner, shown)
        self.assertEqual((v["created_by"], v["events"][0]["actor"]), ("Owner", "Owner"))
        f = self.ok(self.web.get(f"{self.W}/changes"))["features"][0]
        self.assertEqual((f["title"], f["people"], f["state"], f["why"]), ("Tally", "all", "disabled", "for lunch"))
        self.assertIn("Counts editions", f["help"])
        self.undone(cid)

    def undone(self, cid):
        self.again()
        self.ok(self.do("change.undo", {"id": cid}))

    def test_the_menu_can_tell_a_trial_from_the_version_in_use(self):
        first = self.live()
        cid = self.ok(self.do("change.ask", {"text": "Keep the time of each note.", "feature": "tally"}))["change"]
        up = self.ok(self.send(self.with_task(cid, second())))
        self.ok(self.do("change.return", {"id": cid, "upload": up["upload"]}))
        self.checked(cid)
        said = self.ok(self.do("change.trial", {"id": cid}))["said"]
        self.assertIn("1.1.0", said)
        now = {f["key"]: (f["state"], f["change"]) for f in self.ok(self.web.get(f"{self.W}/state"))["features"]}
        self.assertEqual(now, {"tally": ("enabled", first), "tally~trial": ("trial", cid)})
        self.again()
        self.assertIn("everyone", self.ok(self.do("change.approve", {"id": cid, "to": "all", "phrase": PASS}))["said"])

    def test_limited_to_people_by_name(self):
        self.live(people=[self.owner])
        self.assertEqual(self.ok(self.web.get(f"{self.W}/changes"))["features"][0]["people"], ["Owner"])

    def test_the_description_is_compared_line_by_line(self):
        self.live()
        cid = self.ok(self.do("change.ask", {"text": "Keep the time of each note.", "feature": "tally"}))["change"]
        up = self.ok(self.send(self.with_task(cid, second())))
        self.ok(self.do("change.return", {"id": cid, "upload": up["upload"]}))
        self.checked(cid)
        d = next(x for x in self.ok(self.web.get(f"{self.W}/change/{cid}"))["differences"] if x["file"] == "feature.json")
        self.assertLess(max(map(len, d["lines"])), 200)
        self.assertTrue(any(x.startswith("+") and "1.1.0" in x and "permissions" not in x for x in d["lines"]), d["lines"])


class Upload(ChangeServed):
    def test_an_upload_is_let_in_before_it_is_read(self):
        """A stranger sends a large body: the answer comes without reading it."""
        for headers, code in (({"Cookie": None}, 403), ({"X-Attn-Token": "x"}, 403), ({"Origin": "http://evil.example"}, 403)):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            h = {"Host": f"127.0.0.1:{self.port}", "Cookie": f"attn={self.web.token}", "Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/octet-stream", "X-Attn-Token": self.web.csrf, "Content-Length": str(50 << 20), **headers}
            c.putrequest("POST", f"{self.W}/upload", skip_host=True)
            for k, v in h.items():
                if v is not None:
                    c.putheader(k, v)
            c.endheaders()
            c.send(b"x" * 1000)  # and no more
            r = c.getresponse()
            self.assertEqual(r.status, code)
            self.assertEqual((r.getheader("Connection") or "").lower(), "close")
            c.close()

    def test_roles_sizes_and_kinds(self):
        self.person("reviewer")
        self.assertEqual(self.send(b"abc", self.browser("reviewer"))[0], 403)
        self.assertEqual(self.send(b"")[0], 422)
        self.assertEqual(self.web.ask("POST", f"{self.W}/upload", raw=b"{}")[0], 422, "only plain files here")
        r = self.ok(self.send(b"abc"))
        self.assertEqual(r["bytes"], 3)
        self.assertTrue(re.fullmatch(r"up_[a-z0-9]+", r["upload"]), r)

    def test_an_upload_belongs_to_the_one_who_sent_it(self):
        self.person("operator")
        op = self.browser("operator")
        cid = self.ok(self.do("change.ask", {"text": ASK}))["change"]
        up = self.ok(self.send(self.with_task(cid, bundle())))["upload"]
        self.assertEqual(self.do("change.return", {"id": cid, "upload": up}, op)[0], 404)
        for bad in ("../../attention.db", "up_nothing", "/etc/passwd"):
            self.assertIn(self.do("change.return", {"id": cid, "upload": bad})[0], (404, 422))

    def test_a_large_upload_arrives_whole(self):
        data = bytes(range(256)) * (4 << 12)  # 4 MB, more than any other request may carry
        r = self.ok(self.send(data))
        self.assertEqual((r["bytes"], r["sha256"]), (len(data), hashlib.sha256(data).hexdigest()))


class Frame(ChangeServed):
    def test_the_frame_has_no_way_out(self):
        self.live()
        s, b, h = self.web.get(f"/feature/{self.ws}/tally")
        self.assertEqual(s, 200)
        csp = h["Content-Security-Policy"]
        for want in ("default-src 'none'", "sandbox allow-scripts", "form-action 'none'", "base-uri 'none'", "frame-ancestors 'self'"):
            self.assertIn(want, csp)
        code = re.findall(rb"<script>(.*?)</script>", b, re.S)
        self.assertEqual(len(code), 1, "the guard and the feature's own code are one piece, so neither can run without the other")
        self.assertIn(f"script-src 'sha256-{base64.b64encode(hashlib.sha256(code[0]).digest()).decode()}';", csp, "only this one piece of code may run")
        self.assertLess(code[0].index(b"RTCPeerConnection"), code[0].index(b'app.call("show")'), "the guard stands first")
        for never in ("allow-same-origin", "allow-top-navigation", "allow-popups", "connect-src 'self'", "https:"):
            self.assertNotIn(never, csp)
        self.assertEqual(h["X-DNS-Prefetch-Control"], "off")
        self.assertIn(b"<h1>Tally</h1>", b)
        self.assertNotIn(self.web.csrf.encode(), b)
        self.assertNotIn(self.web.token.encode(), b)

    def test_nobody_without_the_role_or_the_scope_gets_the_page(self):
        self.person("operator")
        op = self.browser("operator")
        self.live(people=[self.owner])
        self.assertEqual(op.get(f"/feature/{self.ws}/tally")[0], 404)
        self.assertEqual(self.browser().get(f"/feature/{self.ws}/tally")[0], 403)
        self.assertEqual(self.web.get(f"/feature/{self.ws}/nothing")[0], 404)

    def test_reading_only_means_no_calls_that_change_something(self):
        """A read-only guest may not use features: their code can write."""
        self.person("readonly")
        ro = self.browser("readonly")
        self.live()
        self.assertEqual(ro.get(f"/feature/{self.ws}/tally")[0], 403)
        self.assertEqual(ro.post(f"{self.W}/feature/tally/call", {"name": "show"})[0], 403)


class Suggest(ChangeServed):
    def test_a_suggestion_is_decided_by_a_person_with_the_role(self):
        _, p = self.suggested()
        self.person("reviewer")
        rv = self.browser("reviewer")
        v = self.ok(rv.get(f"{self.W}/proposal/{p}"))
        self.assertEqual((v["edits"]["title"], v["state"]), ("A calmer headline", "open"))
        self.assertEqual(self.do("proposal.decide", {"id": p, "yes": True}, rv)[0], 403)
        self.assertEqual(self.ok(self.do("proposal.decide", {"id": p, "yes": True}))["state"], "accepted")
        self.assertEqual(self.do("proposal.decide", {"id": p, "yes": False})[0], 409)

    def test_the_form_shows_what_it_would_change_and_who_suggests_it(self):
        _, p = self.suggested()
        f = {x["name"]: x for x in self.ok(self.web.get(f"{self.W}/form/proposal.decide?id={p}"))["fields"]}
        said = " ".join(f["change"]["value"])
        for part in ("Title", "The storm is here", "A calmer headline", "Tally", "Shorter and calmer"):
            self.assertIn(part, said)


if __name__ == "__main__":
    import unittest
    unittest.main()