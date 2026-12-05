"""Offline dashboard -> paired connector -> worker -> original-host-record tests."""

from copy import deepcopy
import json
import io
import os
from pathlib import Path
from unittest.mock import patch
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit
import unittest

import test_frontend_workflow as workflow
from chives_api.email_backlog import CAMPAIGN, provider_projection
from connectors import chives_python_connector as device
import source_leads
import threshold_qual
from outreach_fixtures import ticket

FETCH_ENRICHMENT = source_leads.fetch_enrichment


def candidate(number=0):
    return {"id": f"host-{number}", "token": f"reservation-{number}",
            "name": f"Fixture Person {number}", "company": f"Fixture Studio {number}",
            "apollo": f"{number:024x}", "employerWebsite": f"https://fixture{number}.example.org"}


def provider(value):
    return {"id": value["apollo"], "name": value["name"], "email": f"person{value['id']}@example.org",
            "email_status": "verified", "match_confidence": "high", "revealed_for_current_team": True,
            "organization": {"name": value["company"], "primary_domain": "example.org"}}


class EmailBacklogTests(unittest.TestCase):
    setUp = workflow.FrontendWorkflowTests.setUp

    def prepare(self, count=2):
        self.campaign = self.root / CAMPAIGN
        self.campaign.mkdir()
        policy = Path(__file__).resolve().parents[1] / CAMPAIGN / "sean_qualification_logic.md"
        (self.campaign / "sean_qualification_logic.md").write_text(policy.read_text())
        self.roster = self.campaign / "leads.jsonl"
        self.roster.write_text('{"id":"untouched","qualification_status":"pending"}\n')
        self.original_roster = self.roster.read_bytes()
        self.candidates = [ticket(self.campaign, candidate(n)) for n in range(count)]
        self.calls, self.paid, self.completions = [], [], []
        self.active = {}
        self.counts = {}
        self.acknowledged = {}
        self.company_owners = {}
        key = self.root / "paired.key"
        key.write_text("offline-device-key")
        self.enterContext(patch.object(device, "KEY", key))
        self.enterContext(patch.object(device, "host", side_effect=self.host))
        self.fetch = self.enterContext(patch.object(source_leads, "fetch_enrichment", side_effect=self.lookup))
        self.enterContext(patch.object(source_leads, "search_apollo", side_effect=AssertionError("No discovery")))
        self.enterContext(patch.object(threshold_qual, "init_config", side_effect=AssertionError("No model research")))
        self.enterContext(patch.object(threshold_qual, "research_lead", side_effect=AssertionError("No model research")))
        return self

    def host(self, operation, key, body):
        self.assertEqual(key, "offline-device-key")
        self.calls.append((operation, deepcopy(body)))
        if operation == 'outreach-claim':
            aliases=set(body['company_aliases'])
            previous=next((owner for known,owner in self.company_owners.values() if aliases&known),None)
            granted=previous is None or previous==body['owner']
            if granted:self.company_owners[body['owner']]=(aliases,body['owner'])
            return 200,dict(campaign=body['campaign'],owner=body['owner'],granted=granted,
                            primary_contact_id=body['contact']['id'],company_key=body['contact']['campaign_company_key'],attempt_id=body['attempt_id'])
        job = body["job_id"]
        if operation == "email-open":
            return 200, {**body, "state": "open"}
        if operation == "email-next":
            value = self.active.get(job)
            if value is None and self.candidates:
                value = self.candidates.pop(0)
                self.active[job] = value
            return 200, {"job_id": job, "state": "open" if value else "completed", "candidate": value}
        if operation == "email-complete":
            stamp = (job, body["id"], body["token"])
            if stamp in self.acknowledged:
                old_body, ack = self.acknowledged[stamp]
                self.assertEqual(old_body, body)
                return 200, ack
            self.completions.append(deepcopy(body))
            self.active.pop(job, None)
            outcome = body["outcome"]
            if outcome == "verified" and body["person"].get("email_status") != "verified":
                outcome = "unavailable"  # The host independently validates provider flags.
            self.counts[job] = self.counts.get(job, 0) + int(outcome == "verified")
            ack = {"job_id": job, "id": body["id"], "token": body["token"], "outcome": outcome,
                   "visible_to_sean": self.counts[job]}
            self.acknowledged[stamp] = deepcopy(body), ack
            return 200, ack
        if operation == "email-status":
            return 200, {"job_id": job, "state": "completed", "visible_to_sean": self.counts.get(job, 0)}
        raise AssertionError(operation)

    def lookup(self, person_id, *, name, organization_name, receipt_path, authorization=None):
        value = {"apollo": person_id, "name": name, "company": organization_name,
                 "id": str(len(self.paid))}
        self.paid.append(value)
        result = {"person": provider(value)}
        receipt_path.write_text(json.dumps(result))
        return result

    def start(self, *, key="backlog-offline-first", **settings):
        return self.client.post(f"/api/v1/campaigns/{CAMPAIGN}/jobs",
                                json={"action": "enrich_backlog", "limit": 2, "confirm_live": True, **settings},
                                headers={"Idempotency-Key": key})

    def run_job(self, **settings):
        reply = self.start(**settings)
        self.assertEqual(reply.status_code, 202, reply.text)
        self.client.app.state.worker.run_once()
        self.assertEqual(self.roster.read_bytes(), self.original_roster)
        return self.client.get("/api/v1/jobs/" + reply.json()["id"]).json()

    def test_existing_hosted_records_are_enriched_without_research_or_roster_import(self):
        self.prepare()
        job = self.run_job()
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["result"]["lookups_attempted"], 2)
        self.assertEqual(job["result"]["visible_to_sean"], 2)
        self.assertEqual([x["id"] for x in self.completions], ["host-0", "host-1"])
        self.assertEqual(len(list((self.settings.state_dir / "hosted_email_receipts").glob("*/response.json"))), 2)

    def test_batch_size_above_research_limit_and_five_is_supported(self):
        self.prepare(count=30)
        job = self.run_job(limit=30)
        self.assertEqual(job["result"]["processed"], 30)
        self.assertEqual(len(self.paid), 30)

    def test_saved_whole_job_limit_applies_and_stays_adjustable(self):
        self.prepare(count=5)
        self.client.post(f"/api/v1/campaigns/{CAMPAIGN}/email-settings", json={"max_lookups_per_job": 2})
        first = self.run_job(limit=5)
        self.assertEqual(first["status"], "paused")
        self.assertEqual(first["result"]["lookups_attempted"], 2)
        second = self.run_job(key="backlog-offline-second", limit=3, email_lookup_limit=None)
        self.assertEqual(second["result"]["processed"], 3)
        self.assertEqual(len(self.paid), 5)

    def test_missing_confirmation_invalid_sizes_pause_and_wrong_scope_make_no_requests(self):
        self.prepare()
        for settings in ({"confirm_live": False}, {"limit": True}, {"limit": 1.5}, {"limit": 0},
                         {"limit": -1}, {"email_lookup_limit": 0}, {"lead_id": "arbitrary"}):
            self.assertEqual(self.start(**settings).status_code, 422)
        response = self.client.post(self.url + "/jobs", json={"action": "enrich_backlog", "confirm_live": True},
                                    headers={"Idempotency-Key": "wrong-scope"})
        self.assertEqual(response.status_code, 422)
        self.assertFalse(self.calls)
        self.fetch.assert_not_called()

    def test_email_only_requires_no_openai_or_discovery_key(self):
        self.prepare(count=1)
        with patch.dict(os.environ, {"OPENAI_API_KEY": "", "APOLLO_API_KEY": "", "APOLLO_ENRICHMENT_API_KEY": "offline"}):
            self.assertEqual(self.run_job(limit=1)["status"], "completed")

    def test_repeated_start_is_idempotent(self):
        self.prepare()
        first, second = self.start(), self.start()
        self.assertEqual(first.json()["id"], second.json()["id"])
        self.client.app.state.worker.run_once()
        self.assertFalse(self.client.app.state.worker.run_once())
        self.assertEqual(len(self.paid), 2)

    def test_host_unreachable_prevents_all_provider_work(self):
        self.prepare()
        with patch.object(device, "host", side_effect=OSError("offline")):
            self.assertEqual(self.run_job()["status"], "paused")
        self.fetch.assert_not_called()

    def test_shared_claim_outage_pauses_batch_without_reserving_more_people(self):
        self.prepare(count=3)
        original=self.host
        def outage(op,key,body):
            if op=='outreach-claim':return 503,{}
            return original(op,key,body)
        with patch.object(device,'host',side_effect=outage):
            job=self.run_job(limit=3)
        self.assertEqual(job['status'],'paused')
        self.assertEqual(job['result']['processed'],1)
        self.assertEqual(job['result']['lookups_attempted'],0)
        self.assertEqual(len(self.candidates),2)
        self.fetch.assert_not_called()

    def test_missing_outreach_or_alternate_or_stale_policy_never_spends(self):
        self.prepare(count=3)
        self.candidates[0].pop("outreach_priority")
        self.candidates[1]["campaign_contact_role"] = "alternate"
        self.candidates[2]["outreach_policy_sha256"] = "0" * 64
        job = self.run_job(limit=3)
        self.assertEqual(job["result"]["lookups_attempted"], 0)
        self.assertEqual(job["result"]["held"], 3)
        self.fetch.assert_not_called()

    def test_forged_priority_is_rederived_and_company_claim_prevents_other_contact(self):
        self.prepare(count=3)
        self.candidates[0]["outreach_evidence_status"] = "partner_attributed"
        from outreach_policy import assessment_hash
        self.candidates[0]["outreach_assessment_sha256"] = assessment_hash(self.candidates[0])
        self.candidates[2]["company"] = self.candidates[1]["company"]
        self.candidates[2]["employerWebsite"] = self.candidates[1]["employerWebsite"]
        self.candidates[2] = ticket(self.campaign, self.candidates[2])
        job = self.run_job(limit=3)
        self.assertEqual(job["result"]["lookups_attempted"], 1)
        self.assertEqual(job["result"]["held"], 2)
        self.fetch.assert_called_once()

    def test_lost_completion_ack_resends_identical_payload_without_another_lookup(self):
        self.prepare(count=1)
        calls = []
        original = self.host
        def flaky(op, key, body):
            if op == "email-complete":
                calls.append(deepcopy(body))
                if len(calls) == 1:
                    original(op, key, body)  # The host commits; only its reply is lost.
                    raise OSError("Acknowledgement lost")
            return original(op, key, body)
        with patch.object(device, "host", side_effect=flaky):
            job = self.run_job(limit=1)
        self.assertEqual(job["status"], "completed")
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(len(self.paid), 1)
        self.assertEqual(job["result"]["visible_to_sean"], 1)

    def test_actual_provider_request_uses_enrichment_key_and_no_phone_personal_or_waterfall(self):
        self.prepare(count=1)
        response = io.BytesIO(json.dumps({"person": provider(candidate())}).encode())
        response.status = 200
        connection = Mock()
        connection.getresponse.return_value = response
        with patch.object(source_leads, "fetch_enrichment", FETCH_ENRICHMENT), \
             patch.object(source_leads, "HTTPSConnection", return_value=connection), \
             patch.dict(os.environ, {"APOLLO_ENRICHMENT_API_KEY": "offline-dedicated"}):
            result = self.run_job(limit=1)
        self.assertEqual(result["result"]["verified"], 1)
        connection.request.assert_called_once()
        query = parse_qs(urlsplit(connection.request.call_args.args[1]).query)
        self.assertEqual(query["id"], [candidate()["apollo"]])
        for flag in ("reveal_personal_emails", "reveal_phone_number", "run_waterfall_email", "run_waterfall_phone"):
            self.assertEqual(query[flag], ["false"])
        self.assertEqual(connection.request.call_args.kwargs["headers"]["X-Api-Key"], "offline-dedicated")
        receipt = next((self.settings.state_dir / "hosted_email_receipts").glob("*/response.json"))
        self.assertEqual(receipt.stat().st_mode & 0o777, 0o600)

    def test_duplicate_host_records_with_same_apollo_identity_reuse_receipt(self):
        self.prepare(count=1)
        duplicate = {**self.candidates[0], "id": "host-duplicate", "token": "other-reservation"}
        self.candidates.append(duplicate)
        result = self.run_job()
        self.assertEqual(result["result"]["lookups_attempted"], 1)
        self.assertEqual(result["result"]["recovered_receipts"], 1)
        self.fetch.assert_called_once()

    def test_saved_completion_recovers_on_later_job_without_repeating_lookup(self):
        self.prepare(count=1)
        original = self.host
        def disconnected(op, key, body):
            if op == "email-complete":
                raise OSError("Disconnected after paid receipt")
            return original(op, key, body)
        with patch.object(device, "host", side_effect=disconnected):
            self.assertEqual(self.run_job(limit=1)["status"], "paused")
        second = self.run_job(key="backlog-recovery-second", limit=1)
        self.assertEqual(second["result"]["recovered_receipts"], 1)
        self.assertEqual(len(self.paid), 1)

    def test_intent_without_receipt_is_held_and_never_paid_twice(self):
        self.prepare(count=1)
        value = deepcopy(self.candidates[0])
        self.fetch.side_effect = TimeoutError("Unknown paid outcome")
        first = self.run_job(limit=1)
        self.assertEqual(first["status"], "paused")
        self.assertEqual(first["result"]["held"], 1)
        self.candidates.append(value)
        second = self.run_job(key="backlog-retry-uncertain", limit=1)
        self.assertEqual(second["result"]["lookups_attempted"], 0)
        self.fetch.assert_called_once()

    def test_provider_permission_error_stops_entire_batch(self):
        self.prepare(count=5)
        self.fetch.side_effect = source_leads.ApolloEnrichmentError(403)
        result = self.run_job(limit=5)
        self.assertEqual(result["status"], "paused")
        self.assertEqual(result["result"]["held"], 1)
        self.fetch.assert_called_once()

    def test_host_rejection_cannot_mark_a_lead_verified(self):
        self.prepare(count=1)
        def invalid(*args, **kwargs):
            result = self.lookup(*args, **kwargs)
            result["person"]["email_status"] = "unverified"
            kwargs["receipt_path"].write_text(json.dumps(result))
            return result
        self.fetch.side_effect = invalid
        result = self.run_job(limit=1)["result"]
        self.assertEqual(result["verified"], 0)
        self.assertEqual(result["unavailable"], 1)

    def test_connector_routes_only_confirmed_scoped_email_backlog_jobs(self):
        self.prepare()
        token = self.client.headers["Authorization"].removeprefix("Bearer ")
        def local(method, path, body=None, headers=None):
            response = self.client.request(method, path, json=body, headers=headers)
            return response.status_code, response.json()
        command = {"op": "start", "token": token, "campaign": CAMPAIGN, "key": "offline-paired-backlog",
                   "job": {"action": "enrich_backlog", "confirm_live": True, "limit": 556}}
        with patch.object(device, "local", side_effect=local):
            self.assertEqual(device.execute(command)[0], 202)
            info = device.execute({"op": "server", "token": token})[1]
            self.assertTrue(info["hosted_email_backlog"])
            self.assertTrue(info["connector_hosted_email_backlog"])
            self.assertEqual(device.execute({**command, "campaign": "Example"})[0], 400)
        self.fetch.assert_not_called()

    def test_projection_preserves_negatives_and_does_not_export_unrelated_private_fields(self):
        value = provider(candidate())
        value.update(email_domain_catchall=True, email_domain_catchall_verdict="allow", phone_numbers=["private"],
                     opted_out=True, do_not_contact=True, suppressed=True, free_domain=True,
                     email_unsubscribed=True, email_from_customer=True, extrapolated_email_confidence=0.9,
                     personal_emails=[value["email"], "unrelated@private.example"],
                     contact={"email_status": "unverified", "email_domain_catchall": True,
                              "contact_emails": [{"email": "alternate@example.org", "free_domain": True,
                                                  "email_from_customer": True, "email_unsubscribed": True}]})
        result = provider_projection(value)
        for key in ("email_domain_catchall", "email_domain_catchall_verdict", "email_unsubscribed",
                    "email_from_customer", "extrapolated_email_confidence", "free_domain",
                    "opted_out", "do_not_contact", "suppressed"):
            self.assertEqual(result[key], value[key])
        self.assertEqual(result["contact"], value["contact"])
        self.assertNotIn("phone_numbers", result)
        self.assertEqual(result["personal_emails"], [value["email"]])

    def test_malformed_verification_fields_are_held_without_silently_dropping_negatives(self):
        for changes in ({"email_unsubscribed": "true"}, {"email_domain_catchall": 1},
                        {"personal_emails": "person@example.org"},
                        {"contact": {"contact_emails": {"email_unsubscribed": True}}},
                        {"contact": {"contact_emails": ["invalid"]}}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                provider_projection({**provider(candidate()), **changes})


if __name__ == "__main__":
    unittest.main()
