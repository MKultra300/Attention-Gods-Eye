"""Posting by hand: one yes per clip, one press per network, and never a claim that something is public because a person said so."""
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from attn import flow, install, recover
from attn.core import Core
from attn.data import assets, rights
from attn.deliver import accounts, desk, dispatch, hand, ops, recall
from attn.kernel import backup
from attn.kernel.clock import DAY, HOUR
from attn.kernel.errors import Conflict, Denied, Invalid, NotFound
from tests.clip_support import ClipCase, heard
from tests.story_support import StoryCase
from tests.support import PASS
from tests.test_clips import FREE

FOUR = ["tiktok", "instagram", "youtube", "facebook"]


class PostCase(ClipCase):
    def setUp(self) -> None:
        super().setUp()
        self.clip = self.ready()[1][0]

    def place(self, platform: str, ws: str = "") -> str:
        return self.core.store.val("SELECT id FROM account WHERE workspace_id=? AND platform=? AND adapter='hand'", ws or self.ws, platform)

    def places(self, *names) -> list[str]:
        return [self.place(p) for p in names or FOUR]

    def give(self, to: str = "tiktok", every=None, e=None, actor: str = "", **k) -> dict:
        e = e or self.clip
        with self.core.store.tx() as c:
            return hand.give(self.core, c, self.ws, e["id"], e["digest"], self.place(to), self.places(*(every or FOUR)), actor or self.owner, **k)

    def up(self, op: str) -> dict:
        with self.core.store.tx() as c:
            return hand.up(self.core, c, self.ws, op, self.owner)

    def choose(self, platform: str, on: bool, edition: str = "", account: str = "") -> None:
        with self.core.store.tx() as c:
            hand.choose(self.core, c, self.ws, account or self.place(platform), on, self.owner, edition)

    def enough(self) -> bool:
        with self.core.store.tx() as c:
            return hand.enough(self.core, c, self.ws, self.clip["id"], self.owner)

    def page(self):
        return hand.listing(self.core, self.core.store.c, self.ws, self.owner)

    def on(self) -> list[str]:
        no = hand.off(self.core, self.ws)
        return [p for p in FOUR if self.place(p) not in no]

    def forbid(self) -> dict:
        """The person in the film takes their agreement back."""
        f = self.film(json.loads(self.core.store.val("SELECT angle FROM story WHERE id=?", self.clip["story_id"]))["film"])
        with self.core.store.tx() as c:
            return assets.withdraw_consent(self.core, c, self.ws, self.owner, self.core.store.val("SELECT key FROM asset WHERE id=?", f["asset_id"]), "they said no")

    def ops(self, e=None, kind: str = "publish") -> dict[str, dict]:
        """Every live delivery of this clip, by network."""
        return {r["platform"]: ops.get(self.core.store.c, r["id"]) for r in self.core.store.all("SELECT o.id,a.platform FROM op o JOIN account a ON a.id=o.account_id WHERE o.edition_id=? AND o.kind=? AND o.state<>'cancelled'", (e or self.clip)["id"], kind)}

    def states(self, e=None) -> dict[str, str]:
        return {k: o["state"] for k, o in self.ops(e).items()}

    def edition(self, eid: str):
        return self.core.store.one("SELECT * FROM edition WHERE id=?", eid)

    def film_of(self, op: str):
        return hand.film(self.core, self.ws, op)


