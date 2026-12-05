"""One durable job worker; provider calls never run in HTTP handlers."""

import os
import threading

from campaigns import load_filters
from lead_regulator import load_leads, regulate_leads
from qualification import score_saved_response
from research_contract import ResearchResultError
from email_delivery import EmailBudget, EmailDeliveryBlocked, enrich_saved_qualified
import source_leads
import threshold_qual
from .settings import campaign_path, response_path


def safe_validation_message(exc):
    message = str(exc)
    for key, value in os.environ.items():
        if len(value) >= 4 and any(word in key.upper() for word in ("KEY", "TOKEN", "PASSWORD", "SECRET")):
            message = message.replace(value, "[redacted]")
    return message[:1500]


class Worker:
    def __init__(self, store, settings):
        self.store = store
        self.settings = settings
        self.stopping = threading.Event()
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self.loop, name="chives-jobs", daemon=True)
        self.thread.start()
        print('DEV: api_worker says: "Job worker is awake. Provider calls wait for an explicit job."')

    def close(self):
        self.stopping.set()
        if self.thread:
            self.thread.join(timeout=190)

    def loop(self):
        while not self.stopping.is_set():
            if not self.run_once():
                self.stopping.wait(0.5)

    def run_once(self):
        job = self.store.claim()
        if job is None:
            return False
        print(f'DEV: api_worker says: "Starting {job["action"]} job {job["id"]}."')
        try:
            result = self.execute(job)
        except InterruptedError:
            self.store.finish(job["id"], "interrupted", error="Worker stopped between leads. Saved results remain available; no automatic retry.")
        except EmailDeliveryBlocked as exc:
            self.store.finish(job["id"], "failed", error=str(exc))
        except ResearchResultError as exc:
            # This is our validation message, never a raw provider exception.
            self.store.finish(job["id"], "failed", error=safe_validation_message(exc))
            print(f'DEV: api_worker says: "Job {job["id"]} needs saved-response review. No research retry started."')
        except Exception as exc:
            # Provider exceptions can contain credentials or raw request data.
            # Report the class, not its potentially sensitive message.
            print(f'DEV: api_worker says: "Job {job["id"]} failed ({type(exc).__name__}). Existing results are preserved."')
            self.store.finish(job["id"], "failed", error=f"{type(exc).__name__}: job could not finish. Check server configuration and saved responses before retrying.")
        else:
            if job["action"] in {"full_cycle", "enrich_backlog"} and result.get("stage")=="paused":
                self.store.finish(job["id"], "paused", result=result, error=result["reason"])
                return True
            holds = result.get("research_holds", []) if isinstance(result, dict) else []
            if holds:
                status = "completed_with_holds" if result["scored"] else "failed"
                if job["action"] == "full_cycle":
                    status = "completed_with_holds"
                summary = (f'{result["scored"]} scored; {len(holds)} held for offline review. '
                           + holds[0].get("message", "The original response is retained. No automatic paid retry."))
                self.store.finish(job["id"], status, result=result, error=summary[:1500])
            else:
                self.store.finish(job["id"], "completed", result=result)
            print(f'DEV: api_worker says: "Job {job["id"]} finished. Results are saved."')
        return True

    def execute(self, job):
        folder = campaign_path(self.settings.campaign_root, job["campaign"])
        payload = job["payload"]
        path = folder / "leads.jsonl"
        action = job["action"]
        if action == "enrich_backlog":
            from .email_backlog import enrich_backlog
            return enrich_backlog(self, job)
        if action == "full_cycle":
            from .full_cycle import full_cycle
            return full_cycle(self, job, folder)
        if action == "import":
            return regulate_leads(path, incoming_leads=payload["leads"])
        if action == "regulate":
            return regulate_leads(path)
        if action == "enrich":
            if payload.get("confirm_live") is not True:
                raise ValueError("Live enrichment was not confirmed.")
            regulate_leads(path)
            budget = EmailBudget(payload.get("email_lookup_limit"))
            emails = enrich_saved_qualified(folder, budget, max_records=payload["limit"])
            self.store.progress(job["id"], len(emails), len(emails))
            if budget.blocked:
                raise EmailDeliveryBlocked(budget.blocked + " Saved research is preserved. No further provider requests were sent in this job.")
            return {"processed": len(emails), "email_enrichment": emails, "lookups_attempted": budget.used}
        if action == "source":
            if payload.get("confirm_live") is not True:
                raise ValueError("Live sourcing was not confirmed.")
            load_leads(path)  # Check storage before requesting new candidates.
            records = source_leads.search_apollo(load_filters(folder, payload.get("segment")), per_page=payload["per_page"])
            return regulate_leads(path, incoming_leads=records)
        if action == "score":
            regulate_leads(path)
            return score_saved_response(folder, load_leads(path), response_path(folder, payload["response_file"]), lead_id=payload.get("lead_id"))
        if action != "research" or payload.get("confirm_live") is not True:
            raise ValueError("Unknown action or live research was not confirmed.")
        regulate_leads(path)
        selected = threshold_qual.select_research_leads(load_leads(path), payload["limit"], payload.get("lead_id"))
        self.store.progress(job["id"], 0, len(selected))
        budget = EmailBudget(payload.get("email_lookup_limit"))
        if not selected:
            emails = enrich_saved_qualified(folder, budget, max_records=payload["limit"])
            if budget.blocked:
                raise EmailDeliveryBlocked(budget.blocked + " Saved research is preserved. No further provider requests were sent in this job.")
            return {"processed": 0, "decisions": [], "email_enrichment": emails}
        config = threshold_qual.init_config(folder)
        config["email_budget"] = budget
        decisions, holds = [], []
        for index, lead in enumerate(selected, 1):
            if self.stopping.is_set():
                raise InterruptedError()
            identity = lead.get("id") or lead.get("apollo_id")
            try:
                threshold_qual.research_lead(lead, config)
            except ResearchResultError as exc:
                # One completed provider response failed validation for this person only.
                # The request input now owns a durable hold. All other errors still stop.
                holds.append({"lead_id": identity, "response_file": exc.response_file,
                              "message": safe_validation_message(exc)})
                self.store.progress(job["id"], index, len(selected))
                continue
            for current in load_leads(path):
                if (identity is not None and str(identity) in {str(current.get("id")), str(current.get("apollo_id"))}) or (identity is None and current.get("name") == lead.get("name")):
                    decisions.append({"lead_id": identity, "name": current.get("name"), "score": current.get("qualification_score"), "status": current.get("qualification_status"),
                                      "email_status": current.get("email_status"), "email_enrichment": current.get("email_enrichment")})
                    break
            self.store.progress(job["id"], index, len(selected))
            if budget.blocked:
                raise EmailDeliveryBlocked(budget.blocked + " Saved research is preserved. No further provider requests were sent in this job.")
        if holds:
            return {"processed": len(selected), "scored": len(decisions), "decisions": decisions,
                    "research_holds": holds, "email_enrichment": [], "lookups_attempted": budget.used}
        emails = enrich_saved_qualified(folder, config.get("email_budget", EmailBudget(0)),
                                       exclude={lead.get("id") or lead.get("apollo_id") for lead in selected},
                                       max_records=max(0, payload["limit"] - budget.used))
        if budget.blocked:
            raise EmailDeliveryBlocked(budget.blocked + " Saved research is preserved. No further provider requests were sent in this job.")
        return {"processed": len(decisions), "decisions": decisions, "email_enrichment": emails}
