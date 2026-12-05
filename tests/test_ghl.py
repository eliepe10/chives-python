import json
import os
import socket
import unittest
from unittest.mock import patch, Mock
from chives_api import ghl
import test_frontend_workflow as workflow


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"GHL_API_TOKEN": "fake-secret", "GHL_LOCATION_ID": "fixture",
                                                 "GHL_WORKFLOW_ID": "promo"}))
        self.conn = self.enterContext(patch.object(ghl, "HTTPSConnection")).return_value

    def replies(self, *data):
        self.conn.getresponse.side_effect = [Mock(status=200, read=Mock(return_value=json.dumps(x).encode()))
                                             for x in data]

    def test_only_read_operations_and_no_personal_data(self):
        self.replies({"workflows": [{"id": "promo", "locationId": "fixture"}]},
                     {"contacts": [{"email": "private@example.org"}]},
                     {"sourceId": "promo", "source": "workflow-campaigns", "locationId": "fixture", "stats": {"sent": 0}})
        result = ghl.check()
        self.assertTrue(result["ok"])
        self.assertNotIn("private", str(result))
        self.assertNotIn("fake-secret", str(result))
        calls = self.conn.request.call_args_list
        self.assertEqual([c.args[:2] for c in calls], [
            ("GET", "/workflows?locationId=fixture"), ("POST", "/contacts/search"),
            ("GET", "/emails/locations/fixture/campaigns/stats/workflow-campaigns/promo")])
        self.assertEqual(json.loads(calls[1].args[2])["pageLimit"], 1)
        for call, version in zip(calls, ("2021-07-28", "2021-07-28", "v3")):
            headers = call.kwargs.get("headers") or call.args[3]
            self.assertEqual(headers["Version"], version)

    def test_stats_unauthorized_preserves_read_checks_and_blocks_success(self):
        self.conn.getresponse.side_effect = [
            Mock(status=200, read=Mock(return_value=b'{"workflows":[{"id":"promo"}]}')),
            Mock(status=200, read=Mock(return_value=b'{"contacts":[]}')),
            Mock(status=401),
        ]
        self.assertEqual(ghl.check(), {"workflows": "ok", "contacts": "ok", "workflow_count": 1,
                                      "statistics": "http_401", "ok": False})
        self.assertEqual(self.conn.request.call_count, 3)

    def test_workflow_404_retries_once_with_trailing_slash(self):
        self.conn.getresponse.side_effect = [Mock(status=404), Mock(status=200, read=Mock(
            return_value=b'{"workflows":[]}')), Mock(status=200, read=Mock(return_value=b'{"contacts":[]}'))]
        result = ghl.check()
        self.assertEqual(result["workflows"], "ok")
        self.assertEqual(result["contacts"], "ok")
        self.assertEqual(self.conn.request.call_args_list[1].args[:2], ("GET", "/workflows/?locationId=fixture"))

    def test_repeated_not_found_stops(self):
        self.conn.getresponse.return_value = Mock(status=404)
        result = ghl.check()
        self.assertEqual(result["workflows"], "http_404")
        self.assertEqual(result["contacts"], "not_checked")
        self.assertFalse(result["ok"])
        self.assertEqual(self.conn.request.call_count, 2)

    def test_missing_token_or_invalid_id_never_connects(self):
        for key, value in [("GHL_API_TOKEN", ""), ("GHL_LOCATION_ID", "../"), ("GHL_WORKFLOW_ID", "?")]:
            with patch.dict(os.environ, {key: value}):
                self.assertFalse(ghl.check()["ok"])
        self.conn.request.assert_not_called()

    def test_http_failure_does_not_follow_redirect_or_leak(self):
        for status in (302, 401, 403, 429, 500):
            self.conn.getresponse.return_value = Mock(status=status)
            self.assertEqual(ghl.check()["workflows"], f"http_{status}")
        self.assertEqual(self.conn.request.call_count, 5)

    def test_failed_dns_is_not_success(self):
        self.conn.request.side_effect = socket.gaierror("fake-secret")
        self.assertEqual(ghl.check()["workflows"], "dns_failure")

    def test_foreign_location_is_rejected(self):
        self.replies({"workflows": [{"id": "promo", "locationId": "foreign"}]})
        self.assertFalse(ghl.check()["ok"])
        self.assertEqual(self.conn.request.call_count, 1)

    def test_no_stats_for_unknown_workflow(self):
        self.replies({"workflows": []}, {"contacts": []})
        self.assertEqual(ghl.check()["statistics"], "workflow_not_found")
        self.assertEqual(self.conn.request.call_count, 2)

    def test_missing_or_mismatched_stats_rejected(self):
        self.replies({"workflows": [{"id": "promo"}]}, {"contacts": []}, {"stats": {"sent": 2}})
        self.assertEqual(ghl.check()["statistics"], "invalid_response")


class RouteTests(unittest.TestCase):
    setUp = workflow.FrontendWorkflowTests.setUp

    def test_session_and_campaign_boundary(self):
        url = f"/api/v1/campaigns/{ghl.CAMPAIGN}/ghl/status"
        (self.root / ghl.CAMPAIGN).mkdir()
        with patch.object(ghl, "check", return_value={"ok": False}) as check:
            self.assertEqual(self.client.get(self.url + "/ghl/status").status_code, 404)
            self.assertEqual(self.client.get(url, headers={"Authorization": ""}).status_code, 401)
            check.assert_not_called()
            r = self.client.get(url)
            self.assertEqual(r.headers["cache-control"], "no-store")
            self.assertEqual(r.json(), {"ok": False})
            check.assert_called_once()