class Places(PostCase):
    def test_every_workspace_can_post_to_four_networks_by_hand_from_the_first_minute(self):
        got = [a for a in accounts.listing(self.core.store.c, self.ws) if a["adapter"] == "hand"]
        self.assertEqual([(a["platform"], a["label"], a["status"], a["mode"], a["visibility_max"], a["environment"]) for a in got], [(p, n, "connected", "review", "public", "live") for p, n in zip(FOUR, ("TikTok", "Instagram", "YouTube", "Facebook"))])
        install.workspace(self.core, self.ws)
        self.assertEqual(len([a for a in accounts.listing(self.core.store.c, self.ws) if a["adapter"] == "hand"]), 4, "a second start adds nothing")

    def test_an_older_installation_gets_them_and_keeps_what_the_owner_named(self):
        with self.core.store.tx() as c:
            c.execute("DELETE FROM account WHERE adapter='hand' AND platform<>'tiktok'")
            c.execute("UPDATE account SET label='My dance channel' WHERE platform='tiktok'")
            c.execute("DELETE FROM right_ WHERE subject LIKE '%@hand'")
            c.execute("UPDATE meta SET v='older' WHERE k='catalogue'")
        self.assertEqual(install.renew(self.core), 1)
        self.assertEqual(sorted(a["label"] for a in accounts.listing(self.core.store.c, self.ws) if a["adapter"] == "hand"), ["Facebook", "Instagram", "My dance channel", "YouTube"])
        self.assertTrue(rights.check(self.core.store.c, self.clock.now(), self.ws, "platform", "tiktok@hand", "publishing")[0])

    def test_a_practice_workspace_practises_only(self):
        self.step_up()
        p = self.core.auth.add_workspace(self.sess["token"], self.ws, PASS, "Practice", "UTC", practice=True)
        install.workspace(self.core, p)
        self.assertEqual({a["environment"] for a in accounts.listing(self.core.store.c, p) if a["adapter"] == "hand"}, {"test"})

    def test_what_a_person_posts_never_runs_by_itself(self):
        a = accounts.get(self.core.store.c, self.ws, self.place("tiktok"))
        with self.assertRaises(Invalid) as x, self.core.store.tx() as c:
            accounts.update(c, self.clock.now(), self.ws, self.owner, a["id"], a["version"], mode="autopilot")
        self.assertIn("yourself", x.exception.message)

    def test_an_app_may_still_not_post_to_tiktok(self):
        """The rule for a person and the rule for a program are two rules."""
        c, now = self.core.store.c, self.clock.now()
        self.assertEqual(rights.check(c, now, self.ws, "platform", "tiktok@hand", "publishing"), (True, ""))
        ok, why = rights.check(c, now, self.ws, "platform", "tiktok@live", "publishing")
        self.assertEqual((ok, "not allowed" in why), (False, True))
        with self.assertRaises(Invalid), self.core.store.tx() as c:
            accounts.create(c, now, self.ws, self.owner, platform="tiktok", label="x", environment="live")

    def test_the_workflow_does_not_draw_them(self):
        """They take every language and nothing about them runs by itself, so there is nothing to connect."""
        mine = set(self.places())
        self.assertFalse(mine & set(flow.read(self.core.store.c, self.ws)["dests"]))


