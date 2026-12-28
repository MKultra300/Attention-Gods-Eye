"""Delivery against a platform that fails the way real ones do. The question behind every test: how many posts exist, and who allowed them?"""
from __future__ import annotations

import json
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

from attn import flow, work
from attn.data import assets, records
from attn.deliver import accounts, connect, desk, dispatch, emulator, gate, ops, recall
from attn.deliver.youtube import YouTube
from attn.kernel.clock import DAY, HOUR, MINUTE, SECOND
from attn.kernel.errors import Conflict, Denied, Invalid
from attn.produce import studio
from attn.story import claims, stories
from checks.world import rule
from tests.story_support import SCORES, StoryCase, ms
from tests.support import PASS


class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


OPEN = urllib.request.build_opener(Stay(), urllib.request.ProxyHandler({}))


def allow(url: str, answer: str = "allow") -> dict:
    """What a person does on the platform's permission page. Returns the query the browser brings back."""
    q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).items()}
    with OPEN.open(url) as r:
        assert "practice platform" in r.read().decode()
    base = url.split("/o/oauth2")[0]
    body = urllib.parse.urlencode({**{k: q[k] for k in ("redirect_uri", "state", "code_challenge", "scope", "client_id")}, "answer": answer}).encode()
    try:
        OPEN.open(base + "/_test/consent", body)
    except urllib.error.HTTPError as e:
        assert e.code == 302
        return {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(e.headers["Location"]).query).items()}
    raise AssertionError("no redirect")


class Platform(StoryCase):
    def setUp(self) -> None:
        super().setUp()
        d = tempfile.TemporaryDirectory(prefix="attn-yt-")
        self.addCleanup(d.cleanup)
        self.url, self.yt, srv = emulator.start(Path(d.name), now=lambda: self.clock.now() / 1000)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.acc = self.channel()

    def channel(self, **kw) -> str:
        d = dict(platform="youtube", label="Practice channel", environment="test", adapter="youtube", endpoint=self.url, langs=["en"], visibility_max="public", spacing_ms=0, daily_cap=50)
        d.update(kw)
        with self.core.store.tx() as c:
            aid = accounts.create(c, self.clock.now(), self.ws, self.owner, **d)
        back = allow(connect.begin(self.core, self.ws, aid, "practice-client", "practice-secret", "http://127.0.0.1:8728/connect/youtube/callback", self.owner))
        self.assertTrue(connect.finish(self.core, back["state"], back["code"])["connected"])
        return aid

    def videos(self) -> list[dict]:
        return list(self.yt.d["videos"].values())

    def fault(self, name: str, n: int = 1) -> None:
        self.yt.d["faults"][name] = n

    def sent(self, visibility="private", lang="en", **k):
        """A reviewed and approved edition with its delivery planned."""
        e = self.edition(lang=lang) if self.story() and self.edition(lang=lang) else self.make(lang=lang)
        self.pass_review(e)
        return self.approve(self.edition(lang=lang), self.acc, visibility, **k)["id"]

    def states(self, oid) -> list[str]:
        return [h["to_state"] for h in ops.history(self.core.store.c, oid)]


class Working(Platform):
    def test_private_post_is_confirmed_as_private_only(self):
        self.grant("publish", self.acc)
        oid = self.sent()
        self.drain()
        o = self.op(oid)
        self.assertEqual((o["state"], o["hold_reason"], len(self.videos())), ("private", None, 1))
        v, e = self.videos()[0], self.edition()
        self.assertEqual(v["status"]["privacyStatus"], "private")
        self.assertTrue(v["status"]["containsSyntheticMedia"])
        self.assertEqual(v["sha256"], json.loads(e["files"])["video"]["sha256"], "the platform holds exactly the approved file")
        self.assertIn(YouTube.tag(oid), v["snippet"]["tags"])
        self.assertEqual((v["thumb"], v["captions"]), (True, ["en"]))
        r = [json.loads(x["body"]) for x in self.core.store.all("SELECT body FROM receipt WHERE op_id=? ORDER BY at,rowid", oid)]
        self.assertEqual([x["kind"] for x in r], ["accepted", "private"])
        self.assertEqual((r[1]["provider_account"], r[1]["environment"], r[1]["visibility"]), (self.yt.d["channel"], "test", "private"))
        self.assertIn("proves a private post only", r[1]["note"])
        self.assertEqual(self.states(oid), ["planned", "dispatching", "dispatching", "dispatching", "uploaded", "private"])

    def test_public_post_passes_the_gate_twice(self):
        self.grant("publish", self.acc)
        oid = self.sent("public")
        seen = []
        real = gate.check
        with mock.patch.object(gate, "check", lambda *a, **k: seen.append(k.get("phase", "dispatch")) or real(*a, **k)):
            self.drain()
        self.assertEqual(seen, ["dispatch", "release"])
        o = self.op(oid)
        self.assertEqual((o["state"], self.videos()[0]["status"]["privacyStatus"]), ("public", "public"))
        self.assertIn("/watch?v=", o["observed"]["link"])
        self.assertIn("TEST POST", OPEN.open(o["observed"]["link"]).read().decode())

    def test_planning_twice_gives_the_same_delivery(self):
        self.grant("publish", self.acc)
        a = self.sent()
        self.assertEqual(self.approve(self.edition(), self.acc, publish_at=self.op(a)["publish_at"])["id"], a)
        with self.assertRaises(Conflict):
            self.approve(self.edition(), self.acc, "public")
        self.drain()
        self.assertEqual(len(self.videos()), 1)

    def test_two_workers_one_post(self):
        self.grant("publish", self.acc)
        oid = self.sent()
        with self.core.store.tx() as c:  # a second queue entry for the same delivery, as after a double click or a sweep
            self.core.jobs.enqueue(c, self.ws, "op.dispatch", f"dispatch:{oid}:extra", {"op_id": oid}, priority=10)
        self.yt.pause.clear()
        t = threading.Thread(target=lambda: (work.one(self.core, "w1", ["op.dispatch"]), self.core.store.release_thread()))
        t.start()
        self.assertTrue(self.yt.waiting.wait(20))
        self.assertEqual(work.one(self.core, "w2", ["op.dispatch"]), "done")
        self.yt.pause.set()
        t.join(30)
        self.drain()
        self.assertEqual((len(self.videos()), len(self.yt.d["sessions"]), self.op(oid)["state"]), (1, 1, "private"))


