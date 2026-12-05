"""One durable job worker; provider calls never run in HTTP handlers."""

import threading

from campaigns import load_filters
from lead_regulator import load_leads, regulate_leads
from qualification import score_saved_response
from research_contract import ResearchResultError
import source_leads
import threshold_qual
from .settings import campaign_path, response_path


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
        except ResearchResultError as exc:
            # This is our validation message, never a raw provider exception.
            import os
            message = str(exc)
            for key, value in os.environ.items():
                if len(value) >= 4 and any(word in key.upper() for word in ("KEY", "TOKEN", "PASSWORD", "SECRET")):
                    message = message.replace(value, "[redacted]")
            self.store.finish(job["id"], "failed", error=message[:1500])
            print(f'DEV: api_worker says: "Job {job["id"]} needs saved-response review. No research retry started."')
        except Exception as exc:
            # Provider exceptions can contain credentials or raw request data.
            # Report the class, not its potentially sensitive message.
            print(f'DEV: api_worker says: "Job {job["id"]} failed ({type(exc).__name__}). Existing results are preserved."')
            self.store.finish(job["id"], "failed", error=f"{type(exc).__name__}: job could not finish. Check server configuration and saved responses before retrying.")
        else:
            self.store.finish(job["id"], "completed", result=result)
            print(f'DEV: api_worker says: "Job {job["id"]} finished. Results are saved."')
        return True

    def execute(self, job):
        folder = campaign_path(self.settings.campaign_root, job["campaign"])
        payload = job["payload"]
        path = folder / "leads.jsonl"
        action = job["action"]
        if action == "import":
            return regulate_leads(path, incoming_leads=payload["leads"])
        if action == "regulate":
            return regulate_leads(path)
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
        if not selected:
            return {"processed": 0, "decisions": []}
        config = threshold_qual.init_config(folder)
        decisions = []
        for lead in selected:
            if self.stopping.is_set():
                raise InterruptedError()
            threshold_qual.research_lead(lead, config)
            identity = lead.get("id") or lead.get("apollo_id")
            for current in load_leads(path):
                if (identity is not None and str(identity) in {str(current.get("id")), str(current.get("apollo_id"))}) or (identity is None and current.get("name") == lead.get("name")):
                    decisions.append({"lead_id": identity, "name": current.get("name"), "score": current.get("qualification_score"), "status": current.get("qualification_status")})
                    break
            self.store.progress(job["id"], len(decisions), len(selected))
        return {"processed": len(decisions), "decisions": decisions}
