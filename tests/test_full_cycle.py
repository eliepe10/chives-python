"""Full Cycle acceptance checks. Test providers never use the network.
Set CHIVES_TEST_HOST_ADAPTER to an offline Node test adapter to exercise the real
hosted reconciler and redacted client view too.
"""
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from contextlib import ExitStack
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock, patch
from fastapi.testclient import TestClient
from chives_api.main import JobRequest, create_app
from chives_api.settings import Settings
from chives_api.full_cycle import CAMPAIGN, device
from test_frontend_workflow import PROJECT, Response
import source_leads
import threshold_qual
from outreach_fixtures import with_outreach


def make_person(n):
    return dict(id=f"{n:024x}", name="Riley "+["Able","Baker","Carson","Dexter","Friar","Gilmore","Haywood","Irwin","Jacobs","Kelso"][n],
                title="Founder", organization=dict(name=f"Fixture Studio {n}",primary_domain=f"fixturestudio{n}.com",website_url=f"https://fixturestudio{n}.com"))


class Cases(unittest.TestCase):
    def setUp(self):
        stack=self.enterContext(ExitStack()); root=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.folder=root/CAMPAIGN;self.folder.mkdir()
        self.rules=(PROJECT/CAMPAIGN/"sean_qualification_logic.md").read_text()
        (self.folder/"qualification_logic.md").write_text(self.rules)
        (self.folder/"filter_config.py").write_text("FILTERS={'person_titles[]':['founder']}")
        (root/"universal_research_instructions.md").write_text("Check evidence.")
        stack.enter_context(patch.dict(os.environ,{"APOLLO_API_KEY":"fixture","OPENAI_API_KEY":"fixture"}))
        self.client=stack.enter_context(TestClient(create_app(Settings(project_dir=root,campaign_root=root,state_dir=root/"state",admin_password="fixture",allowed_origins=()),start_worker=False)))
        self.client.headers["Authorization"]="Bearer "+self.client.post("/api/v1/auth/login",json={"password":"fixture"}).json()["access_token"]
        self.url=f"/api/v1/campaigns/{CAMPAIGN}"
        self.people=[make_person(n) for n in range(10)]
        self.pages=[self.people[n] for n in (1,1,2,3,4,5,6,7)]
        self.pages[0]={**self.people[1],"name":"","first_name":"Riley","last_name_obfuscated":"B***"}
        self.partial_criteria = {(3, 2)}
        self.paid_search=[];self.researched=[];self.looked=[]
        def search(filters,*,page,per_page):
            self.paid_search.append(page)
            return self.pages[(page-1)*per_page:page*per_page]
        def response(**kwargs):
            original=json.loads(kwargs["input"].split("PROSPECT DATA:\n\n")[-1]);n=int(original['id'],16);self.researched.append(n)
            person=self.people[n];name=person["name"];company=person["organization"]["name"]
            return Response(with_outreach(dict(prospect_identity=dict(name=name,current_company=company,current_position="Founder",identity_verification_status="verified",identity_evidence=[]),
                criteria_evaluations=[dict(criterion_id=f"C0{i}",status="partially_supported" if (n, i) in self.partial_criteria else "strongly_supported",
                assessment="The public source describes the individual.",evidence=[dict(fact=["Led industry research for a decade.","Directs an established multi-person practice.","Authored a series of public teaching modules."][min(i-1,2)],source_url=person["organization"]["website_url"]+"/about")]) for i in range(1,7)],
                identified_disqualifiers=dict(confirmed=[],unknown=[],not_established=[]),unresolved_information=[],research_completion_status="Complete")))
        model=Mock();model.responses.create.side_effect=response
        stack.enter_context(patch.object(threshold_qual,"init_config",return_value=dict(client=model,campaign_dir=self.folder,model="fixture",tools=[],qualification_logic=self.rules,universal_research_instructions="Evidence.")))
        stack.enter_context(patch.object(source_leads,"search_apollo",side_effect=search))
        case=self
        class Connection:
            def __init__(self,*a,**kw):pass
            def request(self,method,path,**kw):
                assert method=="POST" and path.startswith("/api/v1/people/match?")
                qs=parse_qs(urlsplit(path).query);self.n=int(qs["id"][0],16)
                assert all(qs[k]==["false"] for k in ("run_waterfall_email","run_waterfall_phone","reveal_personal_emails","reveal_phone_number"))
            def getresponse(self):
                n=self.n;case.looked.append(n);p=case.people[n];addr=("sales" if n==1 else "riley")+"@"+p["organization"]["primary_domain"]
                f=io.BytesIO(json.dumps({"person":{**p,"email":addr,"email_status":"unavailable" if n==4 else "verified"}}).encode())
                f.status=200;return f
            def close(self):pass
        stack.enter_context(patch.object(source_leads,"HTTPSConnection",Connection))
        key=root/"pair";key.write_text("fixture");stack.enter_context(patch.object(device,"KEY",key))
        self.excluded={self.people[2]["id"]};self.claims={};self.visible=set()
        self.adapter=os.environ.get("CHIVES_TEST_HOST_ADAPTER")
        if self.adapter:
            proc=subprocess.Popen(["node",self.adapter,str(root/"host.sqlite")],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
            def end():
                proc.stdin.close();proc.wait(timeout=10);proc.stdout.close()
            stack.callback(end)
            def transport(op,key,data):
                proc.stdin.write(json.dumps([op,data])+"\n");proc.stdin.flush()
                return json.loads(proc.stdout.readline())
            transport("exclude","",{"id":self.people[2]["id"]})
        else:
            def transport(op,key,b):
                if op == "outreach-claim":
                    return 200,dict(campaign=b['campaign'],owner=b['owner'],granted=True,
                                    primary_contact_id=b['contact']['id'],company_key=b['contact']['campaign_company_key'],attempt_id=b['attempt_id'])
                if op.startswith("goal-"):
                    target=b['target'];baseline,claimed=self.claims.setdefault(b['goal'],(set(self.visible),set()));granted=[]
                    if op=="goal-claim":
                        for aid in b["ids"]:
                            if aid not in self.excluded|claimed|self.visible|baseline:claimed.add(aid);granted.append(aid)
                    return 200,dict(goal=b["goal"],target=target,visible=len((self.visible&claimed)-baseline),granted=granted)
                if op=='sean-begin':self.lines=[];return 200,{"id":"transfer"}
                if op=='sean-page':self.lines.extend(b['lines']);return 200,{"next":len(self.lines)}
                if op=='sean-commit':
                    self.visible={r["id"] for r in map(json.loads,self.lines) if r.get("qualification_status")=="qualified" and r.get("email_status")=="verified" and r['id'] not in self.excluded}
                    return 200,{}
                raise AssertionError(op)
        self.transport=transport;stack.enter_context(patch.object(device,"host",side_effect=transport))
    def post(self,target,**kw):
        return self.client.post(self.url+"/jobs",json=dict(action="full_cycle",target=target,confirm_live=True,**kw),headers={"Idempotency-Key":"full_cycle_fixture_"+str(target)})
    def run_goal(self,target,**kw):
        def local(method,path,body=None,headers=None):
            r=self.client.request(method,path,json=body,headers=headers);return r.status_code,r.json()
        with patch.object(device,"local",side_effect=local):
            status,j=device.execute({"op":"start","campaign":CAMPAIGN,"token":self.client.headers["Authorization"].split()[1],
                    "job":dict(action="full_cycle",target=str(target),confirm_live=True,**kw),"key":"full_cycle_fixture_"+str(target)})
        self.assertEqual(status,202,j)
        self.client.app.state.worker.run_once()
        return self.client.get("/api/v1/jobs/"+j["id"]).json()
    def test_goal_includes_only_verified_new_client_cards(self):
        j=self.run_goal(2);self.assertEqual(j["status"],"completed",j)
        r=j["result"];self.assertEqual((r["visible_to_sean"],r["remaining"],r["stage"]),(2,"0","goal_reached"))
        self.assertGreater(r["sourced"],2);self.assertEqual(self.researched,[1,3,4,5,6]);self.assertEqual(self.looked,[1,4,5,6]);self.assertEqual(self.paid_search,[1])
        if self.adapter:
            _,view=self.transport("view","",{});self.assertEqual(set(view["ids"]),{self.people[i]['id'] for i in (5,6)});self.assertFalse(view['unmasked'])
            self.assertTrue(all(self.people[n]["name"] in view["names"] for n in (5,6)))
        self.assertEqual(self.post(2).json()["id"],j["id"]);self.assertFalse(self.client.app.state.worker.run_once())
        # A later goal must add a different card.
        second=self.run_goal(1);self.assertEqual(second["result"]["visible_to_sean"],1);self.assertEqual(self.looked[-1],7)
    def test_same_company_stronger_second_candidate_gets_only_lookup(self):
        self.partial_criteria.add((5, 4))
        self.people[6]["organization"] = self.people[5]["organization"].copy()
        self.pages = [self.people[5], self.people[6]]
        job = self.run_goal(2)
        self.assertEqual(self.researched, [5, 6])
        self.assertEqual(self.looked, [6])
        self.assertEqual(job["result"]["visible_to_sean"], 1)
        self.assertEqual(job["result"]["outreach_held"], 1)
        self.assertEqual(job["result"]["lookups_attempted"], 1)

    def test_budget_pauses_with_exact_shortfall(self):
        j=self.run_goal(500,email_lookup_limit=1);self.assertEqual(j["status"],"paused",j)
        self.assertEqual(j["result"]["remaining"],"500");self.assertEqual(self.looked,[1]);self.assertIn("limit",j['error'])
    def test_hundred_verified_across_multiple_pages(self):
        # All names, IDs, and receipts are disposable fixtures.
        serial=lambda n: chr(97+(n//26)%26)+chr(97+n%26)
        goal=int(os.environ.get("CHIVES_TEST_GOAL","100"))
        for n in range(len(self.people),goal+12):
            self.people.append(dict(id=f"{n:024x}",name="Riley Example"+serial(n),title="Owner",
                organization=dict(name=f"Fixture Studio {n}",primary_domain=f"fixturestudio{n}.com",website_url=f"https://fixturestudio{n}.com")))
        self.pages=self.people[1:];j=self.run_goal(goal)
        self.assertEqual((j["status"],j["completed"],j["total"]),("completed",goal,goal),j)
        self.assertEqual(j["result"]["sourced"],goal+4)
        self.assertEqual(self.paid_search,list(range(1,(goal+28)//25+1)))
        if self.adapter:
            _,v=self.transport("view","",{});self.assertEqual(len(v["ids"]),goal)
            self.assertEqual(len(set(v["names"]) & {p["name"] for p in self.people}),goal);self.assertFalse(v["unmasked"])
    def test_empty_search_and_zero_limit(self):
        self.pages=[];j=self.run_goal(100);self.assertEqual(j["status"],"paused",j);self.assertIn("exhausted",j["error"]);self.assertEqual(self.looked,[])
        self.assertEqual(self.post(50,email_lookup_limit=0).status_code,422)
    def test_qualified_resume_only_records_never_start_full_cycle_email(self):
        model = threshold_qual.init_config.return_value["client"]
        original = model.responses.create.side_effect
        def resume_only(**kwargs):
            response = original(**kwargs)
            response.content["outreach_evidence_status"] = "resume_only"
            return response
        model.responses.create.side_effect = resume_only
        result = self.run_goal(1)
        self.assertEqual(result["status"], "paused")
        self.assertEqual(self.looked, [])
        self.assertEqual(result["result"]["lookups_attempted"], 0)
        self.assertGreater(result["result"]["outreach_held"], 0)
        rows = [json.loads(x) for x in (self.folder / 'leads.jsonl').read_text().splitlines()]
        self.assertTrue(any(r.get('qualification_status') == 'qualified' and r.get('outreach_priority') == 'review' for r in rows))
    def test_target_and_consent(self):
        for n in (1,10,50,100,500,10**21):self.assertEqual(JobRequest(action="full_cycle",target=n).target,str(n))
        for n in (0,-1,1.5,True,"1e2",""):
            self.assertEqual(self.post(n).status_code,422)
        self.assertEqual(self.client.post(self.url+"/jobs",json={"action":"full_cycle","target":"100"},headers={"Idempotency-Key":"unconfirmed"}).status_code,422)
        self.assertEqual(self.looked,[]);self.assertEqual(self.paid_search,[])