class Giving(PostCase):
    def test_one_press_says_yes_and_hands_the_film_out(self):
        o = self.give("tiktok")
        e = self.edition(self.clip["id"])
        self.assertEqual((e["state"], o["state"], o["visibility"], o["dispatched_at"]), ("approved", "ready", "public", self.clock.now()))
        self.assertEqual(self.states(), dict.fromkeys(FOUR, "ready"))
        self.assertEqual([k for k, x in self.ops().items() if x["dispatched_at"]], ["tiktok"], "only the first one was handed out")
        r = self.core.store.one("SELECT * FROM review WHERE edition_id=? AND reviewer_kind='human'", e["id"])
        self.assertEqual((r["reviewer"], r["reviewer_kind"], r["verdict"], r["digest"], r["scores"]), (self.owner, "human", "pass", e["digest"], "{}"))
        self.assertEqual({(a["by_principal"], a["policy"], a["digest"]) for a in self.core.store.all("SELECT * FROM approval WHERE edition_id=?", e["id"])}, {(self.owner, "person", e["digest"])})
        path, name = self.film_of(o["id"])
        self.assertEqual((path.read_bytes()[4:8], name), (b"ftyp", "Why does nobody talk about this.mp4"))
        self.jobs("op.dispatch")
        self.assertEqual(self.states(), dict.fromkeys(FOUR, "ready"), "the queue has nothing to do for them")

    def test_yes_it_is_up_is_written_down_as_what_a_person_said(self):
        o = self.up(self.give("tiktok")["id"])
        self.assertEqual((o["state"], ops.SAY["told"]), ("told", "Posted by you"))
        r = [dict(x) for x in self.core.store.all("SELECT * FROM receipt WHERE op_id=?", o["id"])]
        b = json.loads(r[0]["body"])
        self.assertEqual((len(r), r[0]["kind"], b["by"], "not confirmed" in b["note"]), (1, "told", self.owner, True))
        self.assertIsNone(o["confirmed_at"], "nobody but the platform confirms")

    def test_one_network_after_the_other_with_one_yes_for_the_film(self):
        a = self.give("tiktok")
        self.up(a["id"])
        b = self.give("instagram")
        self.assertEqual(self.states(), {"tiktok": "told", "instagram": "ready", "youtube": "ready", "facebook": "ready"})
        self.assertTrue(b["dispatched_at"])
        for p in ("youtube", "facebook"):
            self.up(b["id"])
            b = self.give(p)
        self.up(b["id"])
        self.assertEqual(self.states(), dict.fromkeys(FOUR, "told"))
        self.assertEqual(self.core.store.val("SELECT count(*) FROM review WHERE reviewer_kind='human'"), 1, "one yes for one film")

    def test_pressing_twice_gives_the_same_delivery(self):
        a, b = self.give("tiktok"), self.give("tiktok")
        self.assertEqual((a["id"], self.core.store.val("SELECT count(*) FROM op")), (b["id"], 4))
        self.up(a["id"])
        with self.assertRaises(Conflict) as x:
            self.give("tiktok")
        self.assertIn("already", x.exception.message, "the same film goes to one place once")

    def test_a_yes_by_mistake_can_be_taken_back(self):
        o = self.up(self.give("tiktok")["id"])
        with self.core.store.tx() as c:
            o = hand.back(self.core, c, self.ws, o["id"], self.owner)
        self.assertEqual(o["state"], "ready")
        self.assertEqual(self.up(o["id"])["state"], "told")

    def test_only_the_networks_a_person_chose(self):
        self.give("instagram", every=["instagram", "youtube"])
        self.assertEqual(self.states(), {"instagram": "ready", "youtube": "ready"})
        self.assertEqual(self.on(), FOUR, "what one clip gets says nothing about the next")
        with self.assertRaises(Invalid):
            self.give("tiktok", every=["youtube"])

    def test_leaving_one_out_later(self):
        a = self.give("tiktok")
        with self.core.store.tx() as c:
            hand.leave(self.core, c, self.ws, self.ops()["facebook"]["id"], self.owner)
        self.assertEqual(self.states(), {"tiktok": "ready", "instagram": "ready", "youtube": "ready"})
        self.assertEqual(self.on(), FOUR, "leaving a network out of one clip changes nothing for the next")
        self.assertEqual(self.page()["clips"][0]["left"], ["facebook"])
        self.up(a["id"])
        self.give("instagram", every=["tiktok", "instagram", "youtube"])
        self.assertNotIn("facebook", self.states())
        self.give("facebook")
        self.assertEqual((self.states()["facebook"], self.page()["clips"][0]["left"]), ("ready", []), "a second thought")

    def test_a_network_is_switched_off_for_this_clip_and_for_all_that_come(self):
        self.give("tiktok")
        for n in ("facebook", "tiktok"):
            self.choose(n, False, self.clip["id"])
        self.assertEqual(self.on(), ["instagram", "youtube"])
        self.assertEqual(self.states(), {"tiktok": "ready", "instagram": "ready", "youtube": "ready"}, "what was handed out may be up, so that question stays")
        self.choose("facebook", True, self.clip["id"])
        self.assertEqual(self.on(), ["instagram", "youtube", "facebook"])
        with self.assertRaises(NotFound):
            self.choose("tiktok", True, account="ac_nothing")

    def test_enough_of_this_clip(self):
        a = self.give("tiktok")
        with self.assertRaises(Conflict) as x:
            self.enough()
        self.assertEqual((x.exception.code, len(self.states())), ("asked", 4), "first the answer: is it up?")
        self.up(a["id"])
        self.assertFalse(self.enough(), "a part of it is out")
        self.assertEqual(self.states(), {"tiktok": "told"})

    def test_a_clip_nobody_started_can_be_put_away_whole(self):
        self.assertTrue(self.enough())

    def test_an_older_version_is_refused(self):
        self.change(self.clip, title="Another title")
        with self.assertRaises(Conflict):
            self.give("tiktok")
        with self.assertRaises(Conflict) as x, self.core.store.tx() as c:
            hand.give(self.core, c, self.ws, self.edition(self.clip["id"])["id"], "0" * 64, self.place("tiktok"), self.places(), self.owner)
        self.assertEqual(self.core.store.val("SELECT count(*) FROM op"), 0, x.exception.message)

    def test_a_yes_from_last_week_is_asked_anew(self):
        self.give("tiktok")
        self.clock.advance(5 * DAY)
        with self.assertRaises(Conflict):
            self.film_of(self.ops()["tiktok"]["id"])
        o = self.give("instagram")
        self.assertTrue(self.film_of(o["id"]))
        self.assertEqual(self.core.store.val("SELECT count(*) FROM op"), 4)

    def test_the_text_fits_the_network_and_names_the_maker(self):
        e = self.ready("tears.mp4", mine=False, terms=FREE)[1][0]
        m, t = json.loads(e["meta"]), hand.words(e)
        self.assertEqual((set(t), t["youtube"]), (set(FOUR), m["description"]), "YouTube takes the title from the name of the file")
        self.assertEqual(t["tiktok"], f"{m['title']}\n\n{m['description']}")
        e = self.change(e, title="A title " * 12, about="A long story about it. " * 86, tags=["one", "two"])
        t = hand.words(e)
        for k in ("tiktok", "instagram", "facebook"):
            self.assertTrue(len(t[k]) <= 2200 and FREE["attribution"] in t[k] and t[k].endswith("#one #two") and "…" in t[k], (k, len(t[k])))
        self.assertGreater(len(t["youtube"]), len(json.loads(e["meta"])["description"]) - 1)
        self.assertEqual(json.loads(self.clip["meta"])["description"], "", "an own film without a text of its own")
        t, m = hand.words(self.clip), json.loads(self.clip["meta"])
        self.assertEqual(set(t.values()), {m["title"]}, "there is always something to paste, otherwise the text of the network before would still be in the clipboard")

    def test_the_title_becomes_a_name_every_computer_accepts(self):
        for t, n in (("What? Really: 50/50 <now>", "What Really 50 50 now.mp4"), ("왜 아무도 이 이야기를 하지 않을까요?", "왜 아무도 이 이야기를 하지 않을까요.mp4"), ("...", "clip.mp4"), ("a" * 140, "a" * 100 + ".mp4"), ("One\nTwo\t3", "One Two 3.mp4")):
            self.assertEqual(hand.filename(t), n)


