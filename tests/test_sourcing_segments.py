"""Offline regression checks for real campaign filters and segment selection."""

import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))


def block_network(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
        raise AssertionError("Network access forbidden in sourcing tests")


sys.addaudithook(block_network)

import campaigns
import source_leads


class SegmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.folder = self.root / "Example"
        self.folder.mkdir()
        self.config = self.folder / "filter_config.py"
        self.segments = {
            "owners": {"person_titles[]": ["owner"], "revenue_range[min]": 100000},
            "experts": {"person_titles[]": ["engineer"]},
        }
        self.config.write_text("SEARCH_FILTERS = " + repr(self.segments))
        self.path = self.folder / "leads.jsonl"
        self.path.write_text('{"id":"existing","qualification_status":"qualified"}\n')
        self.original = self.path.read_bytes()
        for item in (
            patch.dict(os.environ, {"APOLLO_API_KEY": "offline-placeholder"}),
            patch.object(campaigns, "PROJECT_DIR", self.root),
            patch.object(source_leads, "search_apollo", side_effect=AssertionError("Unexpected Apollo search")),
            patch.object(source_leads, "HTTPSConnection", side_effect=AssertionError("Unexpected connection")),
        ):
            item.start()
            self.addCleanup(item.stop)

    def run_cli(self, *args):
        with patch.object(sys, "argv", ["source_leads.py", "--campaign", str(self.folder), *args]), contextlib.redirect_stdout(io.StringIO()) as output:
            source_leads.main()
        return output.getvalue()

    def test_real_campaign_has_fourteen_independent_searches(self):
        actual = PROJECT / "Write_your_book_config"
        segments = campaigns.load_filter_segments(actual)
        self.assertEqual(len(segments), 14)
        self.assertIn("revenue_range[min]", segments["agriculture"])
        self.assertNotIn("revenue_range[min]", segments["owner_discovery"])
        self.assertIn("farmer", segments["agriculture"]["person_titles[]"])
        for name, expected in segments.items():
            with self.subTest(segment=name):
                self.assertEqual(campaigns.load_filters(actual, name), expected)

    def test_real_campaign_default_and_every_selected_preview_preserve_leads(self):
        self.folder = PROJECT / "Write_your_book_config"
        path = self.folder / "leads.jsonl"
        before = path.read_bytes() if path.exists() else None
        output = self.run_cli("--per-page", "5")
        self.assertIn("Preview only. No request sent.", output)
        self.assertEqual(output.count('Search segment: '), 14)
        for name in campaigns.load_filter_segments(self.folder):
            with self.subTest(segment=name):
                selected = self.run_cli("--segment", name, "--per-page", "5")
                self.assertEqual(selected.count('Search segment: '), 1)
                self.assertIn(f'Search segment: {name}', selected)
        self.assertEqual(path.read_bytes() if path.exists() else None, before)

    def test_legacy_filter_campaign_still_works_without_segment(self):
        self.config.write_text("FILTERS = {'person_titles[]': ['owner']}")
        self.assertEqual(campaigns.load_filters(self.folder), {"person_titles[]": ["owner"]})
        self.assertIn("Preview only", self.run_cli("--per-page", "5"))
        with patch.object(source_leads, "search_apollo", return_value=[]) as search:
            self.run_cli("--live")
        search.assert_called_once_with({"person_titles[]": ["owner"]}, per_page=10)

    def test_single_named_segment_can_be_selected_automatically(self):
        self.config.write_text("SEARCH_FILTERS = {'only': {'key': ['value']}}")
        self.assertEqual(campaigns.load_filters(self.folder), {"key": ["value"]})

    def test_malformed_config_fails_with_actionable_error(self):
        cases = [
            ("BASE_FILTERS = {}", "Define SEARCH_FILTERS or a FILTERS dictionary"),
            ("SEARCH_FILTERS = {}", "nonempty dictionary"),
            ("SEARCH_FILTERS = {'': {}}", "nonempty string names"),
            ("SEARCH_FILTERS = {'bad': []}", "dictionary with string keys"),
            ("SEARCH_FILTERS = {'bad': {1: 'value'}}", "dictionary with string keys"),
            ("FILTERS = []", "dictionary with string keys"),
            ("SEARCH_FILTERS = {", "Could not load filter configuration"),
        ]
        for contents, message in cases:
            with self.subTest(contents=contents):
                self.config.write_text(contents)
                with self.assertRaisesRegex(ValueError, message):
                    campaigns.load_filter_segments(self.folder)

    def test_search_filters_take_precedence_and_selection_cannot_mutate_them(self):
        self.config.write_text(self.config.read_text() + "\nFILTERS = {'wrong': 'old'}")
        segments = campaigns.load_filter_segments(self.folder)
        selected = campaigns.select_filters(segments, "owners")
        selected["person_titles[]"].append("changed")
        self.assertEqual(segments, self.segments)
        self.assertEqual(campaigns.load_filters(self.folder, "owners"), self.segments["owners"])

    def test_listing_does_not_source_or_write_even_with_live_flag(self):
        output = self.run_cli("--list-segments", "--live")
        self.assertIn("Available search segment: owners", output)
        self.assertIn("Available search segment: experts", output)
        self.assertEqual(self.path.read_bytes(), self.original)
        source_leads.search_apollo.assert_not_called()

    def test_selected_preview_does_not_combine_filters_or_write(self):
        output = self.run_cli("--segment", "experts", "--per-page", "5")
        self.assertIn(json.dumps(self.segments["experts"]), output)
        self.assertNotIn("revenue_range", output)
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_missing_or_unknown_live_selection_never_sends_request(self):
        for args, message in [
            (("--live",), "Choose a search segment"),
            (("--live", "--segment", "missing"), "Unknown search segment"),
            (("--segment", "missing"), "Unknown search segment"),
        ]:
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, message):
                self.run_cli(*args)
        source_leads.search_apollo.assert_not_called()
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_simulated_live_search_sends_only_selected_filters_and_merges(self):
        with patch.object(source_leads, "search_apollo", return_value=[{"id": "new"}]) as search:
            self.run_cli("--live", "--segment", "experts", "--per-page", "5")
        search.assert_called_once_with(self.segments["experts"], per_page=5)
        saved = [json.loads(line) for line in self.path.read_text().splitlines()]
        self.assertEqual([lead["id"] for lead in saved], ["existing", "new"])
        self.assertEqual(saved[0]["qualification_status"], "qualified")

    def test_draft_api_lists_filters_and_validates_selection_before_enqueue(self):
        from fastapi.testclient import TestClient
        from chives_api.main import create_app
        from chives_api.settings import Settings

        settings = Settings(project_dir=self.root, campaign_root=self.root,
                            state_dir=self.root / "state", admin_password="offline-test-password")
        with TestClient(create_app(settings, start_worker=False)) as client:
            token = client.post("/api/v1/auth/login", json={"password": "offline-test-password"}).json()["access_token"]
            client.headers["Authorization"] = f"Bearer {token}"
            url = "/api/v1/campaigns/Example"
            self.assertEqual(client.get(url + "/filters").json()["segments"], self.segments)
            self.assertEqual(client.get(url + "/filters?segment=experts").json()["filters"], self.segments["experts"])
            self.assertEqual(client.get(url + "/filters?segment=missing").status_code, 422)
            for segment in (None, "missing"):
                response = client.post(url + "/jobs", json={"action": "source", "confirm_live": True, "segment": segment}, headers={"Idempotency-Key": str(segment)})
                self.assertEqual(response.status_code, 422)
            self.assertEqual(client.get("/api/v1/jobs").json()["jobs"], [])
            response = client.post(url + "/jobs", json={"action": "source", "confirm_live": True, "segment": "experts"}, headers={"Idempotency-Key": "valid"})
            self.assertEqual(response.status_code, 202)
            self.assertEqual(client.app.state.store.claim()["payload"]["segment"], "experts")
        source_leads.search_apollo.assert_not_called()
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_draft_worker_passes_selected_segment_to_simulated_search(self):
        from chives_api.settings import Settings
        from chives_api.worker import Worker

        worker = Worker(Mock(), Settings(campaign_root=self.root))
        job = {"campaign": "Example", "action": "source",
               "payload": {"confirm_live": True, "segment": "experts", "per_page": 5}}
        with patch.object(source_leads, "search_apollo", return_value=[]) as search:
            worker.execute(job)
        search.assert_called_once_with(self.segments["experts"], per_page=5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
