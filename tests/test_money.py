"""The month in money: every kind of cost on its own line, nothing guessed, and nothing added up that cannot be added."""
from __future__ import annotations

from tests.support import DAY
from tests.test_server import Served

USD = 1_000_000


class Statement(Served):
    def book(self, kind: str, amount: int, cur: str = "USD", ago: int = 1, mode: str = "live", dedupe: str = "") -> None:
        with self.core.store.tx() as c:
            self.core.budget.money(c, self.ws, dedupe or f"{kind}:{amount}:{cur}:{ago}:{mode}", kind, amount, cur, "manual", "", self.clock.now() - ago * DAY, mode=mode)

    def month(self) -> dict:
        return self.web.get(f"{self.W}/money")[1]["statement"]

    def test_every_cost_has_its_line_and_profit_comes_after_overhead(self):
        for k, n in (("actual", 10), ("late_bill", 2), ("credit", 3), ("shared", 4), ("overhead", 5), ("revenue", 30), ("estimate", 99)):
            self.book(k, n * USD)
        m = self.month()
        self.assertEqual({k: m[k] / USD for k in ("bills", "late_bills", "money_back", "direct_cost", "shared_cost", "overhead", "revenue", "contribution", "profit", "estimated")},
                         {"bills": 10, "late_bills": 2, "money_back": 3, "direct_cost": 9, "shared_cost": 4, "overhead": 5, "revenue": 30, "contribution": 17, "profit": 12, "estimated": 99})

    def test_two_ways_of_writing_a_refund_do_not_cancel_each_other_out(self):
        self.book("actual", 10 * USD)
        self.book("credit", -3 * USD)  # the app books a refund for work of its own like this
        self.book("credit", 2 * USD)  # and a person types it like this
        self.assertEqual((self.month()["money_back"], self.month()["direct_cost"]), (5 * USD, 5 * USD))

    def test_other_currencies_stand_beside_it_and_are_never_added_in(self):
        self.book("actual", 10 * USD)
        self.book("actual", 9_000 * USD, "KRW")
        self.book("revenue", 20_000 * USD, "KRW")
        m = self.month()
        self.assertEqual((m["currency"], m["direct_cost"], m["revenue"], m["profit"]), ("USD", 10 * USD, None, None))
        self.assertEqual([(o["currency"], o["direct_cost"], o["profit"]) for o in m["others"]], [("KRW", 9_000 * USD, 11_000 * USD)])

    def test_a_late_bill_belongs_to_its_own_month_and_is_not_lost(self):
        self.book("actual", 10 * USD)
        self.book("late_bill", 7 * USD, ago=40)
        m = self.month()
        self.assertEqual((m["direct_cost"], m["arrived_late"]), (10 * USD, 7 * USD), "it arrived now and is for an earlier month")
        self.assertEqual(self.web.get(f"{self.W}/money")[1]["entries"][-1]["micro"], 7 * USD)

    def test_practice_money_is_no_money(self):
        self.book("revenue", 50 * USD, mode="simulated")
        self.assertEqual((self.month()["revenue"], self.month()["profit"]), (None, None))

    def test_a_bill_can_be_written_down_for_the_day_it_belongs_to(self):
        self.again()
        b = {"kind": "late_bill", "amount": "7", "currency": "usd", "note": "voice", "number": "B-7", "day": self.clock.now() - 40 * DAY}
        self.assertEqual(self.do("money.add", b)[0], 200)
        self.assertEqual((self.month()["direct_cost"], self.month()["arrived_late"]), (0, 7 * USD))
        self.assertEqual(self.do("money.add", {**b, "number": "B-8", "day": self.clock.now() + 2 * DAY})[0], 422, "not in the future")
        self.assertEqual(self.do("money.add", {**b, "number": "B-9", "currency": "??"})[0], 422)


del Served