class Faults(Platform):
    """Whatever breaks on the way: at most one post, and never a guess."""

    def run_with(self, visibility="public", **faults):
        self.grant("publish", self.acc)
        oid = self.sent(visibility)
        for k, n in faults.items():
            self.fault(k, n)
        self.drain()
        return self.op(oid)

    def test_each_transient_fault_ends_in_one_confirmed_post(self):
        for f in ("begin_503", "begin_lost", "chunk_503", "chunk_drop", "final_lost", "show_lost", "show_503", "look_503"):
            with self.subTest(f):
                self.setUp()
                o = self.run_with(**{f: 1})
                self.assertEqual((o["state"], len(self.videos())), ("public", 1))
                self.assertEqual(self.yt.d["faults"][f], 0, "the fault was really hit")
                self.assertEqual(self.core.store.val("SELECT count(*) FROM incident WHERE state<>'resolved'"), 0)

    def test_accepted_then_timeout_is_unknown_until_checked(self):
        self.grant("publish", self.acc)
        oid = self.sent()
        self.fault("final_lost")
        self.run_jobs("op.dispatch")
        self.assertEqual((self.op(oid)["state"], len(self.videos())), ("unknown", 1))
        self.drain()
        self.assertEqual((self.op(oid)["state"], len(self.videos())), ("private", 1))

    def test_session_forgotten_after_acceptance_is_found_by_its_mark(self):
        o = self.run_with("private", final_lost=1, session_gone=1)
        self.assertEqual((o["state"], len(self.videos())), ("private", 1))

    def test_unknown_outcome_waits_for_a_person_and_never_repeats(self):
        self.grant("publish", self.acc)
        oid = self.sent()
        self.fault("final_lost")
        self.fault("session_gone")
        with mock.patch.object(YouTube, "find", lambda *a: None):
            self.drain()
        o = self.op(oid)
        self.assertEqual((o["state"], len(self.videos()), len(self.yt.d["sessions"])), ("held", 1, 0))
        self.assertIn("Look at the channel before sending again", o["hold_reason"])
        self.clock.advance(HOUR)
        dispatch.sweep(self.core)
        self.drain()
        self.assertEqual(len(self.videos()), 1)
        self.yt.d["videos"].clear()  # the owner looks, finds nothing, and says so
        with self.core.store.tx() as c:
            n = dispatch.resend(self.core, c, self.ws, oid, self.owner)
        self.drain()
        self.assertEqual((self.op(oid)["state"], self.op(n["id"])["state"], len(self.videos())), ("failed", "private", 1))

    def test_persistent_outage_is_retried_three_times_then_isolated(self):
        self.grant("publish", self.acc)
        oid = self.sent()
        self.fault("begin_503", 99)
        self.drain()
        j = self.core.store.one("SELECT * FROM job WHERE kind='op.dispatch'")
        self.assertEqual((j["state"], j["retries"], 99 - self.yt.d["faults"]["begin_503"]), ("failed", 3, 4))
        i = self.core.store.one("SELECT * FROM incident WHERE cause_key='provider:youtube'")
        self.assertEqual((i["state"], len(self.videos())), ("open", 0))
        self.clock.advance(2 * HOUR)
        self.assertEqual(dispatch.sweep(self.core), 0, "an isolated failure is not retried behind the person's back")
        self.fault("begin_503", 0)
        with self.core.store.tx() as c:
            self.core.incidents.retry(c, self.ws, i["id"], self.owner)
        self.drain()
        self.assertEqual((self.op(oid)["state"], len(self.videos())), ("private", 1))
        self.assertEqual(self.core.store.val("SELECT state FROM incident WHERE id=?", i["id"]), "resolved")

    def test_quota_waits_for_the_platforms_midnight(self):
        self.grant("publish", self.acc)
        oid = self.sent()
        self.fault("quota")
        self.run_jobs("op.dispatch")
        o = self.op(oid)
        self.assertEqual(o["state"], "planned")
        self.assertIn("quota", o["hold_reason"])
        t = self.core.store.val("SELECT not_before FROM job WHERE state='queued' AND kind='op.dispatch'")
        self.assertEqual(t, ms("2026-12-24T08:05"), "five past midnight in California")

    def test_rejected_by_the_platform(self):
        o = self.run_with("public", process_fail=1)
        self.assertEqual(o["state"], "failed")
        self.assertIn("inappropriate", self.core.store.val("SELECT cause FROM inbox WHERE dedupe=?", f"op:{o['id']}"))
        self.assertEqual(self.videos()[0]["status"]["privacyStatus"], "private")

    def test_wrong_visibility_is_pulled_back(self):
        o = self.run_with("private", wrong_visibility=1)
        self.assertEqual((o["state"], self.videos()[0]["status"]["privacyStatus"]), ("private", "private"))
        self.assertEqual(self.core.store.val("SELECT count(*) FROM incident WHERE cause_key LIKE 'rights:visibility:%'"), 1)

    def test_crash_at_every_step(self):
        """Kill the worker right after each outside effect; the next one must finish the same post."""
        for where in ("begin", "send", "look", "cover", "show"):
            with self.subTest(where):
                self.setUp()
                self.grant("publish", self.acc)
                oid = self.sent("public")
                real, hit = getattr(YouTube, where), []

                def die(self_, *a, _r=real, _h=hit, **k):
                    r = _r(self_, *a, **k)
                    if not _h:
                        _h.append(1)
                        raise SystemExit("power cut")
                    return r
                with mock.patch.object(YouTube, where, die), self.assertRaises(SystemExit):
                    self.run_jobs("op.dispatch")
                self.assertEqual(hit, [1])
                self.core.close()
                self.core = self.open()
                self.clock.advance(5 * MINUTE)
                self.assertEqual(self.core.jobs.reap(), 1)
                self.drain()
                self.assertEqual((self.op(oid)["state"], len(self.videos())), ("public", 1))

    def test_late_worker_cannot_finish_after_losing_its_lease(self):
        self.grant("publish", self.acc)
        oid, got = self.sent(), []
        self.yt.pause.clear()
        t = threading.Thread(target=lambda: (got.append(work.one(self.core, "slow", ["op.dispatch"])), self.core.store.release_thread()))
        t.start()
        self.assertTrue(self.yt.waiting.wait(20))
        self.clock.advance(5 * MINUTE)  # the slow worker stopped renewing
        self.assertEqual(self.core.jobs.reap(), 1)
        self.yt.pause.set()
        t.join(30)
        self.assertEqual(got, ["lost"])
        self.drain()
        self.assertEqual((self.op(oid)["state"], len(self.videos())), ("private", 1))


