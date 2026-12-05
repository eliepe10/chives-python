"""Email-only work on the hosted inventory; never import or research its leads."""

import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import tempfile

from connectors import chives_python_connector as device
import source_leads

CAMPAIGN = "Write_your_book_config"
STATES = {"open", "completed", "stopped", "paused"}
OUTCOMES = {"verified", "unavailable", "held"}


class BacklogUnavailable(RuntimeError):
    pass


def private_json(path, value):
    """Commit private intent before spending, and result before acknowledging."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            name = handle.name
            os.fchmod(handle.fileno(), 0o600)
            json.dump(value, handle, ensure_ascii=False, allow_nan=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    finally:
        if name:
            Path(name).unlink(missing_ok=True)


def subset(value, fields):
    return {key: value[key] for key in fields.split() if key in value} if isinstance(value, dict) else {}


def provider_projection(person):
    """Preserve verification negatives while excluding unrelated contact data."""
    if person is None:
        return None
    if not isinstance(person, dict):
        raise ValueError("Unexpected provider person")
    def checked_flags(value):
        if not isinstance(value, dict):
            raise ValueError("Unexpected provider verification object")
        for field in ("email_domain_catchall", "email_from_customer", "email_unsubscribed",
                      "revealed_for_current_team", "free_domain"):
            if value.get(field) is not None and type(value[field]) is not bool:
                raise ValueError("Unexpected provider verification flag")

    checked_flags(person)
    contact = person.get("contact")
    if contact is not None:
        checked_flags(contact)
    for value, field in ((person, "employment_history"), (person, "personal_emails"),
                         (contact or {}, "contact_emails")):
        if value.get(field) is not None and not isinstance(value[field], list):
            raise ValueError("Unexpected provider verification list")
    for item in (contact or {}).get("contact_emails") or []:
        checked_flags(item)
    if any(not isinstance(item, str) for item in person.get("personal_emails") or []):
        raise ValueError("Unexpected personal email format")
    flags = ("email email_status email_domain_catchall email_domain_catchall_verdict email_from_customer "
             "email_unsubscribed extrapolated_email_confidence revealed_for_current_team match_confidence "
             "free_domain opted_out do_not_contact suppressed unsubscribed is_suppressed skipReason skip_reason")
    result = subset(person, "id name first_name last_name linkedin_url organization_id contact_id " + flags)
    result["organization"] = subset(person.get("organization"), "id name primary_domain website_url")
    result["employment_history"] = [subset(item, "current organization_id organization_name")
                                    for item in person.get("employment_history") or []
                                    if isinstance(item, dict) and item.get("current") is True]
    result["contact"] = subset(contact, "id person_id organization_id organization_name name " + flags)
    result["contact"]["contact_emails"] = [subset(item, flags + " free_domain")
                                            for item in (contact.get("contact_emails") or []) if isinstance(item, dict)] if isinstance(contact, dict) else []
    addresses = {str(item or "").strip().lower() for item in (
        result.get("email"), result["contact"].get("email"),
        *(item.get("email") for item in result["contact"]["contact_emails"]))}
    result["personal_emails"] = [item for item in person.get("personal_emails") or []
                                if isinstance(item, str) and item.strip().lower() in addresses]
    if len(json.dumps(result, ensure_ascii=False, allow_nan=False).encode()) > 24000:
        raise ValueError("Provider verification projection too large")
    return result


class Bridge:
    def __init__(self):
        try:
            self.key = device.KEY.read_text().strip()
        except OSError as exc:
            raise BacklogUnavailable("The paired iMac credential is unavailable. No lookup was started.") from exc

    def call(self, operation, body):
        try:
            status, result = device.host("email-" + operation, self.key, body)
        except (OSError, ValueError, TypeError, HTTPException) as exc:
            raise BacklogUnavailable("The dashboard connection could not confirm this email batch. Saved receipts are retained.") from exc
        if status != 200 or not isinstance(result, dict) or result.get("job_id") != body["job_id"]:
            raise BacklogUnavailable("The dashboard did not acknowledge this email batch. No automatic paid retry was made.")
        return result

    def complete(self, body):
        # Retrying the identical acknowledgement cannot spend another credit.
        for attempt in range(2):
            try:
                result = self.call("complete", body)
                if (result.get("id") != body["id"] or result.get("token") != body["token"]
                        or result.get("outcome") not in OUTCOMES):
                    raise BacklogUnavailable("Invalid email completion acknowledgement. Receipt retained.")
                return result
            except BacklogUnavailable:
                if attempt:
                    raise


def completion(ledger, root):
    if ledger.get("completion"):
        return ledger["completion"]
    person, outcome = None, "held"
    reason = ledger.get("reason") or "The previous lookup was interrupted. No automatic paid repeat was made."
    receipt = root / "response.json"
    if receipt.is_file():
        try:
            data = json.loads(receipt.read_text(encoding="utf-8"))
            person = provider_projection(data["person"])
            outcome = "verified" if person is not None else "unavailable"
            reason = "Provider response retained; the dashboard independently checks identity and work-email verification."
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            reason = "The saved response needs private review. No automatic paid repeat was made."
    return {"campaign": CAMPAIGN, "job_id": ledger["job_id"], "id": ledger["candidate"]["id"],
            "token": ledger["candidate"]["token"], "outcome": outcome, "person": person, "reason": reason}


def acknowledge(bridge, root, ledger):
    body = completion(ledger, root)
    ledger["completion"] = body
    private_json(root / "intent.json", ledger)
    ack = bridge.complete(body)
    ledger["acknowledged"] = ack
    private_json(root / "intent.json", ledger)
    return ack


def valid_candidate(value):
    if not isinstance(value, dict):
        return False
    for key in ("id", "token", "name", "company"):
        if not isinstance(value.get(key), str) or not value[key].strip() or len(value[key]) > 500:
            return False
    return value.get("apollo") in (None, "") or (
        isinstance(value["apollo"], str) and re.fullmatch(r"[a-fA-F0-9]{24}", value["apollo"]) is not None)


def enrich_backlog(worker, job):
    """A host reservation owns eligibility; a private ledger owns paid attempts."""
    from .settings import campaign_path
    from outreach_policy import email_lock
    folder = campaign_path(worker.settings.campaign_root, job["campaign"])
    with email_lock(folder):
        return _enrich_backlog(worker, job, folder)


def _enrich_backlog(worker, job, folder):
    from outreach_policy import load_policy, hosted_row, authorize
    policy = load_policy(folder)
    if policy is None:
        raise ValueError("Hosted backlog requires its configured campaign outreach policy.")
    payload = job["payload"]
    if job["campaign"] != CAMPAIGN or payload.get("confirm_live") is not True:
        raise ValueError("Hosted email backlog requires Sean's campaign and live confirmation.")
    limit, cap = payload["limit"], payload.get("email_lookup_limit")
    if type(limit) is not int or limit < 1 or cap is not None and (type(cap) is not int or cap < 1):
        raise ValueError("Use a positive email batch size and an enabled lookup limit.")
    base = Path(worker.settings.state_dir) / "hosted_email_receipts"
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    bridge = Bridge()
    common = {"campaign": CAMPAIGN, "job_id": job["id"]}
    counts = {"processed": 0, "verified": 0, "unavailable": 0, "held": 0,
              "lookups_attempted": 0, "recovered_receipts": 0, "visible_to_sean": 0, "limit": limit}

    def checkpoint(stage, reason=None):
        result = {**counts, "stage": stage}
        if reason:
            result["reason"] = reason
        worker.store.cycle_progress(job["id"], counts["processed"], limit, result)
        return result

    def finish(stage, reason=None):
        status = bridge.call("status", common)
        if type(status.get("visible_to_sean")) is not int or status["visible_to_sean"] < 0:
            raise BacklogUnavailable("The dashboard could not confirm the final delivery count.")
        counts["visible_to_sean"] = status["visible_to_sean"]
        return checkpoint(stage, reason)

    print('DEV: email_backlog says: "Existing dashboard leads only. Research gets the day off."')
    try:
        # Finish acknowledgements left by a browser disconnect or worker restart.
        # Even an intent without a response becomes held rather than a paid retry.
        for path in sorted(base.glob("*/intent.json")):
            ledger = json.loads(path.read_text(encoding="utf-8"))
            if not ledger.get("acknowledged"):
                acknowledge(bridge, path.parent, ledger)
                counts["recovered_receipts"] += 1
        opened = bridge.call("open", {**common, "limit": limit, "email_lookup_limit": cap, "confirm_live": True,
                                      "outreach_policy": {k: policy[k] for k in ("id", "version", "sha256")}})
        if opened.get("state") not in STATES or opened.get("limit") != limit or opened.get("email_lookup_limit") != cap:
            raise BacklogUnavailable("Email batch settings were not confirmed. No lookup was started.")
        checkpoint("running")
        seen = set()
        while counts["processed"] < limit:
            if worker.stopping.is_set():
                return checkpoint("paused", "Python stopped between leads. Existing receipts are retained.")
            if cap is not None and counts["lookups_attempted"] >= cap:
                return finish("paused", "The saved email lookup limit was reached.")
            reply = bridge.call("next", common)
            if reply.get("state") not in STATES:
                raise BacklogUnavailable("Unexpected email batch state. No further lookup was started.")
            candidate = reply.get("candidate")
            if reply["state"] != "open" or candidate is None:
                if candidate is not None:
                    raise BacklogUnavailable("A closed email batch returned a candidate. No lookup was started.")
                return finish("completed" if reply["state"] == "completed" else "paused",
                                  "No eligible unattempted leads remain." if reply["state"] == "completed" else "The dashboard paused or stopped this batch.")
            if not valid_candidate(candidate) or candidate["id"] in seen:
                raise BacklogUnavailable("The dashboard returned an invalid or repeated reservation. No further lookup was started.")
            seen.add(candidate["id"])
            from qualification import _company_key, _text_key
            identity = {"company": _company_key(candidate["company"])}
            if candidate.get("apollo"):
                identity["apollo"] = candidate["apollo"].lower()
            else:
                identity["name"] = _text_key(candidate["name"])
            digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
            root = base / digest
            intent = root / "intent.json"
            old = json.loads(intent.read_text(encoding="utf-8")) if intent.exists() else None
            if old:
                # A new reservation for the same identity reuses the same provider
                # receipt (or held intent). It must never cause another paid call.
                old_body = completion(old, root)
                ledger = {"job_id": job["id"], "candidate": candidate,
                          "completion": {**old_body, **common, "id": candidate["id"], "token": candidate["token"]}}
                private_json(intent, ledger)
                counts["recovered_receipts"] += 1
            else:
                ledger = {"job_id": job["id"], "candidate": candidate}
                try:
                    approved = hosted_row(candidate, policy)
                    authorization = authorize(folder, approved, owner="backlog:" + candidate["id"],
                                              job_id=job["id"], reservation_token=candidate["token"])
                except (ValueError, KeyError, TypeError) as exc:
                    ledger["reason"] = "Campaign outreach evidence or primary-company selection requires review. No paid request was made."
                    ledger["outreach_blocked"] = True
                    if getattr(exc, "global_block", False):
                        ledger["provider_block"] = True
                if not ledger.get("outreach_blocked"):
                    ledger["attempt_started"] = True
                private_json(intent, ledger)
                if not ledger.get("outreach_blocked"):
                    counts["lookups_attempted"] += 1
                    checkpoint("running")
                    try:
                        source_leads.fetch_enrichment(candidate.get("apollo") or None, name=candidate["name"],
                                                      organization_name=candidate["company"], receipt_path=root / "response.json",
                                                      authorization=authorization)
                    except source_leads.ApolloEnrichmentError as exc:
                        ledger["reason"] = f"Apollo enrichment returned HTTP {exc.status_code}. Check the enrichment key, account access or credits."
                        ledger["provider_block"] = True
                    except Exception:
                        ledger["reason"] = "The email lookup did not finish safely. Receipt retained; no automatic paid retry."
                        ledger["provider_block"] = True
                private_json(intent, ledger)
            ack = acknowledge(bridge, root, ledger)
            counts["processed"] += 1
            counts[ack["outcome"]] += 1
            print(f'DEV: email_backlog says: "Dashboard email result: {ack["outcome"]}."')
            checkpoint("running")
            if ledger.get("provider_block"):
                return finish("paused", ledger["reason"])
        return finish("completed")
    except (BacklogUnavailable, OSError, ValueError, KeyError, TypeError):
        return checkpoint("paused", "Dashboard connection or saved receipt needs review. No automatic paid retry was made.")