class Readers(PostCase):
    def korean(self):
        self.cut.heard = heard("ko")
        return self.ready("seoul.mp4", body=b"korean film")[1][0]

    def test_somebody_must_understand_what_is_said(self):
        e = self.korean()
        with self.assertRaises(Denied) as x:
            self.give("tiktok", e=e)
        self.assertEqual((x.exception.code, x.exception.detail), ("language", {"lang": "ko", "own": True}))
        self.assertEqual(self.core.store.val("SELECT count(*) FROM op"), 0)
        with self.core.store.tx() as c:
            hand.reads(self.core, c, self.ws, self.owner, "ko")
        self.assertEqual(json.loads(self.core.store.val("SELECT langs FROM membership WHERE principal_id=?", self.owner)), ["en", "ko"])
        self.assertEqual(self.give("tiktok", e=e)["state"], "ready")
        self.assertEqual(self.core.store.val("SELECT count(*) FROM audit WHERE action='member.reads'"), 1)

    def test_only_the_owner_speaks_for_themselves(self):
        self.step_up()
        kim = self.core.auth.add_member(self.sess["token"], self.ws, "Kim", "kim", "another long phrase here", "operator", ["en"])
        e = self.korean()
        with self.assertRaises(Denied) as x:
            self.give("tiktok", e=e, actor=kim)
        self.assertEqual(x.exception.detail, {"lang": "ko", "own": False})
        with self.assertRaises(Denied), self.core.store.tx() as c:
            hand.reads(self.core, c, self.ws, kim, "ko")

    def test_a_film_without_words_needs_no_reader(self):
        self.cut.heard = heard("none")
        e = self.ready("waves.mp4", body=b"waves")[1][0]
        with self.core.store.tx() as c:
            c.execute("UPDATE membership SET langs='[\"ko\"]'")
        self.assertEqual(self.give("tiktok", e=e)["state"], "ready")