class StopNow(Platform):
    def midway(self, visibility="public", during=None):
        """Run a delivery and act while a piece is on its way."""
        self.grant("publish", self.acc)
        oid = self.sent(visibility)
        self.yt.pause.clear()
        t = threading.Thread(target=lambda: (work.one(self.core, "w", ["op.dispatch"]), self.core.store.release_thread()))
        t.start()
        self.assertTrue(self.yt.waiting.wait(20))
        during()
        self.yt.pause.set()
        t.join(30)
        return oid

    def stop(self, scope=None):
        r = self.core.stop.stop(scope or f"ws:{self.ws}", self.owner, "phone", "something looks wrong")
        dispatch.on_stop(self.core, self.ws)
        return r

    def test_stop_in_the_middle_of_an_upload(self):
        oid = self.midway(during=self.stop)
        self.drain()
        o = self.op(oid)
        self.assertEqual((o["state"], len(self.videos())), ("held", 0))
        self.assertIn("no post exists", o["hold_reason"])
        self.step_up()
        self.core.stop.resume(self.sess["token"], self.ws, f"ws:{self.ws}", 1)
        self.clock.advance(HOUR)
        dispatch.sweep(self.core)
        self.drain()
        self.assertEqual((self.op(oid)["state"], len(self.videos())), ("held", 0), "resuming does not send by itself")
        with self.core.store.tx() as c:
            dispatch.retry(self.core, c, self.ws, oid, self.owner)
        self.drain()
        self.assertEqual((self.op(oid)["state"], len(self.videos()), len(self.yt.d["sessions"])), ("public", 1, 1), "the interrupted upload was continued, not repeated")

    def test_stop_after_the_last_piece_is_reported_and_stays_private(self):
        def late():
            self.assertEqual(ops.committed(self.core.store.c, self.core.store.val("SELECT id FROM op")), True)
            self.stop()
            self.flight = ops.in_flight(self.core.store.c, self.ws)
        with mock.patch("attn.deliver.youtube.CHUNK", 64 << 20):
            oid = self.midway(during=late)
        self.assertEqual([f["op"] for f in self.flight], [oid], "an upload past the point of no return is shown as in flight")
        self.drain()
        o = self.op(oid)
        self.assertEqual((o["state"], [v["status"]["privacyStatus"] for v in self.videos()]), ("private", ["private"]))
        self.assertIn("stopped", o["hold_reason"])
        self.assertEqual(self.videos()[0]["thumb"], False, "nothing more is written after the stop")

    def test_stop_cancels_what_the_platform_would_publish(self):
        self.grant("publish", self.acc)
        oid = self.sent("public", publish_at=self.clock.now() + 3 * HOUR, at_platform=True)
        self.drain()
        o = self.op(oid)
        self.assertEqual((o["state"], bool(self.videos()[0]["status"].get("publishAt"))), ("scheduled", True))
        self.assertEqual([f["state"] for f in ops.in_flight(self.core.store.c, self.ws)], ["scheduled"])
        self.stop()
        self.drain()
        o = self.op(oid)
        self.assertEqual((o["state"], self.videos()[0]["status"].get("publishAt")), ("private", None))
        self.assertIn("schedule is cancelled", o["hold_reason"])
        self.assertIn("schedule_cancelled", [r["kind"] for r in self.core.store.all("SELECT kind FROM receipt")])
        self.clock.advance(4 * HOUR)
        self.yt.view(self.videos()[0])
        self.assertEqual(self.videos()[0]["status"]["privacyStatus"], "private")

    def test_platform_schedule_is_confirmed_when_its_time_comes(self):
        self.grant("publish", self.acc)
        oid = self.sent("public", publish_at=self.clock.now() + 3 * HOUR, at_platform=True)
        self.drain()
        self.clock.advance(3 * HOUR + 10 * MINUTE)
        self.assertEqual(dispatch.sweep(self.core), 1)
        self.drain()
        self.assertEqual(self.op(oid)["state"], "public")

    def test_stop_blocks_everything_new(self):
        self.grant("publish", self.acc)
        self.stop()
        oid = self.sent("public")
        self.drain()
        self.assertEqual((self.op(oid)["state"], len(self.videos()), len(self.yt.d["sessions"])), ("held", 0, 0))

    def test_a_pause_holds_only_its_own_channel(self):
        self.grant("publish", self.acc)
        self.stop(f"ch:{self.acc}")
        oid = self.sent()
        ex = self.approve(self.edition(), accounts.seed_export(self.core.store.c, 0, self.ws, ["en"]))["id"]
        self.drain()
        self.assertEqual((self.op(oid)["state"], self.op(ex)["state"]), ("held", "private"), "the other destination continues")

    def test_unreadable_stop_record_holds(self):
        self.grant("publish", self.acc)
        oid = self.sent()
        (self.core.home / "stop.json").write_text("{broken")
        self.drain()
        self.assertEqual((self.op(oid)["state"], len(self.videos())), ("held", 0))


