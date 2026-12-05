"""Offline tests of dashboard requests, research receipts, and connector errors."""

import contextlib
import importlib.util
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
        raise AssertionError("Live provider requests forbidden in workflow tests")


sys.addaudithook(block_network)

from fastapi.testclient import TestClient
from chives_api.main import create_app
from chives_api.settings import Settings
from chives_api.worker import Worker
from research_contract import ResearchResultError, research_schema
import threshold_qual

RULES = """## Campaign
- Maximum score: 100
- Qualification threshold: 70
## Evaluation Scale
- strongly_supported: 1
- partially_supported: 0.5
- unknown: 0
- contradicted: 0
## Weighted Criteria
### A01: Expertise
- Weight: 60
- Mandatory: true
### B02: Capacity
- Weight: 40
- Mandatory: true
## Hard Disqualifiers
- No expertise
"""


def evaluation():
    return {
        "prospect_identity": {"name": "Example Person", "current_company": "Example Company",
                              "current_position": "Owner", "identity_verification_status": "verified",
                              "identity_evidence": []},
        "criteria_evaluations": [
            {"criterion_id": name, "status": status, "assessment": "Fixture assessment",
             "evidence": [{"fact": "Fixture fact", "source_url": "https://example.org/about"}]}
            for name, status in (("A01", "strongly_supported"), ("B02", "partially_supported"))
        ],
        "identified_disqualifiers": {"confirmed": [], "not_established": [], "unknown": []},
        "unresolved_information": ["Capacity remains unresolved"],
        "research_completion_status": "Completed with unresolved capacity",
    }


class Response:
    def __init__(self, content):
        self.content = content

    def model_dump_json(self, indent=2):
        return json.dumps({"status": "completed", "error": None, "output": [
            {"type": "message", "content": [{"type": "output_text", "text": json.dumps(self.content)}]}
        ]}, indent=indent)


class FrontendWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.folder = self.root / "Example"
        self.folder.mkdir()
        self.leads_path = self.folder / "leads.jsonl"
        self.leads_path.write_text(json.dumps({"id": "one", "name": "Example Person", "company": "Example Company", "qualification_status": "pending"}) + "\n")
        self.rules_path = self.folder / "qualification_logic.md"
        self.rules_path.write_text(RULES)
        (self.folder / "filter_config.py").write_text("FILTERS = {'person_titles[]': ['owner']}")
        (self.root / "universal_research_instructions.md").write_text("Research using public evidence.")
        self.settings = Settings(project_dir=self.root, campaign_root=self.root,
                                 state_dir=self.root / "state", admin_password="offline-test-password",
                                 allowed_origins=("https://dashboard.example.org",))
        env = patch.dict(os.environ, {"OPENAI_API_KEY": "offline-placeholder", "APOLLO_API_KEY": "offline-placeholder"})
        env.start()
        self.addCleanup(env.stop)
        self.client = self.enterContext(TestClient(create_app(self.settings, start_worker=False)))
        token = self.client.post("/api/v1/auth/login", json={"password": "offline-test-password"}).json()["access_token"]
        self.client.headers["Authorization"] = "Bearer " + token
        self.url = "/api/v1/campaigns/Example"
        self.config = {"client": Mock(), "campaign_dir": self.folder, "model": "offline-model",
                       "tools": [{"type": "web_search"}], "qualification_logic": RULES,
                       "universal_research_instructions": "Research using public evidence."}

    def post_job(self, action="research", **extra):
        return self.client.post(self.url + "/jobs", json={"action": action, "confirm_live": True, **extra},
                                headers={"Idempotency-Key": "offline-job"})

    def test_dashboard_job_researches_scores_and_refreshes_records(self):
        self.config["client"].responses.create.return_value = Response(evaluation())
        result = self.post_job(limit=1)
        self.assertEqual(result.status_code, 202)
        with patch.object(threshold_qual, "init_config", return_value=self.config):
            self.client.app.state.worker.run_once()
        job = self.client.get("/api/v1/jobs/" + result.json()["id"]).json()
        self.assertEqual(job["status"], "completed")
        self.assertEqual((job["completed"], job["total"]), (1, 1))
        lead = self.client.get(self.url + "/leads").json()["leads"][0]
        self.assertEqual(lead["qualification_score"], 80)
        self.assertEqual(lead["qualification_status"], "needs_review")
        request = self.config["client"].responses.create.call_args.kwargs
        fmt = request["text"]["format"]
        self.assertTrue(fmt["strict"])
        self.assertEqual(fmt["type"], "json_schema")
        self.assertEqual(fmt["schema"]["properties"]["criteria_evaluations"]["items"]["properties"]["criterion_id"]["enum"], ["A01", "B02"])
        self.assertEqual(len(list((self.folder / "research_results").glob("*.json"))), 1)

    def test_bad_response_is_saved_and_dashboard_explains_failure(self):
        malformed = evaluation()
        malformed["research_completion_status"] = {"status": "completed"}
        self.config["client"].responses.create.return_value = Response(malformed)
        identity = self.post_job(limit=1).json()["id"]
        with patch.object(threshold_qual, "init_config", return_value=self.config):
            self.client.app.state.worker.run_once()
        job = self.client.get("/api/v1/jobs/" + identity).json()
        self.assertEqual(job["status"], "failed")
        self.assertIn("research_completion_status", job["error"])
        self.assertIn("Saved response: research_results/", job["error"])
        self.assertIn("No automatic paid retry", job["error"])
        self.config["client"].responses.create.assert_called_once()
        self.assertEqual(self.client.get(self.url + "/leads").json()["leads"][0]["qualification_status"], "pending")

    def test_sdk_serializes_structured_web_research_without_network(self):
        import httpx
        from openai import OpenAI

        captured = []
        def respond(request):
            captured.append(json.loads(request.content))
            body = json.loads(Response(evaluation()).model_dump_json())
            body.update(id="resp_offline", object="response", created_at=0, model="offline-model")
            return httpx.Response(200, json=body)
        with OpenAI(api_key="offline-placeholder", max_retries=0,
                    http_client=httpx.Client(transport=httpx.MockTransport(respond))) as sdk:
            self.config["client"] = sdk
            lead = json.loads(self.leads_path.read_text())
            threshold_qual.research_lead(lead, self.config)
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0]["text"]["format"]["type"], "json_schema")
        self.assertEqual(captured[0]["tools"], [{"type": "web_search"}])
        self.assertEqual(json.loads(self.leads_path.read_text())["qualification_score"], 80)

    def test_missing_provider_keys_rejected_before_queue_or_requests(self):
        for action, key in (("source", "APOLLO_API_KEY"), ("research", "OPENAI_API_KEY")):
            with self.subTest(action=action), patch.dict(os.environ, {key: "  "}):
                result = self.post_job(action)
                self.assertEqual(result.status_code, 422)
                self.assertIn(key, result.json()["detail"])
                self.assertIn("No provider request", result.json()["detail"])
        self.assertEqual(self.client.get("/api/v1/jobs").json()["jobs"], [])

    def test_invalid_rules_and_lead_selection_rejected_before_paid_work(self):
        self.rules_path.write_text("# Incomplete rules")
        self.assertEqual(self.post_job().status_code, 422)
        self.rules_path.write_text(RULES)
        self.assertEqual(self.post_job(lead_id="missing").status_code, 422)
        self.assertEqual(self.client.get("/api/v1/jobs").json()["jobs"], [])

    def test_status_describes_missing_configuration_without_secrets(self):
        with patch.dict(os.environ, {"APOLLO_API_KEY": "  "}):
            result = self.client.get("/api/v1/server").json()
        self.assertFalse(result["providers_configured"]["apollo"])
        self.assertEqual(result["research_output_contract"], "chives_research_v1")
        self.assertEqual(result["configuration_issues"][0]["provider"], "apollo")
        self.assertNotIn("offline-placeholder", json.dumps(result))

    def test_production_origin_preflight_and_authentication(self):
        response = self.client.options("/api/v1/auth/login", headers={
            "Origin": "https://dashboard.example.org", "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type,idempotency-key"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Access-Control-Allow-Origin"], "https://dashboard.example.org")
        self.assertEqual(self.client.get("/api/v1/campaigns", headers={"Authorization": "Bearer invalid"}).status_code, 401)

    def test_validation_error_redacts_credentials(self):
        store = Mock()
        store.claim.return_value = {"id": "fixture", "action": "research"}
        worker = Worker(store, self.settings)
        with patch.object(worker, "execute", side_effect=ResearchResultError("bad offline-placeholder", "research_results/fixture.json")):
            worker.run_once()
        self.assertNotIn("offline-placeholder", store.finish.call_args.kwargs["error"])

    def test_schema_requires_canonical_fields_and_disallows_extra_keys(self):
        schema = research_schema({"DifferentId": {}})
        def check(node):
            if isinstance(node, dict):
                if node.get("type") == "object":
                    self.assertEqual(set(node["required"]), set(node["properties"]))
                    self.assertIs(node["additionalProperties"], False)
                for child in node.values():
                    check(child)
            elif isinstance(node, list):
                for child in node:
                    check(child)
        check(schema)
        self.assertIn("criteria_evaluations", schema["required"])
        self.assertEqual(schema["properties"]["research_completion_status"]["type"], "string")

    def test_connector_forwards_configuration_errors_without_live_network(self):
        spec = importlib.util.spec_from_file_location("connector_test", PROJECT / "connectors/chives_python_connector.py")
        connector = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(connector)
        response = Mock(status=422)
        response.getheader.return_value = "application/json"
        response.read.return_value = json.dumps({"detail": "APOLLO_API_KEY is missing"}).encode()
        connection = Mock()
        connection.getresponse.return_value = response
        with patch.object(connector.http.client, "HTTPConnection", return_value=connection):
            status, body = connector.local("POST", "/api/v1/campaigns/Example/jobs", {})
        self.assertEqual(status, 422)
        self.assertIn("APOLLO_API_KEY", body["detail"])
        connection.close.assert_called_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
