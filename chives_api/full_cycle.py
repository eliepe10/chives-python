"""One confirmed job for one cohort. Only the hosted Sean reconciler can assign."""
import hashlib
import json
import re
import time
from campaigns import load_filter_segments
from lead_regulator import load_leads, save_leads
from email_delivery import EmailBudget, ensure_work_email
from connectors import chives_python_connector as device
from research_contract import ResearchResultError
import source_leads
import threshold_qual

CAMPAIGN = "Write_your_book_config"
FIELDS = ("first_name", "last_name", "last_name_obfuscated", "name", "title", "company", "company_name",
          "organization", "organization_id", "linkedin_url", "industry")
FLAGS = ("suppressed", "unsubscribed", "opted_out", "do_not_contact", "existing_contact", "local_holdout",
         "is_suppressed", "email_unsubscribed")


def blocked(row):
    def flagged(o):
        return isinstance(o, dict) and (o.get("skipReason") or o.get("skip_reason") or
               any(str(o.get(k, "")).lower() in {"true","yes","1","suppressed","opted_out"} for k in FLAGS))
    return flagged(row) or flagged(row.get("contact"))


def ids(row):
    if not isinstance(row, dict):
        return set()
    return {str(row[k]).lower() for k in ("id", "apollo_id", "person_id") if re.fullmatch(r"[0-9a-fA-F]{24}",str(row.get(k,"")))}


class DeliveryUnavailable(RuntimeError):
    pass


class HostedGoal:
    def __init__(self, goal, target):
        self.goal, self.target = goal, str(target)
        try:
            self.key = device.KEY.read_text().strip()
        except OSError as exc:
            raise DeliveryUnavailable("The Python process cannot read the existing paired connector. No more work was started.") from exc

    def receipt(self, operation, people=()):
        try:
            status, info = device.host("goal-"+operation,self.key,{"campaign":CAMPAIGN,"goal":self.goal,"target":self.target,"ids":list(people)})
            if status==200 and info.get("goal")==self.goal and info.get("target")==self.target and type(info.get("visible")) is int and 0<=info["visible"]<=int(self.target) and isinstance(info.get("granted"),list) and set(info["granted"])<=set(people):
                return info
        except (ValueError, OSError, TypeError):
            pass
        raise DeliveryUnavailable("Hostinger could not confirm Sean’s delivery receipt. No further provider work was started.")

    def sync(self, path):
        # Read-only to providers. Another connector sync can briefly supersede a transfer.
        for attempt in range(3):
            try:
                if device.sync_once(self.key,path): return
            except (OSError,ValueError,KeyError,OverflowError):
                pass
            if attempt<2: time.sleep(1+attempt)
        raise DeliveryUnavailable("Sean’s workspace has not acknowledged the saved roster. No further provider work was started.")