class Held(PostCase):
    def test_nothing_is_handed_out_after_stop_and_what_is_out_can_still_be_written_down(self):
        o = self.give("tiktok")
        self.core.stop.stop(f"ws:{self.ws}", self.owner, "browser", "stop")
        for t in ("tiktok", "instagram"):
            with self.assertRaises(Conflict) as x:
                self.give(t)
            self.assertEqual(x.exception.code, "gate")
            self.assertEqual([r["code"] for r in x.exception.detail["reasons"]], ["stopped"])
        with self.assertRaises(Conflict):
            self.film_of(o["id"])
        self.assertEqual(self.up(o["id"])["state"], "told", "a fact is a fact")

    def test_one_paused_network_leaves_the_others_alone(self):
        self.core.stop.stop(f"ch:{self.place('tiktok')}", self.owner, "browser", "pause")
        with self.assertRaises(Conflict):
            self.give("tiktok")
        self.assertEqual(self.states(), {}, "a refusal leaves nothing half done")
        self.assertEqual(self.give("instagram", every=["instagram", "youtube"])["state"], "ready")

    def test_a_paused_network_among_the_others_waits(self):
        """The first network works; a paused one that was also chosen says so when its turn comes."""
        self.core.stop.stop(f"ch:{self.place('facebook')}", self.owner, "browser", "pause")
        self.assertEqual(self.give("tiktok")["state"], "ready")
        self.assertEqual(self.states()["facebook"], "held")

    def test_withdrawn_permission_stops_the_file(self):
        o = self.give("tiktok")
        self.forbid()
        with self.assertRaises(Conflict):
            self.film_of(o["id"])
        self.assertEqual(self.states(), {"tiktok": "ready"}, "what was handed out may be up; the rest is cancelled")

    def test_quiet_hours_gaps_and_authorizations_are_for_what_runs_by_itself(self):
        a = self.place("tiktok")
        with self.core.store.tx() as c:
            c.execute("UPDATE account SET quiet='[[\"00:00\",\"23:59\"]]',daily_cap=1,spacing_ms=? WHERE id=?", (DAY, a))
        self.up(self.give("tiktok")["id"])
        e = self.ready("second.mp4", body=b"another film")[1][0]
        self.assertEqual(self.give("tiktok", e=e)["state"], "ready")


class Replaced(PostCase):
    def test_a_new_version_asks_about_what_was_handed_out(self):
        self.give("tiktok")
        new = self.change(self.edition(self.clip["id"]), title="A better title")
        self.assertEqual(self.states(), {"tiktok": "ready"}, "the others never left")
        self.assertEqual(self.edition(self.clip["id"])["state"], "superseded")
        p = hand.listing(self.core, self.core.store.c, self.ws)
        self.assertEqual([(x["platform"], x["edition"], x["title"]) for x in p["asked"]], [("tiktok", self.clip["id"], "Why does nobody talk about this?")])
        with self.core.store.tx() as c:
            hand.leave(self.core, c, self.ws, p["asked"][0]["op"], self.owner)
        self.assertEqual((self.states(), hand.listing(self.core, self.core.store.c, self.ws)["asked"]), ({}, []))
        self.assertEqual(self.give("tiktok", e=new)["state"], "ready")

    def test_a_post_of_the_older_version_stays_a_post(self):
        o = self.up(self.give("tiktok")["id"])
        new = self.change(self.edition(self.clip["id"]), title="A better title")
        self.assertEqual(ops.get(self.core.store.c, o["id"])["state"], "told")
        self.give("tiktok", e=new)
        self.assertEqual(self.states(new)["tiktok"], "ready", "the new version is another film; a person decides whether it goes up as well")