class Gate(Platform):
    def refused(self, code, oid=None):
        oid = oid or self.sent("public")
        self.drain()
        o = self.op(oid)
        self.assertEqual((o["state"], len(self.videos())), ("held", 0), o["hold_reason"])
        self.assertIn(code, [h["code"] for h in o["gate"]["hold"]], o["gate"]["hold"])
        self.assertIsNotNone(self.core.store.val("SELECT 1 FROM inbox WHERE dedupe=? AND resolved_at IS NULL", f"op:{oid}"))
        return oid

    def test_nothing_goes_out_without_a_signed_permission(self):
        oid = self.refused("authority")
        self.grant("publish", self.acc)
        with self.core.store.tx() as c:
            dispatch.retry(self.core, c, self.ws, oid, self.owner)
        self.drain()
        self.assertEqual(self.op(oid)["state"], "public")
        self.assertIsNotNone(self.core.store.val("SELECT resolved_at FROM inbox WHERE dedupe=?", f"op:{oid}"))

    def test_an_approval_that_ran_out_is_renewed_with_one_press(self):
        oid = self.refused("authority")
        self.grant("publish", self.acc)
        with self.core.store.tx() as c:
            c.execute("UPDATE approval SET expires_at=?", (self.clock.now(),))  # it waited for three days
            dispatch.retry(self.core, c, self.ws, oid, self.owner)
        self.drain()
        self.assertEqual((self.op(oid)["state"], [h["code"] for h in self.op(oid)["gate"]["hold"] if h["code"].startswith("approval")]), ("held", ["approval.expired"]))
        o = self.approve(self.edition(), self.acc, "private")
        self.assertEqual((o["id"], o["state"], o["visibility"]), (oid, "planned", "private"), "the delivery that waited is the one that goes, as it is approved now")
        self.drain()
        self.assertEqual((self.op(oid)["state"], len(self.videos()), self.core.store.val("SELECT count(*) FROM op")), ("private", 1, 1))
        self.assertIn({"by": self.owner, "why": "Approved again"}, [h["detail"] for h in ops.history(self.core.store.c, oid)])

    def test_approving_again_never_repeats_what_may_be_out(self):
        self.grant("publish", self.acc)
        oid = self.sent("public")
        with self.core.store.tx() as c:
            ops.move(self.core, c, oid, "dispatching", {"commit": "upload"})
            ops.move(self.core, c, oid, "held", {"why": "nobody knows"})
        with self.assertRaises(Conflict) as x:
            self.approve(self.edition(), self.acc, "private")
        self.assertEqual((x.exception.code, self.op(oid)["state"]), ("already_planned", "held"))

    def test_every_limit_of_a_permission_holds(self):
        cases = {"wrong visibility": dict(visibility=["private"]), "wrong language": dict(languages=["ko"]), "wrong environment": dict(environment="live"), "not started": dict(starts_at=self.clock.now() + DAY)}
        for name, kw in cases.items():
            with self.subTest(name):
                self.setUp()
                self.grant("publish", self.acc, **kw)
                self.refused("authority")

    def test_revoked_between_approval_and_sending(self):
        g = self.grant("publish", self.acc)
        oid = self.sent("public")
        self.step_up()
        self.core.auth.revoke_grant(self.sess["token"], self.ws, g["id"], "changed my mind")
        self.refused("authority", oid)

    def test_revoked_between_upload_and_release(self):
        g = self.grant("publish", self.acc)
        oid, real = self.sent("public"), YouTube.cover

        def revoke(self_, *a):
            self.step_up()
            self.core.auth.revoke_grant(self.sess["token"], self.ws, g["id"], "stop this one")
            return real(self_, *a)
        with mock.patch.object(YouTube, "cover", revoke):
            self.drain()
        o = self.op(oid)
        self.assertEqual((o["state"], self.videos()[0]["status"]["privacyStatus"]), ("private", "private"))
        self.assertIn("was taken back", o["hold_reason"])

    def test_total_and_daily_limits_of_a_grant(self):
        self.grant("publish", self.acc, limits={"per_day": 5, "total": 1})
        self.sent()
        self.drain()
        stories.refresh_kind(self.core, self.ws, "moon")
        with self.core.store.tx() as c:
            studio.create(self.core, c, self.ws, self.story("moon")["id"], "en", self.owner)
        self.run_jobs("edition.render")
        m = self.edition("moon")
        self.pass_review(m)
        o = self.approve(self.edition("moon"), self.acc)["id"]
        self.drain()
        self.assertEqual((self.op(o)["state"], len(self.videos())), ("held", 1))
        self.assertIn("all are used", self.op(o)["hold_reason"])

    def test_a_film_swapped_after_the_yes_does_not_go_out(self):
        self.grant("publish", self.acc)
        oid = self.sent("public")
        studio.blob(self.core, json.loads(self.edition()["files"])["video"]["sha256"]).write_bytes(b"swapped after approval")
        self.refused("edition.tampered", oid)

    def test_expired_approval_and_story(self):
        self.grant("publish", self.acc)
        oid = self.sent("public")
        self.clock.set(self.story()["expires_at"] + MINUTE)
        self.refused("story.expired", oid)
        self.assertIn("approval.expired", [h["code"] for h in self.op(oid)["gate"]["hold"]])

    def test_an_old_forecast_does_not_go_out(self):
        self.grant("publish", self.acc)
        oid = self.sent("public")
        self.clock.advance(5 * HOUR)
        self.refused("source.stale", oid)

    def test_a_film_with_a_disputed_fact_does_not_go_out(self):
        self.grant("publish", self.acc)
        oid = self.sent("public")
        with self.core.store.tx() as c:
            k = c.execute("SELECT key FROM claim WHERE key LIKE 'noaa.odds.%'").fetchone()[0]
            claims.set_status(self.core, c, self.ws, k, "disputed", "A reader found another figure.", self.owner)
        self.refused("claim", oid)

    def test_withdrawn_rights_of_the_platform(self):
        self.grant("publish", self.acc)
        oid = self.sent("public")
        with self.core.store.tx() as c:
            c.execute("UPDATE right_ SET status='denied',conditions='Terms changed' WHERE subject='youtube@test' AND use='publishing'")
        self.refused("rights.platform", oid)

    def test_quiet_hours_spacing_and_cap_wait(self):
        self.grant("publish", self.acc)
        with self.core.store.tx() as c:
            a = accounts.get(c, self.ws, self.acc)
            accounts.update(c, self.clock.now(), self.ws, self.owner, self.acc, a["version"], tz="America/New_York", quiet=[["08:00", "09:00"]])  # it is 08:30 there
        oid = self.sent()
        self.run_jobs("op.dispatch")
        o = self.op(oid)
        self.assertEqual((o["state"], len(self.videos())), ("planned", 0))
        self.assertIn("Quiet hours", o["hold_reason"])
        self.assertEqual(self.core.store.val("SELECT not_before FROM job WHERE state='queued' AND kind='op.dispatch'"), ms("2026-12-23T14:00"))
        self.drain()
        self.assertEqual(self.op(oid)["state"], "private")

    def limit(self, **kw):
        with self.core.store.tx() as c:
            a = accounts.get(c, self.ws, self.acc)
            accounts.update(c, self.clock.now(), self.ws, self.owner, self.acc, a["version"], **kw)

    def test_zero_posts_a_day_is_allowed_and_means_zero(self):
        self.grant("publish", self.acc)
        self.limit(daily_cap=0)
        self.refused("account.cap")

    def test_waiting_past_the_end_of_the_story_means_no_post(self):
        self.grant("publish", self.acc)
        self.limit(quiet=[["14:00", "13:00"]], tz="UTC")  # open for one hour a day, which is over by now
        self.limit(quiet=[["13:00", "12:00"]], tz="UTC")
        self.refused("story.expired")

    def test_unreviewed_language_stays_in_review(self):
        self.languages("en", "ko")
        with self.core.store.tx() as c:
            a = accounts.get(c, self.ws, self.acc)
            accounts.update(c, self.clock.now(), self.ws, self.owner, self.acc, a["version"], langs=["en", "ko"])
        e = self.make(lang="ko")
        with self.assertRaisesRegex(Denied, "competent reader"):
            self.pass_review(e)
        with self.assertRaisesRegex(Denied, "reads this language"):
            self.approve(e, self.acc)
        self.assertEqual(self.edition(lang="ko")["state"], "review")

    def test_review_of_an_older_version_does_not_count(self):
        self.grant("publish", self.acc)
        e = self.make()
        self.pass_review(e)
        with self.core.store.tx() as c:
            studio.create(self.core, c, self.ws, e["story_id"], "en", self.owner, edits={"title": "The Sun has a hole in it. What {night} can bring"})
        self.run_jobs("edition.render")
        n = self.edition()
        self.assertNotEqual(n["digest"], e["digest"])
        with self.assertRaises(Conflict):
            self.approve({**dict(n), "digest": e["digest"]}, self.acc)
        with self.assertRaises(Denied):
            self.approve(n, self.acc)

    def test_a_deleted_film_can_be_neither_passed_nor_approved(self):
        e = self.make("moon", "en")
        self.pass_review(e)
        with self.core.store.tx() as c:
            records.purge_films(self.core, c, self.ws, [e["id"]], "The source was withdrawn")
        for do in (lambda: self.pass_review(e), lambda: self.approve(e, self.acc, "private")):
            with self.assertRaises(Conflict) as x:
                do()
            self.assertEqual(x.exception.code, "film_deleted")

    def test_consent_withdrawn_at_the_platform(self):
        self.grant("publish", self.acc)
        oid = self.sent()
        self.fault("revoked")
        self.drain()
        self.assertEqual((self.op(oid)["state"], accounts.get(self.core.store.c, self.ws, self.acc)["status"], len(self.videos())), ("held", "revoked", 0))

    def test_preview_and_dispatch_agree(self):
        e = self.make()
        g = gate.check(self.core, self.core.store.c, ws=self.ws, e=e, account=accounts.get(self.core.store.c, self.ws, self.acc), visibility="public", phase="preview")
        self.assertEqual([h["code"] for h in g["hold"]], ["language.review"])
        self.assertIn("has not given permission to publish", g["authority"][0])


