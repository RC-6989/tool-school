"""Offline tests for the opt-in live harness. No actual network requests."""
from pathlib import Path
import unittest
from unittest.mock import patch

from scripts import check_live as live

EXAMPLES = Path(__file__).resolve().parents[1] / "examples/github"


class LiveHarnessTests(unittest.TestCase):
    @patch("scripts.check_live.fetch")
    def test_unexpected_content_and_auth_never_pass(self, fetch):
        for status, data, outcome in [
            (200, {"full_name": "wrong", "private": False}, "failed"),
            (200, {"full_name": "RC-6989/tool-school", "private": False}, "passed"),
            (200, {}, "failed"), (301, None, "failed"), (401, None, "access_blocked"),
            (403, None, "access_blocked"), (429, None, "failed"),
        ]:
            fetch.return_value = status, data
            row = live.run_one(EXAMPLES, "github", "do-not-forward")
            self.assertEqual(row["outcome"], outcome)
            self.assertTrue(row["negative_control_rejected"])
            fetch.assert_called_with("github", "/repos/RC-6989/tool-school", None)
            self.assertNotIn("do-not-forward", str(row))

    @patch("scripts.check_live.fetch")
    def test_changed_route_or_validation_failure_stops_before_network(self, fetch):
        original = live.openapi.load(EXAMPLES / "2026-03-10.json")
        method, path, item, op = original.operations["repos/get"]
        with patch.object(live.openapi, "load", return_value=original):
            for m, p in [("POST", path), (method, path + "/changed")]:
                original.operations["repos/get"] = (m, p, item, op)
                self.assertEqual(live.run_one(EXAMPLES, "github")["stage"], "route")
            original.operations["repos/get"] = (method, path, item, op)
            with patch.object(live.Toolset, "validate", return_value=None):
                self.assertEqual(live.run_one(EXAMPLES, "github")["stage"], "validate")
            with patch.object(live.Toolset, "validate", side_effect=[None, ValueError("limit")]):
                row = live.run_one(EXAMPLES, "github")
                self.assertEqual(row["outcome"], "failed")
                self.assertNotIn("negative_control_rejected", row)
        fetch.assert_not_called()

    @patch("scripts.check_live.HTTPSConnection")
    def test_no_redirects_no_cross_service_credentials(self, connection):
        client = connection.return_value
        client.getresponse.return_value.status = 302
        probe = live.PROBES["github"]
        self.assertEqual(live.fetch("github", probe.target, "never-send"), (302, None))
        client.request.assert_called_once()
        self.assertNotIn("Authorization", client.request.call_args.kwargs["headers"])
        client.close.assert_called_once()
        with self.assertRaises(ValueError):
            live.fetch("github", "https://example.org", None)
        with self.assertRaises(ValueError):
            live.fetch("stripe", live.PROBES["stripe"].target, "wrong-mode")
        connection.assert_called_once()

    def test_semantic_checks(self):
        self.assertTrue(live.verify("stripe", {"object": "country_spec", "id": "US", "default_currency": "usd"}))
        self.assertFalse(live.verify("stripe", {"object": "country_spec", "id": "GB", "default_currency": "gbp"}))
        self.assertFalse(live.verify("weather", {"geometry": {"type": "Point", "coordinates": [0, 0]}}))
        self.assertFalse(live.verify("cloudflare", {"success": True, "result": {"jdcloud_cidrs": []}}))
        self.assertFalse(live.verify("vercel", {"supportedLanguageCodes": {"ENG": "other"}}))