class TakingDown(PostCase):
    def test_a_recall_reaches_what_a_person_posted(self):
        self.up(self.give("tiktok", every=["tiktok"])["id"])
        r = self.forbid()
        item = next(i for i in r["items"] if i["edition"] == self.clip["id"])
        self.assertEqual((r["closed_at"], item["status"]), (None, "needs_action"))
        with self.core.store.tx() as c:
            recall.act(self.core, c, self.ws, r["id"], self.clip["id"], "withdraw", self.owner)
        self.jobs("op.dispatch")
        w = self.ops(kind="withdraw")["tiktok"]
        self.assertEqual(w["state"], "ready", "a person has to take it down")
        self.assertEqual([(x["platform"], x["op"]) for x in hand.listing(self.core, self.core.store.c, self.ws)["down"]], [("tiktok", w["id"])])
        with self.core.store.tx() as c:
            hand.up(self.core, c, self.ws, w["id"], self.owner)
        self.assertEqual((self.states()["tiktok"], self.ops(kind="withdraw")["tiktok"]["state"]), ("withdrawn", "withdrawn"))
        self.assertIsNotNone(recall.view(self.core.store.c, self.ws, r["id"])["closed_at"])
        self.assertEqual(self.edition(self.clip["id"])["files"], "{}", "the last post is gone, so the film goes as well")
        self.assertEqual(json.loads(self.core.store.val("SELECT body FROM receipt WHERE kind='withdrawn'"))["note"], "A person said that this post is gone. The platform has not confirmed it.")

    def test_a_film_that_may_be_up_keeps_the_recall_open(self):
        o = self.give("tiktok", every=["tiktok"])
        r = self.forbid()
        self.assertIsNone(r["closed_at"])
        with self.core.store.tx() as c:
            hand.leave(self.core, c, self.ws, o["id"], self.owner)  # it never went up
        self.assertIsNotNone(recall.view(self.core.store.c, self.ws, r["id"])["closed_at"])


class Page(PostCase):
    def test_practice_opens_no_real_page(self):
        self.assertTrue(all(n["address"].startswith("https://") for n in self.page()["networks"]))
        self.step_up()
        ws = self.core.auth.add_workspace(self.sess["token"], self.ws, PASS, "Practice", "UTC", practice=True)
        install.workspace(self.core, ws)
        n = hand.listing(self.core, self.core.store.c, ws)["networks"]
        self.assertEqual([(x["platform"], x["practice"], x["address"]) for x in n], [(k, True, "") for k in FOUR])

    def test_finished_clips_wait_the_best_of_the_newest_recording_first(self):
        self.clock.advance(HOUR)
        _, b = self.ready("later.mp4", body=b"a later film")
        p = self.page()
        self.assertEqual([x["id"] for x in p["clips"]][:2], [b[0]["id"], b[1]["id"]])
        self.assertIn(self.clip["id"], [x["id"] for x in p["clips"]])
        x = next(x for x in p["clips"] if x["id"] == self.clip["id"])
        self.assertEqual((x["digest"], x["title"], x["film"], x["lang"], x["name"], x["ops"], x["reads"], x["hold"]), (self.clip["digest"], "Why does nobody talk about this?", "surf", "en", "Why does nobody talk about this.mp4", {}, True, []))
        self.assertEqual([(n["platform"], n["name"], n["how"], n["on"]) for n in p["networks"]], [(k, n, "hand", True) for k, n in zip(FOUR, ("TikTok", "Instagram", "YouTube", "Facebook"))])
        for n in p["networks"]:
            self.assertTrue(n["address"].startswith("https://") and n["steps"], n)

    def test_a_started_clip_stands_first_until_every_network_is_done(self):
        self.clock.advance(HOUR)
        self.ready("later.mp4", body=b"a later film")
        o = self.give("tiktok", every=["tiktok", "instagram"])
        p = self.page()
        self.assertEqual((p["clips"][0]["id"], p["clips"][0]["ops"]["tiktok"]["handed"], p["clips"][0]["ops"]["instagram"]["handed"]), (self.clip["id"], True, False))
        self.up(o["id"])
        self.up(self.give("instagram", every=["tiktok", "instagram"])["id"])
        p = self.page()
        self.assertNotIn(self.clip["id"], [x["id"] for x in p["clips"]])
        self.assertEqual([(x["platform"], x["state"], x["title"]) for x in p["posted"]], [("instagram", "told", "Why does nobody talk about this?"), ("tiktok", "told", "Why does nobody talk about this?")])

    def test_a_connected_channel_takes_the_place_of_posting_there_by_hand(self):
        with self.core.store.tx() as c:
            a = accounts.create(c, self.clock.now(), self.ws, self.owner, platform="youtube", label="My channel", environment="live", langs=["en"])
            accounts.set_status(c, self.clock.now(), self.ws, a, "connected")
        self.assertEqual([(n["platform"], n["name"], n["how"]) for n in self.page()["networks"]], [("tiktok", "TikTok", "hand"), ("instagram", "Instagram", "hand"), ("youtube", "My channel", "auto"), ("facebook", "Facebook", "hand")])

    def test_the_inbox_has_one_line_for_what_waits(self):
        box = [x for x in desk.inbox(self.core.store.c, self.ws, self.clock.now()) if x["kind"] == "review"]
        self.assertEqual((len(box), box[0]["next_action"]["view"]), (1, "post"))
        self.up(self.give("tiktok", every=["tiktok", "instagram"])["id"])
        box = [x for x in desk.inbox(self.core.store.c, self.ws, self.clock.now()) if x["kind"] == "review"]
        self.assertEqual((len(box), self.clip["id"] in box[0]["editions"]), (1, True), "Instagram is still open")


