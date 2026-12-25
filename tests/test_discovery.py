"""All observations and outcomes in these tests are fictional."""

from copy import deepcopy
import json
import unittest

from discovery import (
    METRICS,
    demo,
    evaluate_creators,
    evaluate_forecasts,
    freeze,
    preregister,
    rank,
    review_weight,
)

T = "2026-06-01T12:00:00Z"
END = "2026-06-02T12:00:00Z"


def event(key="a", **extra):
    base = dict(
        id=key,
        event_id=key,
        source_id="stream",
        revision=0,
        platform="YouTube",
        language="en",
        category="Science",
        market="US",
        title="How does a prism work?",
        event_at="2026-06-01T11:40:00Z",
        received_at="2026-06-01T11:41:00Z",
        expires_at=END,
        views=150,
        saturation=50,
        fit=70,
        angle="Use rain",
        question="Why?",
        allowed_uses=["discovery", "forecast"],
    )
    return {**base, **extra}


class Ranking(unittest.TestCase):
    def test_demo(self):
        for w in ("hour", "day", "week", "month", "quarter", "year"):
            r = demo(window=w)
            json.dumps(r, allow_nan=False)
            self.assertTrue(r["simulated"])
            self.assertEqual(len(r["items"]), 7)
            self.assertEqual(r["coverage_gaps"], ["Facebook", "Other"])
            self.assertEqual(r["excluded"]["duplicate"], 1)
            self.assertEqual(r["excluded"]["stale"], 1)
        self.assertEqual(
            demo(platform="YouTube", category="Garden", language="en", market="us")[
                "eligible"
            ],
            1,
        )
        self.assertEqual(demo(platform="Facebook")["items"], [])

    def test_dedup_and_correction_as_known(self):
        rows = [
            event(),
            event(),
            event(revision=1, views=11, received_at="2026-06-01T12:01:00Z"),
            event(event_id="b", views=5),
            event("c", event_at="2026-06-01T12:10:00Z"),
        ]
        self.assertEqual(rank(rows, T), rank(reversed(rows), T))
        self.assertEqual(rank(rows, T)["items"][0]["views"]["hour"], 155)
        later = rank(rows, "2026-06-01T12:02:00Z")
        self.assertEqual(later["items"][0]["views"]["hour"], 16)
        self.assertEqual(later["excluded"]["superseded"], 2)
        self.assertEqual(rank([event(), event(views=12)], T)["excluded"]["conflict"], 2)

    def test_rights_and_withdrawal(self):
        for override in (
            {"expires_at": T},
            {"allowed_uses": []},
            {"allowed_uses": ["discovery"]},
        ):
            self.assertFalse(rank([event(), event(revision=1, **override)], T)["items"])
        for op in ("delete", "revoke", "expire"):
            marker = dict(source_id="stream", op=op, event_at=T, received_at=T)
            self.assertEqual(rank([marker, event()], T)["excluded"], {"withdrawn": 1})

    def test_timezone_and_boundaries(self):
        rows = [
            event(event_at="2026-06-01T07:00:00-04:00"),
            event(event_id="b", views=5),
        ]
        r = rank(rows, T, timezone="America/New_York")
        self.assertEqual(r["items"][0]["views"]["hour"], 5)
        self.assertEqual(r["items"][0]["prior_views"], 150)
        self.assertEqual(r["local_time"], "2026-06-01T08:00:00-04:00")
        with self.assertRaises(ValueError):
            rank(rows, T[:-1])

    def test_limit_and_ties(self):
        rows = [event(str(i)) for i in range(50)]
        self.assertEqual(len(rank(rows, T)["items"]), 10)
        self.assertEqual(rank(rows, T), rank(reversed(rows), T))
        self.assertEqual(rank(rows, T)["eligible"], 50)
        with self.assertRaises(ValueError):
            rank(rows, T, limit=11)


def trials(regression=False):
    plan = preregister("Fit predicts future views", T)
    rows = [event(str(i), views=100, fit=90) for i in range(10)] + [
        event(str(i), views=200, fit=1) for i in range(10, 20)
    ]
    report = rank(rows, T, momentum_weight=55)
    early = "2026-06-01T13:00:00Z"
    crossings = {str(i): None for i in range(20)}
    for i in range(10):
        crossings[str(i + (10 if regression else 0))] = END
    crossings["0" if regression else "10"] = early
    return [
        dict(
            forecast=freeze(report, plan, str(i)),
            crossings=crossings,
            received_at=END,
            observed_through=END,
        )
        for i in range(plan["sample"])
    ]


class Evaluation(unittest.TestCase):
    def test_frozen_fixed_horizon(self):
        rows = trials()
        self.assertEqual(evaluate_forecasts(rows, T)["status"], "inconclusive")
        self.assertEqual(evaluate_forecasts(rows[:-1], END)["status"], "inconclusive")
        r = evaluate_forecasts(rows, END)
        self.assertEqual(r["predicted"], dict(hit_rate=1, median_lead_hours=24))
        self.assertEqual(r["popularity"], dict(hit_rate=0.1, median_lead_hours=1))
        self.assertEqual(len(r["misses"]), 30)
        rows[0]["forecast"]["predicted"].pop()
        with self.assertRaises(ValueError):
            evaluate_forecasts(rows, END)

    def test_approval_and_reversal(self):
        history = []
        rows = trials()
        with self.assertRaises(PermissionError):
            review_weight(history, rows, END, actor="guest", reviewers={"owner"})
        self.assertEqual(
            review_weight(history, rows, END, actor="owner", reviewers={"owner"}), 55
        )
        self.assertEqual(
            review_weight(
                history, trials(True), END, actor="owner", reviewers={"owner"}
            ),
            50,
        )
        self.assertEqual(history[-1]["result"], "regression")

    def test_no_guessed_zero_or_demo_approval(self):
        rows = trials()
        rows[0]["crossings"].pop("5")
        self.assertEqual(evaluate_forecasts(rows, END)["status"], "inconclusive")
        rows = trials()
        rows[0]["forecast"] = freeze(demo(), rows[0]["forecast"]["plan"], "zero")
        with self.assertRaises(ValueError):
            evaluate_forecasts(rows, END)

    def test_creators_equal_age(self):
        plan = preregister("Less editing", T)
        arm = dict(
            platform="YouTube",
            language="de",
            category="DIY",
            market="DE",
            published_at=T,
        )
        for day in (7, 28):
            arm[str(day)] = dict.fromkeys(METRICS, 0)
            arm[str(day)]["measured_at"] = f"2026-06-{1 + day:02d}T12:00:00Z"
        control = deepcopy(arm)
        control["28"]["net_followers"] = -1
        pairs = [
            dict(human=control, experiment=arm, hypothesis=plan["hypothesis"], unit="1")
        ]
        later = "2026-07-01T12:00:00Z"
        r = evaluate_creators(pairs, plan, later)
        self.assertEqual(r["status"], "inconclusive")
        self.assertEqual(r["days"]["28"]["net_followers"]["mean_delta"], 1)
        control["7"]["measured_at"] = later
        with self.assertRaises(ValueError):
            evaluate_creators(pairs, plan, later)