class Connecting(Platform):
    def fresh(self, **kw):
        with self.core.store.tx() as c:
            return accounts.create(c, self.clock.now(), self.ws, self.owner, **{**dict(platform="youtube", label="New", environment="test", adapter="youtube", endpoint=self.url, langs=["en"]), **kw})

    def begin(self, a):
        return connect.begin(self.core, self.ws, a, "practice-client", "practice-secret", "http://127.0.0.1:8728/cb", self.owner)

    def test_refused_replayed_late_and_forged_answers(self):
        a = self.fresh()
        b = allow(self.begin(a), "deny")
        self.assertFalse(connect.finish(self.core, b["state"], None, b["error"])["connected"])
        b = allow(self.begin(a))
        with self.assertRaises(Denied):
            connect.finish(self.core, f"{a}.guess", b["code"])
        with self.assertRaisesRegex(Conflict, "already connected"):
            connect.finish(self.core, b["state"], b["code"])
        with self.assertRaises(Denied):  # one use only
            connect.finish(self.core, b["state"], b["code"])
        b = allow(self.begin(a))
        self.clock.advance(16 * MINUTE)
        with self.assertRaisesRegex(Denied, "15 minutes"):
            connect.finish(self.core, b["state"], b["code"])

    def test_live_address_cannot_be_chosen_and_test_stays_local(self):
        with self.assertRaises(Invalid):
            self.fresh(endpoint="https://example.com")
        a = accounts.get(self.core.store.c, self.ws, self.fresh(environment="live", endpoint="https://evil.example"))
        self.assertEqual(a["endpoint"], "https://www.googleapis.com")
        with self.assertRaises(Invalid):
            self.begin(a["id"])

    def test_disconnect_revokes_at_the_platform(self):
        self.assertEqual(len(self.yt.d["refresh"]), 1)
        self.assertTrue(connect.disconnect(self.core, self.ws, self.acc, self.owner)["confirmed"])
        self.assertEqual(len(self.yt.d["refresh"]), 0)
        self.assertFalse(self.core.vault.has_secret(self.ws, f"youtube:{self.acc}"))

    def test_no_secret_in_database_or_receipts(self):
        self.grant("publish", self.acc)
        self.sent()
        self.drain()
        r = next(iter(self.yt.d["refresh"]))
        for t in ("audit", "receipt", "op", "op_event", "account", "job", "event"):
            self.assertNotIn(r, json.dumps([dict(x) for x in self.core.store.all(f"SELECT * FROM {t}")], default=str))
            self.assertNotIn("practice-secret", json.dumps([dict(x) for x in self.core.store.all(f"SELECT * FROM {t}")], default=str))