class Connected(PostCase):
    """A channel that the app serves by itself stands among the networks: the same press, but no tab and no last button."""

    def setUp(self) -> None:
        super().setUp()
        with self.core.store.tx() as c:
            self.tube = accounts.create(c, self.clock.now(), self.ws, self.owner, platform="youtube", label="My channel", environment="live", langs=["en"])
            accounts.set_status(c, self.clock.now(), self.ws, self.tube, "connected")

    def press(self, *every) -> dict:
        with self.core.store.tx() as c:
            return hand.give(self.core, c, self.ws, self.clip["id"], self.clip["digest"], every[0], list(every), self.owner)

    def allowed(self) -> None:
        """The owner has read the terms of the platform and signed a permission."""
        with self.core.store.tx() as c:
            rights.set_right(c, self.clock.now(), self.ws, self.owner, kind="platform", subject="youtube@live", use="publishing", status="conditional", conditions="My own channel.", confirmed=True)
        self.grant("publish", self.tube, environment="live")

    def sending(self) -> dict | None:
        r = self.core.store.one("SELECT id FROM op WHERE account_id=? AND state<>'cancelled'", self.tube)
        return ops.get(self.core.store.c, r[0]) if r else None

    def test_without_a_signed_permission_it_refuses_at_once_and_says_why(self):
        with self.assertRaises(Conflict) as x:
            self.press(self.tube)
        self.assertEqual((x.exception.code, [h["code"] for h in x.exception.detail["reasons"]]), ("gate", ["rights.platform", "authority"]), "everything that is missing, at once")
        self.assertIsNone(self.sending(), "nothing is left behind that somebody would have to clean up")
        self.assertEqual(self.edition(self.clip["id"])["state"], "review")
        self.allowed()
        o = self.press(self.tube)
        self.assertEqual((o["state"], o["id"]), ("planned", self.sending()["id"]))
        self.assertEqual(self.core.store.val("SELECT count(*) FROM job WHERE kind='op.dispatch' AND state='queued'"), 1)

    def test_it_goes_along_with_the_others_and_never_blocks_them(self):
        o = self.press(self.place("tiktok"), self.tube)
        self.assertEqual((o["state"], self.sending()["state"]), ("ready", "planned"))
        self.jobs("op.dispatch")
        self.assertEqual((self.sending()["state"], self.states()["tiktok"]), ("held", "ready"))
        self.up(o["id"])
        self.assertEqual(self.page()["clips"][0]["ops"][self.tube]["state"], "held", "the clip still waits for its second network")
        with self.assertRaises(Conflict) as x:
            self.press(self.tube)
        self.assertEqual([h["code"] for h in x.exception.detail["reasons"]], ["rights.platform", "authority"])
        self.assertEqual(self.sending()["state"], "held")
        self.allowed()
        self.assertEqual(self.press(self.tube)["state"], "planned", "the same press works once the reasons are gone")
        with self.assertRaises(Conflict) as x:
            with self.core.store.tx() as c:
                ops.move(self.core, c, self.sending()["id"], "dispatching", {})
                hand.give(self.core, c, self.ws, self.clip["id"], self.clip["digest"], self.tube, [self.tube], self.owner)
        self.assertEqual(x.exception.code, "already")

    def test_enough_ends_what_is_on_hold_there(self):
        o = self.press(self.place("tiktok"), self.tube)
        self.jobs("op.dispatch")
        self.up(o["id"])
        self.assertFalse(self.enough(), "it is up on TikTok, so it is not thrown away")
        self.assertIsNone(self.sending())
        self.assertNotIn(self.clip["id"], [x["id"] for x in self.page()["clips"]])