def full_cycle(worker, job, folder):
    payload, store = job["payload"], worker.store
    target=int(payload["target"])
    if job["campaign"]!=CAMPAIGN or payload.get("confirm_live") is not True or target<1:
        raise ValueError("Full Cycle requires Sean’s campaign, confirmation, and a positive verified-delivery target.")
    segments=load_filter_segments(folder)
    if payload.get("segment") is not None:
        segments={payload["segment"]:segments[payload["segment"]]}
    roster=folder/"leads.jsonl"
    budget=EmailBudget(payload["email_lookup_limit"])
    counts=dict(sourced=0,added=0,researched=0,qualified=0,verified=0,held=0,skipped=0,search_requests=0,outreach_held=0)
    visible=0; holds=[]
    def checkpoint(stage, reason=None):
        state={**counts,"target":str(target),"visible_to_sean":visible,"remaining":str(max(0,target-visible)),
               "stage":stage,"lookups_attempted":budget.used,"held_receipt_count":len(holds)}
        if reason: state["reason"]=reason
        store.cycle_progress(job["id"],visible,target if target < 2**63 else 0,state)
        return state
    checkpoint("checking_hosted_delivery")
    if budget.exhausted:
        return checkpoint("paused","Email lookups are paused. No provider calls started.")
    try:
        host=HostedGoal(job["id"],target)
        visible=host.receipt("open")["visible"]
        if roster.is_file():
            # Reconcile older eligible records before credits are consumed. Only IDs claimed by
            # this goal after its baseline can ever count.
            host.sync(roster)
        config=threshold_qual.init_config(folder)
        queue=list(segments)
        cache={}
        while visible<target and queue:
            if worker.stopping.is_set(): raise InterruptedError()
            visible=host.receipt("status")["visible"]
            if visible>=target:break
            if budget.exhausted: return checkpoint("paused","The saved email lookup limit was reached before the goal. No more provider calls.")
            segment=queue.pop(0)
            filters=segments[segment]
            key=hashlib.sha256(json.dumps([job["campaign"],segment,filters],sort_keys=True).encode()).hexdigest()
            pos=store.cycle_offset(key)
            if pos>=25*500:continue
            width=min(25,target-visible)
            if budget.limit is not None:
                width=min(width,budget.limit-budget.used)
            page_no=pos//25+1; start=pos%25
            if (segment,page_no) not in cache:
                checkpoint("sourcing")
                cache[segment,page_no]=source_leads.search_apollo(filters,page=page_no,per_page=25)[:25]
                counts["search_requests"]+=1
            page=cache[segment,page_no]
            batch=page[start:start+width]
            if not batch: continue
            counts["sourced"]+=len(batch)
            rows=load_leads(roster); index={}
            for r in rows:
                aliases={v[7:].lower() for v in (r.get("_regulator_identifiers") or []) if isinstance(v,str) and re.fullmatch(r"apollo:[0-9a-fA-F]{24}",v)}
                for identifier in ids(r)|aliases: index.setdefault(identifier,[]).append(r)
            cohort={}; added_here=0
            for candidate in batch:
                keys=ids(candidate)
                if len(keys)!=1 or blocked(candidate): counts["skipped"]+=1;continue
                aid,=keys; match=index.get(aid,[])
                if aid in cohort or len(match)>1 or match and (ids(match[0])!={aid} or blocked(match[0]) or match[0].get("research_hold") or match[0].get("qualification_status","pending") not in ("qualified","pending")):
                    counts["skipped"]+=1;continue
                if match:
                    cohort[aid]=match[0]
                else:
                    row={k:candidate[k] for k in FIELDS if k in candidate}
                    row.update(id=aid,apollo_id=aid,qualification_status="pending")
                    rows.append(row);cohort[aid]=row;index[aid]=[row];counts["added"]+=1;added_here+=1
            if added_here:
                save_leads(roster,rows)
            allow=host.receipt("claim",cohort)["granted"]
            counts["skipped"]+=len(cohort)-len(allow)
            for aid in allow:
                if worker.stopping.is_set():raise InterruptedError()
                row=cohort[aid]
                if row.get("qualification_status","pending")=="pending":
                    checkpoint("researching")
                    try:
                        threshold_qual.research_lead(row,{k:v for k,v in config.items() if k!="email_budget"})
                        counts["researched"]+=1
                    except ResearchResultError as exc:
                        counts["held"]+=1;holds.append(exc.response_file);continue
            # Let all granted candidates compete before a lookup locks a company.
            assessed = load_leads(roster) if allow else []
            for aid in allow:
                if worker.stopping.is_set():raise InterruptedError()
                found=[r for r in assessed if aid in ids(r)]
                if len(found)!=1 or found[0].get("research_hold") or blocked(found[0]):continue
                r=found[0]
                if r.get("qualification_status")!="qualified" or (r.get("qualification") or {}).get("qualification_status")!="qualified":continue
                counts["qualified"]+=1
                checkpoint("enriching")
                email_result = ensure_work_email(folder,r,budget)
                if email_result.get("status") == "verified": counts["verified"] += 1
                if email_result.get("status") == "outreach_review": counts["outreach_held"] += 1
                if budget.blocked: break
            # Never claim delivery locally or purchase the next portion until Hostinger acknowledges.
            checkpoint("confirming_client_visibility")
            if roster.is_file(): host.sync(roster)
            visible=host.receipt("status")["visible"]
            if not budget.blocked: store.cycle_advance(key,pos,pos+len(batch))
            if visible>=target: break
            if budget.blocked:return checkpoint("paused",budget.blocked)
            if start+len(batch)<len(page) or len(page)==25:
                queue.append(segment)
            if start+len(batch)>=len(page): cache.pop((segment,page_no),None)
        if visible>=target:return checkpoint("goal_reached")
        if budget.exhausted: return checkpoint("paused","The saved email lookup limit was reached before the goal. No more provider calls.")
        return checkpoint("paused","The selected Apollo search results were exhausted before enough qualified people were visible to Sean.")
    except DeliveryUnavailable as exc:
        return checkpoint("paused",str(exc))