class Recall(Platform):
    def odds(self):
        return self.core.store.val("SELECT key FROM claim WHERE key LIKE 'noaa.odds.%'")

    def correct_source(self, minor=b"15/55/10"):
        b = (Path(__file__).parent / "fixtures/noaa/geomag.txt").read_bytes()
        self.clock.set(ms("2026-12-23T22:10"))
        for n in ("alerts", "three_day", "flares"):
            with self.core.store.tx() as c:
                c.execute("UPDATE source SET last_ok_at=? WHERE key='noaa_swpc'", (self.clock.now(),))
        self.put("noaa_swpc", "geomag", ms("2026-12-23T22:05"), b.replace(b"15/40/10", minor).replace(b"2205 UTC", b"2206 UTC"))
        return stories.refresh_kind(self.core, self.ws, "storm")

    def test_corrected_claim_after_publication(self):
        self.grant("publish", self.acc)
        self.grant("withdraw", self.acc)
        oid = self.sent("public")
        self.drain()
        self.assertEqual(self.op(oid)["state"], "public")
        r = self.correct_source()
        self.assertIsNotNone(r["recall"])
        rc = recall.view(self.core.store.c, self.ws, r["recall"])
        self.assertEqual([(i["lang"], i["status"], i["ops"][0]["state"]) for i in rc["items"]], [("en", "needs_action", "public")])
        self.assertEqual(self.core.store.val("SELECT severity FROM inbox WHERE dedupe=?", f"recall:{rc['id']}"), "critical")
        with self.core.store.tx() as c:
            rc = recall.act(self.core, c, self.ws, rc["id"], rc["items"][0]["edition"], "correct", self.owner)
        self.assertEqual(rc["items"][0]["status"], "in_progress")
        self.run_jobs("edition.render")
        n = self.edition()
        self.assertIn("55%", json.loads(n["meta"])["description"])
        self.assertEqual(self.op(oid)["state"], "public", "the old post stays until the corrected one is confirmed")
        self.pass_review(n)
        new = self.approve(self.edition(), self.acc, "public")["id"]
        self.drain()
        self.assertEqual((self.op(new)["state"], self.op(oid)["state"]), ("public", "withdrawn"))
        self.assertEqual(sorted(v["status"]["privacyStatus"] for v in self.videos()), ["private", "public"])
        self.assertIsNotNone(recall.view(self.core.store.c, self.ws, rc["id"])["closed_at"])

    def test_withdrawal_needs_authority_and_works_during_a_stop(self):
        self.grant("publish", self.acc)
        oid = self.sent("public")
        self.drain()
        self.core.stop.stop(f"ws:{self.ws}", self.owner, "phone", "wrong number on screen")
        rc = self.correct_source()["recall"]
        ed = recall.view(self.core.store.c, self.ws, rc)["items"][0]["edition"]
        with self.core.store.tx() as c:
            recall.act(self.core, c, self.ws, rc, ed, "withdraw", self.owner)
        self.drain()
        self.assertEqual(self.op(oid)["state"], "public")
        w = self.core.store.one("SELECT * FROM op WHERE kind='withdraw'")
        self.assertEqual(w["state"], "held")
        self.grant("withdraw", self.acc)
        with self.core.store.tx() as c:
            recall.act(self.core, c, self.ws, rc, ed, "withdraw", self.owner, delete=True)
        self.drain()
        self.assertEqual((self.op(oid)["state"], len(self.videos())), ("withdrawn", 0))
        self.assertIsNotNone(recall.view(self.core.store.c, self.ws, rc)["closed_at"])

    def test_a_hidden_post_can_still_be_deleted(self):
        self.grant("publish", self.acc)
        self.grant("withdraw", self.acc)
        oid = self.sent("public")
        self.drain()
        for delete, left in ((False, ["private"]), (True, [])):
            with self.core.store.tx() as c:
                dispatch.ask_withdraw(self.core, c, self.ws, oid, self.owner, "No longer wanted", delete=delete)
            self.drain()
            self.assertEqual((self.op(oid)["state"], [v["status"]["privacyStatus"] for v in self.videos()]), ("withdrawn", left))
        with self.core.store.tx() as c, self.assertRaisesRegex(Conflict, "nothing at the platform"):
            dispatch.ask_withdraw(self.core, c, self.ws, oid, self.owner, "Again", delete=True)

    def test_withdrawn_consent_reaches_every_edition_that_used_the_voice(self):
        self.languages("en", "ko")
        with self.core.store.tx() as c:
            assets.add(self.core, c, self.ws, self.owner, key="voice:guest", kind="voice", title="Guest voice", origin="licensed", creator="A narrator", licence="Signed agreement", licence_url="local:agreement-1", status="cleared", needs_consent=1,
                       generation={"engine": "supertonic-3-int8", "sid": 3, "langs": ["en", "ko"]})
            assets.grant_consent(self.core, c, self.ws, self.owner, "voice:guest", "narration", "Agreement signed on paper, folder 3", None)
        rule(self.core, self.ws, self.owner, voices={"en": "voice:guest", "ko": "voice:guest"})
        self.grant("publish", self.acc)
        oid = self.sent("public")
        self.drain()
        ko, moon = self.make(lang="ko"), None
        rule(self.core, self.ws, self.owner, voices={"en": assets.HOUSE_VOICE, "ko": assets.HOUSE_VOICE})
        moon = self.make("moon")
        with self.core.store.tx() as c:
            r = assets.withdraw_consent(self.core, c, self.ws, self.owner, "voice:guest", "The narrator asked us to stop.")
        self.assertEqual({(i["lang"], i["was"], i["status"]) for i in r["items"]}, {("en", "approved", "needs_action"), ("ko", "review", "done")})
        self.assertEqual((self.edition(lang="ko")["state"], self.edition("moon")["state"]), ("held", "review"), "editions with another voice go on")
        self.assertIsNotNone(ko and moon and oid)

    def test_recall_during_an_upload(self):
        self.grant("publish", self.acc)
        oid = self.sent("public")
        self.yt.pause.clear()
        t = threading.Thread(target=lambda: (work.one(self.core, "w", ["op.dispatch"]), self.core.store.release_thread()))
        t.start()
        self.assertTrue(self.yt.waiting.wait(20))
        with self.core.store.tx() as c:
            r = stories.withdraw(self.core, c, self.ws, self.story()["id"], self.owner, "The premise was wrong.")
        self.assertEqual(r["items"][0]["status"], "in_progress")
        self.yt.pause.set()
        t.join(30)
        self.drain()
        dispatch.sweep(self.core)
        self.assertEqual((self.op(oid)["state"], len(self.videos())), ("held", 0))
        self.assertIsNotNone(recall.view(self.core.store.c, self.ws, r["id"])["closed_at"])


