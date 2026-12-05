"""Bounded, persistent Apollo email lookups for research-qualified leads."""

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from uuid import uuid4

from lead_regulator import load_leads, save_leads
import source_leads
from outreach_policy import email_lock, load_policy, refresh, eligible, authorize, strengthen_claim, OutreachBlocked


class EmailDeliveryBlocked(RuntimeError):
    """A safe, actionable message for a provider/account block."""


def enrichment_key_present():
    return bool(os.environ.get("APOLLO_ENRICHMENT_API_KEY", "").strip()
                or os.environ.get("APOLLO_API_KEY", "").strip())


@dataclass
class EmailBudget:
    limit: int | None = None
    used: int = 0
    blocked: str | None = None

    @classmethod
    def from_env(cls):
        try:
            value = os.environ.get("CHIVES_EMAIL_MAX_LOOKUPS_PER_JOB", "").strip()
            limit = int(value) if value else None
        except ValueError as exc:
            raise ValueError("CHIVES_EMAIL_MAX_LOOKUPS_PER_JOB must be blank or a nonnegative integer.") from exc
        if limit is not None and limit < 0:
            raise ValueError("CHIVES_EMAIL_MAX_LOOKUPS_PER_JOB must be nonnegative.")
        return cls(limit)

    @property
    def exhausted(self):
        return self.limit is not None and self.used >= self.limit


def ensure_work_email(campaign_dir, lead, budget):
    """Try once per qualified person; preserve scoring if email is unavailable."""
    with email_lock(campaign_dir):
        return _ensure_work_email(campaign_dir, lead, budget)


