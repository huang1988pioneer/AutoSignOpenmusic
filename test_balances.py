"""Regression checks for the sidebar amount and the read-only account report."""
import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import autosign
from test_autosign import COOKIE_ENV, FakeClient, base_script, ok_checkin, run_with


def profile(uid=1, credits=200, remaining=10):
    return {"user": {"id": uid}, "permissions_quota": [{"remaining": remaining}],
            "user_credit_balances": [{"credits": credits}]}


class SidebarTests(unittest.TestCase):
    def test_sidebar_combines_first_quota_and_first_balance_in_tenths(self):
        user = profile()
        user["user_credit_balances"].append({"credits": 500})
        user["permissions_quota"].append({"remaining": 700})
        self.assertEqual(autosign.summarize_user(user), "credits=21")
        self.assertEqual(autosign.summarize_user(profile(credits=5)), "credits=1.5")
        self.assertEqual(autosign.summarize_user(profile(credits=0, remaining=0)), "credits=0")
        for invalid in ({}, {"user_credit_balances": [{}]}, profile(credits=True), profile(remaining="bad")):
            self.assertEqual(autosign.summarize_user(invalid), "credits unknown")

    def test_actions_does_not_print_actual_credits(self):
        client = FakeClient(base_script({
            ("GET", "common-api/v1/user"): {"code": 200, "data": profile()},
            ("GET", "api/activity/check-in/status"): ok_checkin(today=True),
        }))
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(run_with(client, dict(COOKIE_ENV, GITHUB_ACTIONS="true"), {"probe": False}), 0)
        self.assertIn("ALREADY CLAIMED", output.getvalue())
        self.assertNotIn("credits=", output.getvalue())


class ReportTests(unittest.TestCase):
    def test_only_reads_profiles_preserves_slots_and_counts_each_user_once(self):
        from balances import collect
        env = {f"TOKEN_{n}": f"test-{n}" for n in (1, 2, 4, 5, 6, 33)}
        replies = {"test-1": profile(), "test-2": profile(), "test-4": profile(4, 0, 0),
                   "test-5": {"user": {"id": 5}}, "test-33": profile(33, 25)}
        def request(client, method, path, body=None):
            self.assertEqual((method, path), ("GET", "common-api/v1/user"))
            token = client.cookies["OPENMUSIC_ACCESS_TOKEN"]
            if token not in replies:
                raise autosign.ApiError(401, "expired", path)
            return {"code": 200, "data": replies[token]}

        with patch.object(autosign.OpenMusicClient, "_request", request):
            values = collect(env)
        self.assertEqual(values, [210, "same:1", None, 0, "unknown", "login"] + [None] * 26 + [35])

    def test_a_repeated_identity_prefers_the_matching_slot_without_returning_email(self):
        from balances import collect
        data = profile() | {"user": {"id": 123, "email": "Second@example.test"}}
        with patch.object(autosign.OpenMusicClient, "get_user", return_value=data):
            report = collect({"TOKEN_7": "a", "TOKEN_8": "b"}, {7: "first", 8: "second"})
        self.assertEqual(report[6:8], ["match:8", 210])