class Elsewhere(PostCase):
    """What the rest of the system may and may not do with these deliveries."""

    def test_nobody_asks_a_platform_about_them(self):
        o = self.give("tiktok")
        dispatch.reconcile(self.core, {"workspace_id": self.ws, "payload": {}})
        self.assertEqual(self.states()["tiktok"], "ready")
        r = recover.survey(self.core, self.ws)
        self.assertEqual(r["channels"], [])
        self.assertIn(o["id"], [x["id"] for x in r["deliveries"]])

    def test_the_inbox_says_what_waits_and_what_has_to_come_down(self):
        box = lambda: {x["id"].split(":")[0]: x for x in desk.inbox(self.core.store.c, self.ws, self.clock.now())}
        n = len(box()["review"]["editions"])
        for p in ("tiktok", "instagram"):
            self.up(self.give(p, every=["tiktok", "instagram"])["id"])
        self.assertEqual(len(box()["review"]["editions"]), n - 1, "this clip is out")
        r = self.forbid()
        with self.core.store.tx() as c:
            recall.act(self.core, c, self.ws, r["id"], self.clip["id"], "withdraw", self.owner)
        b = box()
        self.assertEqual((b["down"]["next_action"]["view"], b["down"]["severity"]), ("post", "high"))
        self.assertTrue(b["down"]["title"].startswith("Take it down on "))


class Restored(PostCase):
    def test_after_a_restore_the_person_is_asked_before_it_is_offered_again(self):
        """It may have been posted in the minutes no copy knows about."""
        disk = Path(tempfile.mkdtemp(prefix="attn-bk-"))
        self.addCleanup(shutil.rmtree, disk, True)
        self.give("tiktok")
        self.assertEqual({k: bool(o["dispatched_at"]) for k, o in self.ops().items()}, {"tiktok": True, "instagram": False, "youtube": False, "facebook": False})
        (disk / "copy").mkdir()
        self.core.backup.protect(PASS, disk / "copy")
        self.core.backup.make()
        self.core.backup.flush()
        backup.restore(disk / "copy", disk / "new", PASS, clock=self.clock, kdf_n=2 ** 10)
        core = Core(disk / "new", self.clock, kdf_n=2 ** 10)
        self.addCleanup(core.close)
        got = {r["platform"]: (r["state"], bool(r["dispatched_at"])) for r in core.store.all("SELECT o.*,a.platform FROM op o JOIN account a ON a.id=o.account_id")}
        self.assertEqual(got, {k: ("ready", True) for k in FOUR})
        self.assertEqual({r["status"] for r in core.store.all("SELECT status FROM account WHERE adapter='hand'")}, {"connected"}, "there was no sign-in to lose")


class Narrated(StoryCase):
    """A film with a computer voice takes the same way out."""

    def test_changing_the_workflow_leaves_them_alone(self):
        e = self.make()
        self.pass_review(e)
        o = self.approve(e, self.core.store.val("SELECT id FROM account WHERE adapter='hand' AND platform='tiktok'"), "public")
        with self.core.store.tx() as c:
            r = flow.read(c, self.ws)
            self.assertNotIn(o["account_id"], r["dests"])
            self.assertEqual([x["id"] for x in flow.Flow(self.core)._touched(c, self.ws, r)["posts_wait"]], [], "a person decided this one film: the rules for what runs by itself do not undo it")