class Package(Platform):
    def exp(self):
        return self.core.store.val("SELECT id FROM account WHERE adapter='export'")

    def test_package_is_complete_and_says_nothing_was_posted(self):
        e = self.make()
        self.pass_review(e)
        oid = self.approve(self.edition(), self.exp())["id"]
        self.drain()
        self.assertEqual(self.op(oid)["state"], "private")
        d = self.core.home / "exports" / oid
        self.assertEqual(sorted(p.name for p in d.iterdir()), ["READ ME FIRST.txt", "cover.jpg", "manifest.json", "post.txt", "subtitles.srt", "video.mp4"])
        m = json.loads((d / "manifest.json").read_text())
        self.assertEqual((m["posted"], m["digest"]), (False, e["digest"]))
        self.assertIn("Before a public post", (d / "READ ME FIRST.txt").read_text())
        self.assertIn("Nothing was posted anywhere", self.core.store.val("SELECT body FROM receipt WHERE op_id=?", oid))
        with self.core.store.tx() as c:
            dispatch.ask_withdraw(self.core, c, self.ws, oid, self.owner, "Not needed")
        self.drain()
        self.assertEqual((self.op(oid)["state"], d.exists()), ("withdrawn", False))

    def test_revoked_source_removes_controlled_exports(self):
        from attn.data import records
        e = self.make()
        self.pass_review(e)
        oid = self.approve(self.edition(), self.exp())["id"]
        self.drain()
        records.revoke_source(self.core, self.ws, "noaa_swpc", self.owner, "The licence ended.")
        self.assertFalse((self.core.home / "exports" / oid).exists())
        self.assertEqual(self.edition()["state"], "held")