def _ensure_work_email(campaign_dir, lead, budget):
    path = Path(campaign_dir) / "leads.jsonl"
    records = load_leads(path)
    identity = lead.get("id") or lead.get("apollo_id")
    matches = [index for index, row in enumerate(records) if (
        identity is not None and str(identity) in {str(row.get("id")), str(row.get("apollo_id"))}
    ) or (identity is None and row.get("name") == lead.get("name"))]
    if len(matches) != 1:
        raise ValueError("Email lookup must match exactly one saved campaign lead.")
    row = records[matches[0]]
    if row.get("qualification_status") != "qualified":
        print('DEV: email_delivery says: "Research has not qualified this person. No email credits used."')
        return {"status": "not_qualified", "attempts": 0}
    policy = load_policy(campaign_dir)
    if policy:
        refresh(campaign_dir, records, policy)
        save_leads(path, records)
        if not eligible(row, policy):
            print('DEV: email_delivery says: "Outreach is held for evidence or primary-contact review. Zero email credits used."')
            return {"status": "outreach_review", "attempts": 0, "outreach_priority": row["outreach_priority"],
                    "message": "Paid email requires current prioritize evidence and the company's primary contact."}
    previous = row.get("email_enrichment") or {}
    if not isinstance(previous, dict):
        previous = {}
    retryable_rejection = previous.get("http_status") in {401, 402, 403, 429}
    attempted = isinstance(previous.get("attempts"), int) and previous["attempts"] > 0
    apollo_id = next((str(row[k]) for k in ("apollo_id", "person_id", "id")
                      if row.get(k) and re.fullmatch(r"[0-9a-fA-F]{24}", str(row[k]))), None)
    checked = None
    if attempted:
        try:
            receipt = (Path(campaign_dir) / previous["response_file"]).resolve()
            if not receipt.is_relative_to((Path(campaign_dir) / "research_results").resolve()):
                raise ValueError("Invalid receipt location")
            saved = json.loads(receipt.read_text(encoding="utf-8"))
            identity_data = row["qualification"]["research"]["prospect_identity"]
            if identity_data["identity_verification_status"] != "verified":
                raise ValueError("Research identity is not verified")
            checked = source_leads.verified_work_person(
                saved["person"], person_id=apollo_id, name=identity_data["name"],
                organization_name=identity_data["current_company"], employer_organization=row.get("organization"))
            if previous.get("status") == "verified":
                if checked and checked["email"] == row.get("email") and row.get("email_status") == "verified":
                    print('DEV: email_delivery says: "Saved verification receipt matches. No repeated email lookup."')
                    return previous
                checked = None
        except (OSError, ValueError, KeyError, TypeError):
            checked = None
    # Imported flags alone are not proof that this workflow obtained a matching
    # email. Keep the address for review, but do not let stale verification
    # flags pass the hosted delivery checks while a lookup is pending/failed.
    if row.get("email_status") == "verified":
        row.setdefault("_email_previous_status", row["email_status"])
        row["email_status"] = "unverified"
    contact = row.get("contact")
    if isinstance(contact, dict):
        if contact.get("email_status") == "verified":
            contact.setdefault("_email_previous_status", "verified")
            contact["email_status"] = "unverified"
        for email in contact.get("contact_emails") or []:
            if isinstance(email, dict) and email.get("email_status") == "verified":
                email.setdefault("_email_previous_status", "verified")
                email["email_status"] = "unverified"

    def store(status, message, *, attempts=0, receipt=None, http_status=None):
        result = {"status": status, "message": message, "attempts": attempts,
                  "updated_at": datetime.now(timezone.utc).isoformat()}
        if receipt:
            result["response_file"] = receipt
        if http_status is not None:
            result["http_status"] = http_status
        row["email_enrichment"] = result
        save_leads(path, records)
        print(f'DEV: email_delivery says: "Email step: {status}."')
        return result

    def save_verified(person, receipt, attempts):
        row["email"] = person["email"]
        row["email_status"] = "verified"
        row["apollo_id"] = person["id"]
        row["organization"] = person["organization"]
        for field in ("email_domain_catchall", "email_domain_catchall_verdict", "match_confidence", "email_unsubscribed", "email_from_customer",
                  "extrapolated_email_confidence", "revealed_for_current_team", "personal_emails"):
            if field in person:
                row[field] = person[field]
        if policy:
            strengthen_claim(campaign_dir, row)
            refresh(campaign_dir, records, policy)
        return store("verified", "Apollo returned a matching verified individual work email.", attempts=attempts, receipt=receipt)

    if checked is not None:
        print('DEV: email_delivery says: "Revalidated the saved paid receipt. Zero new provider requests."')
        return save_verified(checked, previous["response_file"], previous["attempts"])

    if attempted and not retryable_rejection:
        if previous.get("status") == "verified":
            return store("needs_review", "Saved email verification could not be confirmed from its receipt. No paid repeat was made.", attempts=previous["attempts"])
        row["email_enrichment"] = previous
        save_leads(path, records)
        print('DEV: email_delivery says: "This person already had an email lookup. No automatic paid repeat."')
        return previous

    if budget.blocked:
        return store("blocked", budget.blocked)
    if budget.exhausted:
        return store("pending", "Email lookup limit reached. No request sent; a later job can continue.")
    if not enrichment_key_present():
        return store("blocked", "Add an Apollo key with People Enrichment access to the Python server.")
    research_identity = ((row.get("qualification") or {}).get("research") or {}).get("prospect_identity") or {}
    if research_identity.get("identity_verification_status") != "verified":
        return store("blocked", "Research identity must be verified before an email lookup.")
    name = research_identity.get("name")
    company = research_identity.get("current_company")
    if not isinstance(name, str) or not name.strip() or not isinstance(company, str) or not company.strip():
        return store("blocked", "Verified full name and current employer are required for email matching.")
    try:
        authorization = authorize(campaign_dir, row, owner="local:" + str(row.get("id") or row.get("apollo_id")))
    except OutreachBlocked as exc:
        if getattr(exc, "global_block", False):
            budget.blocked = str(exc)
        print('DEV: email_delivery says: "A company primary already owns this attempt. No alternate lookup."')
        return {"status": "outreach_review", "attempts": 0, "message": str(exc)}
    response_dir = Path(campaign_dir) / "research_results"
    response_dir.mkdir(parents=True, exist_ok=True)
    receipt_path = response_dir / f"email_{uuid4().hex}.json"
    receipt = str(receipt_path.relative_to(campaign_dir))
    # Persist the attempt before the request: a timeout or process restart cannot
    # silently trigger the same potentially billable lookup again.
    store("lookup_started", "Email lookup started; do not automatically repeat if interrupted.", attempts=1, receipt=receipt)
    budget.used += 1
    try:
        person = source_leads.enrich_person(apollo_id, name=name, organization_name=company,
                                           receipt_path=receipt_path, employer_organization=row.get("organization"),
                                           authorization=authorization)
    except source_leads.ApolloEnrichmentError as exc:
        messages = {
            401: "Apollo rejected the key. Check the Python server's Apollo credentials.",
            403: "Apollo denied People Enrichment. Enable api/v1/people/match access for the key and check account eligibility.",
            402: "Apollo enrichment credits are unavailable.",
            429: "Apollo rate limited enrichment. No automatic retry was made.",
        }
        message = messages.get(exc.status_code, "Apollo email lookup failed. Check the saved lead before authorizing another attempt.")
        if exc.status_code in messages:
            budget.blocked = message
        return store("blocked", message, attempts=1, receipt=receipt, http_status=exc.status_code)
    except Exception:
        return store("needs_review", "The lookup could not produce a validated matching work email. No automatic paid retry was made.", attempts=1, receipt=receipt)
    if person is None:
        return store("unavailable", "Apollo did not return a verified individual work email. Keep this record private.", attempts=1, receipt=receipt)
    return save_verified(person, receipt, 1)


def enrich_saved_qualified(campaign_dir, budget, *, exclude=(), max_records=None):
    """Finish saved qualified leads without repeating their model research."""
    results = []
    if budget.limit == 0:
        return results
    for lead in load_leads(Path(campaign_dir) / "leads.jsonl"):
        if max_records is not None and len(results) >= max_records:
            break
        identity = lead.get("id") or lead.get("apollo_id")
        if identity in exclude or lead.get("qualification_status") != "qualified":
            continue
        previous = lead.get("email_enrichment") or {}
        if previous.get("status") == "verified":
            continue
        result = ensure_work_email(campaign_dir, lead, budget)
        if result.get("status") == "outreach_review":
            continue
        if result == previous:
            continue
        results.append(result)
        if budget.exhausted or budget.blocked:
            break
    return results
