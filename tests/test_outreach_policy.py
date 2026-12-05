"""Campaign-isolated priority, company primary and pre-spend regression checks."""

from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import sys
from unittest.mock import Mock, patch
import unittest

import test_frontend_workflow as workflow
from test_frontend_workflow import Response
from outreach_fixtures import direct_fields, ticket
from outreach_policy import (load_policy, assess, refresh, authorize, email_lock, OutreachBlocked,
                             hosted_row, assessment_hash, FIELDS, PROVENANCE, CONTACT_FIELDS)
from qualification import score_saved_response, score_research, load_scoring_rules
from research_contract import research_schema
from lead_regulator import load_leads, save_leads, prepare_leads
from email_delivery import ensure_work_email, enrich_saved_qualified, EmailBudget
from connectors import chives_python_connector as connector
import source_leads
import threshold_qual
from company_claims import remote_company_claim as claim_transport, CompanyClaimUnavailable

CAMPAIGN = "Write_your_book_config"
PROJECT = Path(__file__).resolve().parents[1]


class OutreachTests(unittest.TestCase):
    setUp = workflow.FrontendWorkflowTests.setUp

    def campaign(self):
        self.folder = self.root / CAMPAIGN
        self.folder.mkdir()
        self.policy_file = self.folder / "sean_qualification_logic.md"
        self.policy_file.write_text((PROJECT / CAMPAIGN / "sean_qualification_logic.md").read_text())
        (self.folder / "filter_config.py").write_text("FILTERS={'person_titles[]':['owner']}")
        self.leads_path = self.folder / "leads.jsonl"
        self.url = f"/api/v1/campaigns/{CAMPAIGN}"
        self.config.update(campaign_dir=self.folder, qualification_logic=self.policy_file.read_text())
        self.policy = load_policy(self.folder)
        self.central_claim = self.enterContext(patch('company_claims.remote_company_claim', side_effect=lambda folder,row,policy,owner,**context:
            dict(campaign=policy['campaign'],owner=owner,granted=True,primary_contact_id=row['id'],company_key=row['campaign_company_key'],attempt_id=context['attempt_id'])))

    def research(self, name="Example Person", company="Example Company", **changes):
        return {"prospect_identity": {"name": name, "current_company": company, "current_position": "Owner",
                                     "identity_verification_status": "verified", "identity_evidence": []},
                "criteria_evaluations": [{"criterion_id": f"C0{i}", "status": "strongly_supported",
                                          "assessment": "Public fixture fact.",
                                          "evidence": [{"fact": "A documented professional fact.", "source_url": "https://example.org/about"}]}
                                         for i in range(1, 7)],
                "identified_disqualifiers": {"confirmed": [], "unknown": [], "not_established": []},
                "unresolved_information": [], "research_completion_status": "Complete",
                **direct_fields(name), **changes}

    def seed(self, specs):
        rows = []
        for i, spec in enumerate(specs):
            name = spec.get("name", f"Example Person {i}")
            company = spec.get("company", "Example Company")
            rows.append({"id": f"{i+1:024x}", "name": name, "company": company,
                         "organization": {"name": company, "primary_domain": spec.get("domain", "example.org")},
                         "qualification_status": "pending"})
        save_leads(self.leads_path, rows)
        root = self.folder / "research_results"; root.mkdir(exist_ok=True)
        for i, spec in enumerate(specs):
            r = self.research(rows[i]["name"], rows[i]["company"], **spec.get("changes", {}))
            if spec.get("legacy"):
                r = {k: v for k, v in r.items() if k not in FIELDS}
            receipt = root / f"fixture_{i}.json"
            receipt.write_text(Response(r).model_dump_json())
            score_saved_response(self.folder, load_leads(self.leads_path), receipt, lead_id=rows[i]["id"])
        return load_leads(self.leads_path)

    def test_numeric_scoring_and_other_campaigns_are_unchanged(self):
        self.campaign()
        original = self.policy_file.read_text().split("## Outreach Priority Policy")[0].replace(
            "- Outreach policy: sean_nonfiction_outreach\n", "")
        other = self.root / "Another Campaign"; other.mkdir()
        (other / "qualification_logic.md").write_text(original)
        before = score_research(self.research(), load_scoring_rules(other))
        after = score_research(self.research(), load_scoring_rules(self.folder))
        for key in ("rules_path", "rules_sha256"):
            before.pop(key); after.pop(key)
        self.assertEqual(before, after)
        self.assertIsNone(load_policy(other))
        self.assertNotIn("outreach_priority", research_schema({"C01": {}})["properties"])
        schema = research_schema({"C01": {}}, self.policy)
        self.assertIn("outreach_priority", schema["required"])
        self.assertFalse(schema["additionalProperties"])

    def test_direct_teaching_needs_reader_topic_person_source_and_one_sentence(self):
        self.campaign()
        self.assertEqual(assess(self.research(), self.policy)["outreach_priority"], "prioritize")
        for change in ({"outreach_reader": None}, {"outreach_topic": ""}, {"outreach_evidence_fact": None},
                       {"outreach_source_url": "http://localhost/private"}, {"outreach_source_url": None},
                       {"outreach_evidence_attributed_to": "Business Partner"}, {"outreach_reason": "One sentence. Another sentence."},
                       {"outreach_evidence_status": "resume_only"}, {"outreach_evidence_status": "partner_attributed"}):
            with self.subTest(change=change):
                self.assertEqual(assess(self.research(**change), self.policy)["outreach_priority"], "review")

    def test_publication_decisions_need_evidence_and_never_change_qualification(self):
        self.campaign()
        evidence = [{"fact": "The person's same-topic book was published.", "source_url": "https://example.org/book"}]
        different = [{"fact": "A separately documented project teaches a different topic.", "source_url": "https://example.org/new-project"}]
        cases = [(dict(outreach_publication_status="published_same_topic", outreach_publication_evidence=evidence), "hold"),
                 (dict(outreach_publication_status="published_same_topic"), "review"),
                 (dict(outreach_publication_status="project_status_unclear"), "review"),
                 (dict(outreach_publication_status="published_same_topic", outreach_publication_evidence=evidence,
                       outreach_evidence_attributed_to="Business Partner"), "review"),
                 (dict(outreach_publication_status="published_same_topic", outreach_publication_evidence=evidence,
                       outreach_different_project_evidence=different), "review"),
                 (dict(outreach_publication_status="different_project_evidenced", outreach_publication_evidence=evidence), "review"),
                 (dict(outreach_publication_status="different_project_evidenced", outreach_publication_evidence=evidence,
                       outreach_different_project_evidence=different), "prioritize")]
        rules = load_scoring_rules(self.folder)
        for change, expected in cases:
            research = self.research(**change)
            self.assertEqual(assess(research, self.policy)["outreach_priority"], expected)
            self.assertEqual(score_research(research, rules)["score"], 100)
            self.assertEqual(score_research(research, rules)["qualification_status"], "qualified")

    def test_scoring_persists_priority_and_provenance_separately(self):
        self.campaign(); rows = self.seed([{}]); row = rows[0]
        self.assertEqual(row["outreach_priority"], "prioritize")
        self.assertEqual(row["campaign_contact_role"], "primary")
        self.assertEqual(row["qualification_score"], 100)
        self.assertEqual(row["outreach_assessment_sha256"], assessment_hash(row))
        for field in (*FIELDS, *PROVENANCE, *CONTACT_FIELDS):
            self.assertIn(field, row)
        projected = connector.compact(row)
        for field in (*FIELDS, *PROVENANCE, *CONTACT_FIELDS):
            self.assertEqual(projected[field], row[field])

    def test_legacy_receipt_defaults_review_without_paid_calls_or_research(self):
        self.campaign(); row, = self.seed([{"legacy": True}])
        before_score = deepcopy(row["qualification"])
        budget = EmailBudget()
        with patch.object(source_leads, "fetch_enrichment") as fetch, patch.object(threshold_qual, "send_prompt") as model:
            result = ensure_work_email(self.folder, row, budget)
        self.assertEqual(result["status"], "outreach_review")
        self.assertEqual(budget.used, 0)
        self.assertEqual(load_leads(self.leads_path)[0]["qualification"], before_score)
        fetch.assert_not_called(); model.assert_not_called()

    def test_review_hold_and_forged_imported_flags_never_use_email_budget(self):
        self.campaign()
        for change in ({"outreach_evidence_status": "resume_only"},
                       {"outreach_publication_status": "published_same_topic",
                        "outreach_publication_evidence": [{"fact": "Published book", "source_url": "https://example.org/book"}]}):
            row, = self.seed([{"changes": change}])
            row.update(outreach_priority="prioritize", campaign_contact_role="primary")
            save_leads(self.leads_path, [row])
            budget = EmailBudget()
            with patch.object(source_leads, "enrich_person") as lookup:
                self.assertEqual(ensure_work_email(self.folder, row, budget)["status"], "outreach_review")
            self.assertEqual(budget.used, 0); lookup.assert_not_called()

    def test_late_stronger_candidate_replaces_only_provisional_primary(self):
        self.campaign()
        first, late = self.seed([{}, {}])
        first["qualification_score"] = 75
        late["qualification_score"] = 95
        refresh(self.folder, [first])
        self.assertEqual(first["campaign_contact_role"], "primary")
        for rows in ([first, late], [late, first]):
            refresh(self.folder, rows)
            self.assertEqual(late["campaign_contact_role"], "primary")
            self.assertEqual(first["campaign_contact_role"], "alternate")
            self.assertEqual(first["campaign_primary_contact_id"], late["id"])
            self.assertEqual(late["campaign_alternate_contact_ids"], [first["id"]])
            for row in rows:
                self.assertEqual(row["outreach_assessment_sha256"], assessment_hash(row))

    def test_late_stronger_candidate_respects_paid_attempt_without_claim(self):
        self.campaign()
        first, late = self.seed([{}, {}])
        first.update(qualification_score=75, email_enrichment={"attempts": 1})
        late["qualification_score"] = 95
        refresh(self.folder, [late, first])
        self.assertEqual(first["campaign_contact_role"], "primary")
        self.assertEqual(late["campaign_contact_role"], "alternate")

    def test_late_stronger_candidate_respects_claim_before_paid_attempt(self):
        self.campaign()
        first, late = self.seed([{}, {}])
        first["qualification_score"] = 75
        late["qualification_score"] = 95
        refresh(self.folder, [first])
        with email_lock(self.folder):
            authorize(self.folder, first, owner="local:" + first["id"])
        refresh(self.folder, [late, first])
        self.assertEqual(first["campaign_contact_role"], "primary")
        self.assertEqual(late["campaign_contact_role"], "alternate")

    def test_primary_is_stable_and_other_people_are_retained_as_alternates(self):
        self.campaign(); rows = self.seed([{"name": "First Expert"}, {"name": "Second Expert"}])
        self.assertEqual(len(rows), 2)
        primary = next(r for r in rows if r["campaign_contact_role"] == "primary")
        alternate = next(r for r in rows if r["campaign_contact_role"] == "alternate")
        self.assertEqual(alternate["campaign_primary_contact_id"], primary["id"])
        budget = EmailBudget()
        with patch.object(source_leads, "enrich_person", return_value=None) as lookup:
            self.assertEqual(ensure_work_email(self.folder, alternate, budget)["status"], "outreach_review")
            ensure_work_email(self.folder, primary, budget)
            self.assertEqual(ensure_work_email(self.folder, alternate, budget)["status"], "outreach_review")
        self.assertEqual(budget.used, 1); lookup.assert_called_once()
        reversed_rows = list(reversed(load_leads(self.leads_path)))
        refresh(self.folder, reversed_rows)
        self.assertEqual(next(r for r in reversed_rows if r["campaign_contact_role"] == "primary")["id"], primary["id"])
        self.assertEqual(len(prepare_leads(reversed_rows)[0]), 2)

    def test_company_claim_blocks_spending_on_another_path_or_after_primary_removed(self):
        self.campaign(); row, = self.seed([{}])
        with email_lock(self.folder):
            authorize(self.folder, row, owner="local:" + row["id"])
            with self.assertRaises(OutreachBlocked):
                authorize(self.folder, row, owner="backlog:" + row["id"])
        alternate = deepcopy(row); alternate.update(id="another-record", name="Another Expert")
        save_leads(self.leads_path, [alternate])
        budget = EmailBudget()
        with patch.object(source_leads, "enrich_person") as lookup:
            self.assertEqual(ensure_work_email(self.folder, alternate, budget)["status"], "outreach_review")
        lookup.assert_not_called(); self.assertEqual(budget.used, 0)

    def test_ambiguous_company_or_suppression_cannot_get_paid_lookup(self):
        self.campaign(); rows = self.seed([{"domain": "one.example.org"}, {"domain": "other.example.org"}])
        self.assertTrue(all(r["campaign_company_ambiguous"] for r in rows))
        with patch.object(source_leads, "enrich_person") as lookup:
            for row in rows:
                self.assertEqual(ensure_work_email(self.folder, row, EmailBudget())["status"], "outreach_review")
        lookup.assert_not_called()
        row, = self.seed([{}]); row["contact"] = {"do_not_contact": True}; save_leads(self.leads_path, [row])
        with patch.object(source_leads, "enrich_person") as lookup:
            ensure_work_email(self.folder, row, EmailBudget())
        lookup.assert_not_called()

    def test_missing_or_changed_receipt_fails_closed_but_preserves_existing_email(self):
        self.campaign(); row, = self.seed([{}]); row.update(email="existing@example.org", email_status="verified")
        save_leads(self.leads_path, [row]); Path(row["qualification"]["research_source"]).write_text('{}')
        with patch.object(source_leads, "enrich_person") as lookup:
            ensure_work_email(self.folder, row, EmailBudget())
        saved, = load_leads(self.leads_path)
        self.assertEqual(saved["outreach_priority"], "review")
        self.assertEqual(saved["email_status"], "verified")
        self.assertEqual(saved["email"], "existing@example.org")
        self.assertEqual(saved["qualification_score"], 100)
        lookup.assert_not_called()

    def test_direct_provider_helpers_require_current_campaign_authorization(self):
        self.campaign(); row, = self.seed([{}])
        with patch.object(source_leads, "HTTPSConnection") as connection:
            with self.assertRaises(OutreachBlocked):
                source_leads.fetch_enrichment(row["id"], name=row["name"], organization_name=row["company"])
            with self.assertRaises(OutreachBlocked):
                source_leads.enrich_person(row["id"])
            with email_lock(self.folder):
                authorization = authorize(self.folder, row, owner="local:" + row["id"])
                with self.assertRaises(OutreachBlocked):
                    source_leads.fetch_enrichment("f" * 24, name=row["name"], organization_name=row["company"], authorization=authorization)
                self.policy_file.write_text(self.policy_file.read_text() + "\nPolicy text changed.\n")
                with self.assertRaises(OutreachBlocked):
                    source_leads.fetch_enrichment(row["id"], name=row["name"], organization_name=row["company"], authorization=authorization)
        connection.assert_not_called()

    def test_policy_configuration_is_campaign_scoped_and_malformed_configuration_blocks(self):
        self.campaign()
        (self.root / "Another Campaign").mkdir()
        other = self.root / "Another Campaign" / "qualification_logic.md"
        other.write_text(self.policy_file.read_text())
        with self.assertRaises(ValueError): load_policy(other.parent)
        self.policy_file.write_text(self.policy_file.read_text().replace("```outreach-policy", "```json"))
        with patch.object(source_leads, "HTTPSConnection") as connection, self.assertRaises(ValueError):
            ensure_work_email(self.folder, {}, EmailBudget())
        connection.assert_not_called()

    def test_api_email_only_and_cli_catchup_do_not_research_review_records(self):
        self.campaign(); self.seed([{"legacy": True}])
        with patch.object(source_leads, "fetch_enrichment") as fetch, patch.object(threshold_qual, "init_config") as model:
            result = self.client.post(self.url + "/jobs", json={"action": "enrich", "limit": 100, "confirm_live": True},
                                      headers={"Idempotency-Key": "outreach-review-batch"})
            self.assertEqual(result.status_code, 202)
            self.client.app.state.worker.run_once()
            with patch.object(sys, "argv", ["threshold_qual.py", "--campaign", str(self.folder), "--research"]):
                threshold_qual.main()
        fetch.assert_not_called(); model.assert_not_called()
        info = self.client.get(self.url + "/outreach-policy").json()
        self.assertEqual(info["outreach_policy"]["sha256"], self.policy["sha256"])

    def test_research_auto_email_waits_for_priority_even_when_score_qualifies(self):
        self.campaign()
        lead = {"id": "a" * 24, "name": "Example Person", "company": "Example Company", "qualification_status": "pending"}
        save_leads(self.leads_path, [lead])
        self.config["client"].responses.create.return_value = Response(self.research(outreach_evidence_status="resume_only"))
        self.config["email_budget"] = EmailBudget()
        with patch.object(source_leads, "enrich_person") as lookup:
            threshold_qual.research_lead(lead, self.config)
        saved, = load_leads(self.leads_path)
        self.assertEqual(saved["qualification_score"], 100)
        self.assertEqual(saved["qualification_status"], "qualified")
        self.assertEqual(saved["outreach_priority"], "review")
        self.assertEqual(self.config["email_budget"].used, 0)
        lookup.assert_not_called()
        self.assertIn("outreach_reader", self.config["client"].responses.create.call_args.kwargs["text"]["format"]["schema"]["required"])

    def test_cli_research_and_score_preview_respect_policy_without_side_effects(self):
        self.campaign()
        lead = {"id": "a" * 24, "name": "Example Person", "company": "Example Company", "qualification_status": "pending"}
        save_leads(self.leads_path, [lead])
        self.config["client"].responses.create.return_value = Response(self.research(outreach_evidence_status="resume_only"))
        self.config["email_budget"] = EmailBudget()
        with patch.object(threshold_qual, "init_config", return_value=self.config), \
             patch.object(sys, "argv", ["threshold_qual.py", "--campaign", str(self.folder), "--research"]), \
             patch.object(source_leads, "fetch_enrichment") as fetch:
            threshold_qual.main()
        fetch.assert_not_called()
        row, = load_leads(self.leads_path)
        original = self.leads_path.read_bytes()
        files = sorted(str(p) for p in self.folder.rglob('*'))
        preview = score_saved_response(self.folder, [row], row["qualification"]["research_source"], lead_id=row["id"], preview=True)
        self.assertEqual(preview["outreach_priority"], "review")
        self.assertEqual(self.leads_path.read_bytes(), original)
        self.assertEqual(sorted(str(p) for p in self.folder.rglob('*')), files)

    def test_hosted_ticket_needs_recomputed_priority_current_policy_and_primary(self):
        self.campaign()
        row = ticket(self.folder, {"id": "host-1", "apollo": "a" * 24, "name": "Example Person", "company": "Example Company"})
        self.assertEqual(hosted_row(row, self.policy)["outreach_priority"], "prioritize")
        for change in ({"outreach_policy_sha256": "0" * 64}, {"campaign_contact_role": "alternate"},
                       {"campaign_primary_contact_id": "other"}, {"outreach_priority": "review"},
                       {"outreach_evidence_attributed_to": "Partner Person"}, {"outreach_reader": None},
                       {"outreach_assessment_sha256": None}):
            with self.subTest(change=change), self.assertRaises(OutreachBlocked):
                hosted_row({**row, **change}, self.policy)

    def test_shared_company_claim_requires_matching_host_acknowledgement(self):
        self.campaign(); row, = self.seed([{}])
        key = self.root / 'device.key'; key.write_text('offline-device')
        owner = 'local:' + row['id']
        good = dict(campaign=CAMPAIGN,owner=owner,granted=True,primary_contact_id=row['id'],company_key=row['campaign_company_key'],attempt_id='a'*32)
        with patch.object(connector, 'KEY', key), patch.object(connector, 'host', return_value=(200,good)) as host:
            self.assertEqual(claim_transport(self.folder,row,self.policy,owner,attempt_id='a'*32), good)
            body = host.call_args.args[2]
            self.assertEqual(body['policy']['sha256'],self.policy['sha256'])
            self.assertEqual(body['contact']['outreach_priority'],'prioritize')
            self.assertEqual(body['contact']['campaign_contact_role'],'primary')
            self.assertEqual(body['contact']['outreach_assessment_sha256'],row['outreach_assessment_sha256'])
            self.assertIn('name:example company',body['company_aliases'])
            for response in ((503,{}),(200,{**good,'owner':'other'}),(200,{**good,'primary_contact_id':'other'})):
                host.return_value=response
                with self.assertRaises(CompanyClaimUnavailable):claim_transport(self.folder,row,self.policy,owner,attempt_id='a'*32)
            host.return_value=(200,{**good,'granted':False})
            with self.assertRaises(OutreachBlocked):claim_transport(self.folder,row,self.policy,owner,attempt_id='a'*32)

    def test_claim_outage_pauses_before_email_intent_and_budget(self):
        self.campaign(); row, = self.seed([{}])
        self.central_claim.side_effect=CompanyClaimUnavailable('Shared claim is offline.')
        budget=EmailBudget()
        with patch.object(source_leads,'fetch_enrichment') as lookup:
            result=ensure_work_email(self.folder,row,budget)
        self.assertEqual(result['status'],'outreach_review')
        self.assertEqual(budget.used,0)
        self.assertTrue(budget.blocked)
        claims=json.loads((self.folder/'research_results/outreach_company_claims.json').read_text())
        self.assertEqual(claims[0]['claim_state'],'pending')
        self.assertNotIn('email_enrichment',load_leads(self.leads_path)[0])
        lookup.assert_not_called()

    def test_lost_company_claim_ack_reuses_durable_attempt_id(self):
        self.campaign(); row, = self.seed([{}])
        attempts=[]
        def claim(folder,row,policy,owner,**context):
            attempts.append(context['attempt_id'])
            if len(attempts)==1:raise CompanyClaimUnavailable('ACK lost after host may have claimed.')
            return dict(company_key=row['campaign_company_key'],attempt_id=context['attempt_id'])
        self.central_claim.side_effect=claim
        with patch.object(source_leads,'enrich_person',return_value=None) as lookup:
            first=EmailBudget();second=EmailBudget()
            ensure_work_email(self.folder,row,first)
            ensure_work_email(self.folder,row,second)
        self.assertEqual(attempts[0],attempts[1])
        self.assertEqual(first.used,0);self.assertEqual(second.used,1)
        lookup.assert_called_once()

    def test_private_historical_local_attempt_blocks_later_hosted_path(self):
        self.campaign(); row, = self.seed([{}])
        row['email_enrichment']={'attempts':1,'status':'unavailable'}
        save_leads(self.leads_path,[row])
        host=ticket(self.folder,{'id':'host-other','apollo':'b'*24,'name':'Another Expert','company':row['company'],
                                'employerWebsite':'https://example.org'})
        with email_lock(self.folder),self.assertRaises(OutreachBlocked):
            authorize(self.folder,hosted_row(host,self.policy),owner='backlog:host-other',job_id='c'*32,reservation_token='reservation')
        self.central_claim.assert_not_called()
        self.assertEqual(connector.compact(row)['email_enrichment'],row['email_enrichment'])

    def test_authorization_is_single_use_even_when_replayed_directly(self):
        self.campaign();row,=self.seed([{}])
        with email_lock(self.folder):
            approval=authorize(self.folder,row,owner='local:'+row['id'])
            approval.check(row['id'],row['name'],row['company'])
            with patch.object(source_leads,'HTTPSConnection') as connection,self.assertRaises(OutreachBlocked):
                source_leads.fetch_enrichment(row['id'],name=row['name'],organization_name=row['company'],authorization=approval)
        connection.assert_not_called()

    def test_name_match_enrichment_rebinds_proof_when_apollo_id_is_first_learned(self):
        self.campaign(); row, = self.seed([{}])
        row['id']='original-local-uuid'
        save_leads(self.leads_path,[row]);refresh(self.folder,[row]);save_leads(self.leads_path,[row])
        data={'person':{'id':'f'*24,'name':row['name'],'email':'person@example.org','email_status':'verified',
                        'organization':{'id':'company-identifier','name':row['company'],'primary_domain':'example.org'}}}
        response=io.BytesIO(json.dumps(data).encode());response.status=200
        connection=Mock();connection.getresponse.return_value=response
        with patch.object(source_leads,'HTTPSConnection',return_value=connection):
            result=ensure_work_email(self.folder,row,EmailBudget())
            reused=ensure_work_email(self.folder,row,EmailBudget(0))
        self.assertEqual(result['status'],'verified')
        self.assertEqual(reused['status'],'verified')
        saved,=load_leads(self.leads_path)
        self.assertEqual(saved['id'],'original-local-uuid')
        self.assertEqual(saved['apollo_id'],'f'*24)
        self.assertEqual(saved['outreach_assessment_sha256'],assessment_hash(saved))
        claims=json.loads((self.folder/'research_results/outreach_company_claims.json').read_text())
        self.assertIn('apollo:'+'f'*24,claims[0]['person_aliases'])
        self.assertIn('org:company-identifier',claims[0]['company_aliases'])
        connection.request.assert_called_once()

    def test_connector_begin_carries_the_exact_campaign_policy_descriptor(self):
        self.campaign(); self.seed([{}])
        descriptor=connector.outreach_descriptor(self.folder)
        self.assertEqual(descriptor,{key:self.policy[key] for key in ('id','version','sha256')})
        sent=[]
        def send(op,key,body):
            sent.append((op,body))
            if op=='sean-begin':return 200,{'id':'offline-transfer'}
            if op=='sean-page':return 200,{'next':len(body['lines'])}
            if op=='sean-commit':return 200,{}
            raise AssertionError(op)
        self.assertTrue(connector.sync_once('offline-key',self.leads_path,send))
        self.assertEqual(sent[0][1]['outreach_policy'],descriptor)
        line=json.loads(sent[1][1]['lines'][0])
        self.assertEqual(line['outreach_policy_sha256'],descriptor['sha256'])
        self.assertEqual(line['outreach_assessment_sha256'],assessment_hash(load_leads(self.leads_path)[0]))

    def bindings(self, row, **changes):
        return {'hosted_id':'original-hosted-record','apollo_id':row['id'],'name':row['name'],'company':row['company'],
                'qualification_status':'qualified','research_source':row['qualification']['research_source'],
                'expertiseSource':'https://example.org/about','capacitySource':'https://example.org/about',**changes}

    def test_explicit_cached_transfer_preserves_host_identity_and_never_writes_roster(self):
        from outreach_transfer import transfer_cached_assessments
        self.campaign();row,=self.seed([{}]);original=self.leads_path.read_bytes()
        pages=[]
        def send(body):
            pages.append(deepcopy(body))
            return 200,dict(status=200,received=len(body['rows']),eligible=1,revision_checked=True)
        with patch.object(source_leads,'fetch_enrichment') as provider,patch.object(threshold_qual,'send_prompt') as model:
            result=transfer_cached_assessments(self.folder,[self.bindings(row)],send=send)
        self.assertEqual(result,dict(received=1,eligible=1,pages=1))
        transferred=pages[0]['rows'][0]
        self.assertEqual(transferred['hosted_id'],'original-hosted-record')
        self.assertNotIn('research_source',transferred)
        self.assertIsNone(transferred['expected_outreach_assessment_sha256'])
        canonical={**transferred,'id':transferred['hosted_id']}
        self.assertEqual(transferred['outreach_assessment_sha256'],assessment_hash(canonical))
        self.assertEqual(self.leads_path.read_bytes(),original)
        provider.assert_not_called();model.assert_not_called()

    def test_cached_transfer_is_bounded_and_requires_matched_receipts_and_revision_ack(self):
        from outreach_transfer import transfer_cached_assessments
        self.campaign();row,=self.seed([{}]);sent=[]
        def send(body):
            sent.append(body)
            self.assertLessEqual(len(body['rows']),100)
            self.assertLessEqual(len(json.dumps(body,ensure_ascii=False).encode()),512*1024)
            return 200,dict(status=200,received=len(body['rows']),eligible=0,revision_checked=True)
        result=transfer_cached_assessments(self.folder,[self.bindings(row,hosted_id=f'host-{n}') for n in range(101)],send=send)
        self.assertEqual(result['pages'],2);self.assertEqual(result['received'],101)
        for changes in ({'name':'Another Person'}, {'expertiseSource':'https://example.org/not-recorded'},
                        {'research_source':str(self.root/'outside.json')}, {'expected_outreach_assessment_sha256':'invalid'}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                transfer_cached_assessments(self.folder,[self.bindings(row,**changes)],send=Mock(side_effect=AssertionError('No transfer')))
        with self.assertRaises(ValueError):
            transfer_cached_assessments(self.folder,[self.bindings(row)]*2,send=send)
        with self.assertRaises(ValueError):
            transfer_cached_assessments(self.folder,[self.bindings(row)],send=lambda b:(200,dict(status=200,received=1,eligible=1)))
        with self.assertRaises(ValueError):
            transfer_cached_assessments(self.folder,[self.bindings(row)],send=lambda b:(409,dict(detail='Superseded assessment')))

    def test_conflicting_saved_qualification_cannot_be_overridden_by_top_level_flag(self):
        self.campaign();row,=self.seed([{}]);row['qualification']['qualification_status']='needs_review'
        save_leads(self.leads_path,[row]);budget=EmailBudget()
        with patch.object(source_leads,'fetch_enrichment') as fetch:
            result=ensure_work_email(self.folder,row,budget)
        self.assertEqual(result['status'],'outreach_review');self.assertEqual(budget.used,0)
        self.assertEqual(load_leads(self.leads_path)[0]['qualification']['qualification_status'],'needs_review')
        fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