class Autopilot(Platform):
    def auto(self, **kw):
        with self.core.store.tx() as c:
            a = accounts.get(c, self.ws, self.acc)
            accounts.update(c, self.clock.now(), self.ws, self.owner, self.acc, a["version"], **{"mode": "autopilot", "visibility_max": "unlisted", **kw})

    def trusted(self):
        """The owner's decision that a reader need not watch every film. How many good reviews it takes is tested with the workflow."""
        with self.core.store.tx() as c:
            r = flow.read(c, self.ws)
            r["langs"]["en"]["every"] = False
            flow.write(self.core, c, self.ws, r, self.owner)

    def test_without_authority_or_open_language_everything_waits(self):
        self.auto()
        self.make()
        self.drain()
        self.assertEqual((self.edition()["state"], self.core.store.val("SELECT count(*) FROM op"), len(self.videos())), ("review", 0, 0))

    def test_autopilot_posts_only_inside_signed_limits(self):
        self.auto()
        svc = self.core.auth.service(self.ws)
        for a in ("approve", "publish"):
            self.grant(a, self.acc, svc, visibility=["unlisted"])
        self.trusted()
        self.make()
        self.drain()
        o = self.core.store.one("SELECT * FROM op")
        self.assertEqual((o["state"], self.videos()[0]["status"]["privacyStatus"]), ("unlisted", "unlisted"))
        self.assertEqual(self.core.store.val("SELECT policy FROM approval"), "autopilot")

    def test_doubtful_editions_go_to_a_person(self):
        self.auto()
        svc = self.core.auth.service(self.ws)
        for a in ("approve", "publish"):
            self.grant(a, self.acc, svc, visibility=["unlisted"])
        self.trusted()
        self.stub.spoil = lambda q, plan, out: q["findings"].append({"code": "sound.quiet", "level": "major", "detail": "A quiet part", "at": 3.0})
        self.make()
        self.drain()
        self.assertEqual((self.edition()["state"], len(self.videos())), ("review", 0))


class Reconcile(Platform):
    def test_a_post_changed_outside_becomes_a_decision(self):
        self.grant("publish", self.acc)
        oid = self.sent("public")
        self.drain()
        self.videos()[0]["status"]["privacyStatus"] = "private"
        with self.core.store.tx() as c:
            self.core.jobs.enqueue(c, self.ws, "op.reconcile", "r1", {})
        self.run_jobs("op.reconcile")
        self.assertEqual(self.op(oid)["state"], "private")
        self.assertIsNotNone(self.core.store.val("SELECT 1 FROM inbox WHERE dedupe=?", f"drift:{oid}"))
        self.yt.d["videos"].clear()
        with self.core.store.tx() as c:
            self.core.jobs.enqueue(c, self.ws, "op.reconcile", "r2", {})
        self.run_jobs("op.reconcile")
        self.assertEqual(self.op(oid)["state"], "withdrawn")


del StoryCase  # its tests run in test_story
__all__ = ["SECOND", "desk", "SCORES", "PASS"]
