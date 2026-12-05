"""Offline integration tests for automatic, operator-controlled email lookup."""

from copy import deepcopy
import io
import importlib.util
import json
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import test_frontend_workflow as workflow
from test_frontend_workflow import Response, evaluation
from chives_api.storage import Store
from email_delivery import EmailBudget, ensure_work_email, enrich_saved_qualified
import email_delivery
import source_leads
import threshold_qual


def person():
    return {"id": "1234567890abcdef12345678", "name": "Example Person",
            "first_name": "Example", "last_name": "Person", "match_confidence": "high",
            "email": "person@example.org", "email_status": "verified", "email_from_customer": False,
            "email_domain_catchall": False,
            "organization": {"id": "abcdef1234567890abcdef12", "name": "Example Company", "primary_domain": "example.org"}}


class EmailDeliveryTests(unittest.TestCase):
    setUp = workflow.FrontendWorkflowTests.setUp
    post_job = workflow.FrontendWorkflowTests.post_job

    def qualified(self, **extra):
        row = json.loads(self.leads_path.read_text())
        row.update(qualification_status="qualified", qualification={"research": evaluation()}, **extra)
        self.leads_path.write_text(json.dumps(row) + "\n")
        return row

    def fake_apollo(self, value, status=200):
        response = io.BytesIO(json.dumps({"person": value}).encode())
        response.status = status
        response.getheader = Mock(return_value=None)
        connection = Mock()
        connection.getresponse.return_value = response
        context = patch.object(source_leads, "HTTPSConnection", return_value=connection)
        self.enterContext(context)
        self.enterContext(patch.dict(os.environ, {"APOLLO_ENRICHMENT_API_KEY": ""}))
        return connection

    def test_dashboard_research_automatically_gets_and_saves_verified_email(self):
        content = evaluation()
        for item in content["criteria_evaluations"]:
            item["status"] = "strongly_supported"
        self.config["client"].responses.create.return_value = Response(content)
        connection = self.fake_apollo(person())
        identity = self.post_job(limit=1).json()["id"]
        with patch.object(threshold_qual, "init_config", return_value=self.config):
            self.client.app.state.worker.run_once()
        job = self.client.get("/api/v1/jobs/" + identity).json()
        lead = self.client.get(self.url + "/leads").json()["leads"][0]
        self.assertEqual(job["status"], "completed")
        self.assertEqual(lead["qualification_status"], "qualified")
        self.assertEqual(lead["email"], "person@example.org")
        self.assertEqual(lead["email_status"], "verified")
        self.assertEqual(lead["email_enrichment"]["status"], "verified")
        self.assertEqual(lead["id"], "one")
        self.assertTrue((self.folder / lead["email_enrichment"]["response_file"]).is_file())
        query = parse_qs(urlsplit(connection.request.call_args.args[1]).query)
        self.assertEqual(query["name"], ["Example Person"])
        self.assertEqual(query["organization_name"], ["Example Company"])
        for flag in ("reveal_personal_emails", "reveal_phone_number", "run_waterfall_email", "run_waterfall_phone"):
            self.assertEqual(query[flag], ["false"])
        self.assertEqual(connection.request.call_args.kwargs["headers"]["X-Api-Key"], "offline-placeholder")
        connection.request.assert_called_once()

    def test_dashboard_limit_is_persisted_and_has_no_fixed_five_default(self):
        with patch.dict(os.environ, {"CHIVES_EMAIL_MAX_LOOKUPS_PER_JOB": ""}):
            self.assertIsNone(self.client.get(self.url + "/email-settings").json()["max_lookups_per_job"])
        for limit in (0, 2, 500, None):
            result = self.client.post(self.url + "/email-settings", json={"max_lookups_per_job": limit})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["max_lookups_per_job"], limit)
            reopened = Store(self.settings.state_dir / "api.sqlite")
            self.assertEqual(reopened.email_settings("Example")["max_lookups_per_job"], limit)

    def test_invalid_dashboard_values_and_unauthorized_settings_are_rejected(self):
        for value in (-1, 1.5, True, "5"):
            result = self.client.post(self.url + "/email-settings", json={"max_lookups_per_job": value})
            self.assertEqual(result.status_code, 422)
        result = self.client.post(self.url + "/email-settings", json={"max_lookups_per_job": 1}, headers={"Authorization": "Bearer invalid"})
        self.assertEqual(result.status_code, 401)

    def test_job_uses_saved_limit_snapshot_and_optional_override(self):
        self.client.post(self.url + "/email-settings", json={"max_lookups_per_job": 7})
        result = self.post_job(limit=1)
        self.assertEqual(result.status_code, 202)
        self.client.post(self.url + "/email-settings", json={"max_lookups_per_job": 9})
        job = self.client.app.state.store.claim()
        self.assertEqual(job["payload"]["email_lookup_limit"], 7)
        self.client.app.state.store.finish(job["id"], "completed")
        result = self.client.post(self.url + "/jobs", json={"action": "research", "confirm_live": True, "email_lookup_limit": None}, headers={"Idempotency-Key": "second-job"})
        self.assertEqual(result.status_code, 202)
        self.assertIsNone(self.client.app.state.store.claim()["payload"]["email_lookup_limit"])

    def test_paired_connector_controls_settings_and_enrichment_job_end_to_end(self):
        spec = importlib.util.spec_from_file_location("email_connector_test", Path(__file__).resolve().parents[1] / "connectors/chives_python_connector.py")
        connector = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(connector)
        token = self.client.headers["Authorization"].removeprefix("Bearer ")
        def local(method, path, body=None, headers=None):
            response = self.client.request(method, path, json=body, headers=headers)
            return response.status_code, response.json()
        common = {"token": token, "campaign": "Example"}
        with patch.object(connector, "local", side_effect=local):
            status, saved = connector.execute({"op": "save-email-settings", **common, "settings": {"max_lookups_per_job": 100}})
            self.assertEqual(status, 200)
            self.assertEqual(saved["max_lookups_per_job"], 100)
            self.assertEqual(connector.execute({"op": "email-settings", **common})[1]["max_lookups_per_job"], 100)
            status, job = connector.execute({"op": "start", **common, "key": "offline-key-123456789",
                                             "job": {"action": "enrich", "limit": 500, "confirm_live": True}})
            self.assertEqual(status, 202)
            claimed = self.client.app.state.store.claim()
            self.assertEqual(claimed["payload"]["limit"], 500)
            self.assertEqual(claimed["payload"]["email_lookup_limit"], 100)
            self.assertEqual(connector.execute({"op": "save-email-settings", **common,
                                               "settings": {"max_lookups_per_job": True}})[0], 400)

    def test_existing_qualified_lead_gets_email_without_repeating_research(self):
        self.qualified()
        self.fake_apollo(person())
        self.post_job(limit=1)
        with patch.object(threshold_qual, "init_config", side_effect=AssertionError("Research must not repeat")):
            self.client.app.state.worker.run_once()
        self.assertEqual(json.loads(self.leads_path.read_text())["email_status"], "verified")

    def test_verified_email_receipt_is_reused_without_paying_twice(self):
        row = self.qualified()
        connection = self.fake_apollo(person())
        first = ensure_work_email(self.folder, row, EmailBudget())
        second = ensure_work_email(self.folder, row, EmailBudget())
        self.assertEqual(first["status"], "verified")
        self.assertEqual(second["status"], "verified")
        self.assertEqual(json.loads(self.leads_path.read_text())["email_status"], "verified")
        connection.request.assert_called_once()

    def test_forged_or_missing_verification_receipt_cannot_mark_email_verified(self):
        row = self.qualified(email="old@example.org", email_status="verified",
                             email_enrichment={"status": "verified", "attempts": 1, "response_file": "missing.json"})
        with patch.object(source_leads, "enrich_person") as lookup:
            result = ensure_work_email(self.folder, row, EmailBudget())
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(json.loads(self.leads_path.read_text())["email_status"], "unverified")
        lookup.assert_not_called()

    def test_nonqualified_lead_never_uses_enrichment_credits(self):
        row = json.loads(self.leads_path.read_text())
        with patch.object(source_leads, "enrich_person") as lookup:
            self.assertEqual(ensure_work_email(self.folder, row, EmailBudget())["status"], "not_qualified")
        lookup.assert_not_called()

    def test_no_email_response_stays_private_and_is_not_repeated(self):
        row = self.qualified()
        connection = self.fake_apollo(None)
        first = ensure_work_email(self.folder, row, EmailBudget())
        second = ensure_work_email(self.folder, row, EmailBudget())
        self.assertEqual(first["status"], "unavailable")
        self.assertEqual(second["attempts"], 1)
        self.assertFalse(json.loads(self.leads_path.read_text()).get("email"))
        connection.request.assert_called_once()

    def test_stale_imported_verification_cannot_pass_after_failed_lookup(self):
        row = self.qualified(email="old@example.org", email_status="verified",
                             contact={"email": "old@example.org", "email_status": "verified",
                                      "contact_emails": [{"email": "old@example.org", "email_status": "verified"}]})
        self.fake_apollo(None)
        ensure_work_email(self.folder, row, EmailBudget())
        saved = json.loads(self.leads_path.read_text())
        self.assertEqual(saved["email_status"], "unverified")
        self.assertEqual(saved["contact"]["email_status"], "unverified")
        self.assertEqual(saved["contact"]["contact_emails"][0]["email_status"], "unverified")
        self.assertEqual(saved["_email_previous_status"], "verified")

    def test_timeout_persists_attempt_and_cannot_repeat_after_restart(self):
        row = self.qualified()
        with patch.object(source_leads, "enrich_person", side_effect=TimeoutError) as lookup:
            first = ensure_work_email(self.folder, row, EmailBudget())
            ensure_work_email(self.folder, row, EmailBudget())
        self.assertEqual(first["status"], "needs_review")
        lookup.assert_called_once()

    def test_save_failure_prevents_the_paid_request(self):
        row = self.qualified()
        with patch.object(email_delivery, "save_leads", side_effect=OSError), patch.object(source_leads, "enrich_person") as lookup:
            with self.assertRaises(OSError):
                ensure_work_email(self.folder, row, EmailBudget())
        lookup.assert_not_called()

    def test_disabled_lookup_never_calls_apollo(self):
        row = self.qualified()
        with patch.object(source_leads, "enrich_person") as lookup:
            self.assertEqual(ensure_work_email(self.folder, row, EmailBudget(0))["status"], "pending")
        lookup.assert_not_called()

    def test_email_validation_rejects_unsafe_or_unverified_addresses(self):
        for changes in (
            {"email_status": "unverified"}, {"email": "info@example.org"},
            {"email": "person@gmail.com"}, {"email_domain_catchall": True},
            {"email_from_customer": True}, {"email_unsubscribed": True},
            {"match_confidence": "low"}, {"email": None},
        ):
            with self.subTest(changes=changes):
                self.assertIsNone(source_leads.verified_work_person({**person(), **changes}))

    def test_wrong_person_or_company_never_gets_saved_as_verified(self):
        row = self.qualified()
        self.fake_apollo({**person(), "name": "Wrong Person"})
        self.assertEqual(ensure_work_email(self.folder, row, EmailBudget())["status"], "needs_review")
        self.assertFalse(json.loads(self.leads_path.read_text()).get("email"))
        with self.assertRaises(ValueError):
            source_leads.verified_work_person(person(), organization_name="Different Employer")
        with self.assertRaises(ValueError):
            source_leads.verified_work_person(person(), person_id="abcdefabcdefabcdefabcdef")

    def test_verified_catchall_requires_explicit_allow_high_match_and_reveal(self):
        valid = {**person(), "email_domain_catchall": True,
                 "email_domain_catchall_verdict": "allow", "revealed_for_current_team": True}
        self.assertIsNotNone(source_leads.verified_work_person(valid))
        for change in ({"email_domain_catchall_verdict": None}, {"email_domain_catchall_verdict": "block"},
                       {"match_confidence": "medium"}, {"revealed_for_current_team": False},
                       {"revealed_for_current_team": None}, {"email_status": "unverified"},
                       {"extrapolated_email_confidence": 0.9}, {"email_from_customer": True},
                       {"email_unsubscribed": True}, {"email": "info@example.org"},
                       {"personal_emails": ["person@example.org"]}):
            with self.subTest(change=change):
                self.assertIsNone(source_leads.verified_work_person({**valid, **change}))

    def test_missing_domain_can_use_matching_saved_employer_but_never_email_domain(self):
        value = {**person(), "organization": {"name": "Example Company"}}
        self.assertIsNone(source_leads.verified_work_person(value))
        org = {"name": "Example Company", "primary_domain": "example.org"}
        checked = source_leads.verified_work_person(value, employer_organization=org)
        self.assertEqual(checked["organization"]["primary_domain"], "example.org")
        for change in ({"name": "Other Company"}, {"primary_domain": "other.org"}):
            self.assertIsNone(source_leads.verified_work_person(value, employer_organization={**org, **change}))

    def test_held_paid_receipt_revalidates_offline_and_preserves_provider_flags(self):
        row = self.qualified(organization={"name": "Example Company", "primary_domain": "example.org"})
        value = {**person(), "email_domain_catchall": True, "email_domain_catchall_verdict": "allow",
                 "revealed_for_current_team": True, "organization": {"name": "Example Company"}}
        folder = self.folder / "research_results"
        folder.mkdir(exist_ok=True)
        receipt = folder / "email_saved.json"
        receipt.write_text(json.dumps({"person": value}))
        original = receipt.read_bytes()
        row["email_enrichment"] = {"status": "unavailable", "attempts": 1,
                                   "response_file": "research_results/email_saved.json"}
        self.leads_path.write_text(json.dumps(row) + "\n")
        budget = EmailBudget(0)
        with patch.object(source_leads, "enrich_person", side_effect=AssertionError("No paid retry")):
            result = ensure_work_email(self.folder, row, budget)
            self.assertEqual(ensure_work_email(self.folder, row, budget)["status"], "verified")
        self.assertEqual(result["status"], "verified")
        self.assertEqual(budget.used, 0)
        self.assertEqual(receipt.read_bytes(), original)
        saved = json.loads(self.leads_path.read_text())
        self.assertIs(saved["email_domain_catchall"], True)
        self.assertEqual(saved["email_domain_catchall_verdict"], "allow")
        self.assertEqual(saved["match_confidence"], "high")

    def test_permission_failure_blocks_further_requests_in_job(self):
        row = self.qualified()
        connection = self.fake_apollo(None, status=403)
        budget = EmailBudget()
        result = ensure_work_email(self.folder, row, budget)
        self.assertEqual(result["status"], "blocked")
        self.assertIn("People Enrichment", result["message"])
        self.assertTrue(budget.blocked)
        connection.request.assert_called_once()

    def test_saved_limit_controls_actual_attempts_and_next_job_can_continue(self):
        row = self.qualified()
        rows = [{**deepcopy(row), "id": str(i)} for i in range(3)]
        self.leads_path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        with patch.object(source_leads, "enrich_person", return_value=None) as lookup:
            first = enrich_saved_qualified(self.folder, EmailBudget(2), max_records=3)
            second = enrich_saved_qualified(self.folder, EmailBudget(), max_records=3)
        self.assertEqual(len(first), 2)
        self.assertEqual(len(second), 1)
        self.assertEqual(lookup.call_count, 3)

    def test_email_only_dashboard_job_uses_no_model_requests(self):
        self.qualified()
        self.fake_apollo(person())
        result = self.post_job(action="enrich", limit=500)
        self.assertEqual(result.status_code, 202)
        with patch.object(threshold_qual, "init_config", side_effect=AssertionError("No model research")):
            self.client.app.state.worker.run_once()
        job = self.client.get("/api/v1/jobs/" + result.json()["id"]).json()
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["result"]["lookups_attempted"], 1)

    def test_missing_key_is_actionable_and_makes_no_request(self):
        row = self.qualified()
        with patch.dict(os.environ, {"APOLLO_API_KEY": "", "APOLLO_ENRICHMENT_API_KEY": ""}), patch.object(source_leads, "enrich_person") as lookup:
            self.assertEqual(ensure_work_email(self.folder, row, EmailBudget())["status"], "blocked")
        lookup.assert_not_called()

    def test_source_discovery_with_masked_name_can_confirm_email_by_apollo_id(self):
        row = {"id": person()["id"], "first_name": "Example", "last_name_obfuscated": "P***",
               "organization": {"name": "Example Company"}, "qualification_status": "pending"}
        self.leads_path.write_text(json.dumps(row) + "\n")
        content = evaluation()
        for item in content["criteria_evaluations"]:
            item["status"] = "strongly_supported"
        self.config["client"].responses.create.return_value = Response(content)
        connection = self.fake_apollo(person())
        self.post_job(limit=1)
        with patch.object(threshold_qual, "init_config", return_value=self.config):
            self.client.app.state.worker.run_once()
        saved = json.loads(self.leads_path.read_text())
        self.assertEqual(saved["name"], "Example Person")
        self.assertEqual(saved["email_enrichment"]["status"], "verified")
        self.assertEqual(parse_qs(urlsplit(connection.request.call_args.args[1]).query)["id"], [person()["id"]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
