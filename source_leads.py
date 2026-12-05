"""Preview campaign filters by default; use --live to search and merge campaign leads.jsonl."""

import argparse
import json
import os
import sys
from pathlib import Path
from http.client import HTTPSConnection, HTTPException
from urllib.parse import urlencode

from campaigns import (
    add_campaign_arguments, load_filter_segments, print_campaigns,
    resolve_campaign, select_filters,
)
from lead_regulator import load_leads as load_existing_leads, regulate_leads

HOST = "api.apollo.io"
PATH = "/api/v1/mixed_people/api_search"


def search_apollo(filters, *, page=1, per_page=10):
    """Fetch one page of discovery candidates. No enrichment or dashboard writes."""
    print(f'DEV: source_leads says: "Preparing Apollo search: page {page}, up to {per_page} candidates."')
    key = os.environ.get("APOLLO_API_KEY", "").strip()
    if not key:
        raise ValueError("Set APOLLO_API_KEY in your terminal before using --live.")
    if not 1 <= per_page <= 100 or not 1 <= page <= 500:
        raise ValueError("Use page 1–500 and per_page 1–100.")

    query = urlencode({**filters, "page": page, "per_page": per_page}, doseq=True)
    conn = HTTPSConnection(HOST, timeout=20)
    try:
        conn.request("POST", f"{PATH}?{query}", body=b"",
                     headers={"X-Api-Key": key, "Accept": "application/json"})
        response = conn.getresponse()
        print(f'DEV: source_leads says: "Apollo search returned HTTP {response.status}."')
        if response.status == 429:
            delay = response.getheader("Retry-After", "unspecified")
            raise RuntimeError(f"Apollo rate limited this request. Retry-After: {delay}.")
        if response.status != 200:
            raise RuntimeError(f"Apollo returned HTTP {response.status}.")
        data = json.load(response)
        if not isinstance(data, dict) or not isinstance(data.get("people"), list):
            raise ValueError("Apollo returned an unexpected response (missing people list).")
        print(f'DEV: source_leads says: "Search returned {len(data["people"])} candidate(s)."')
        return [({**person, "apollo_id": person["person_id"]}
                 if isinstance(person, dict) and person.get("person_id") and not person.get("apollo_id") else person)
                for person in data["people"]]
    finally:
        conn.close()
        print('DEV: source_leads says: "Search connection closed."')

class ApolloEnrichmentError(RuntimeError):
    def __init__(self, status_code):
        self.status_code = status_code
        super().__init__(f"Apollo enrichment returned HTTP {status_code}.")


def enrich_person(person_id=None, *, name=None, organization_name=None, receipt_path=None, employer_organization=None, authorization=None):
    """Return an Apollo person with a verified work email, or None. One request."""
    if isinstance(person_id, str):
        person_id = person_id.strip()
    data = fetch_enrichment(person_id, name=name, organization_name=organization_name, receipt_path=receipt_path,
                            authorization=authorization)
    return verified_work_person(data["person"], person_id=person_id, name=name, organization_name=organization_name,
                                employer_organization=employer_organization)


def fetch_enrichment(person_id=None, *, name=None, organization_name=None, receipt_path=None, authorization=None):
    """Archive one provider response; callers apply their saved qualification policy."""
    from outreach_policy import EmailAuthorization, OutreachBlocked
    if not isinstance(authorization, EmailAuthorization):
        raise OutreachBlocked("Use the campaign-aware email workflow; direct paid lookup without authorization is blocked.")
    authorization.check(person_id, name, organization_name)
    print('DEV: source_leads says: "Preparing enrichment for one candidate."')
    if person_id is not None:
        if not isinstance(person_id, str) or not person_id.strip():
            raise ValueError("Provide a person ID from Apollo People Search.")
        person_id = person_id.strip()
    elif not (isinstance(name, str) and name.strip() and isinstance(organization_name, str) and organization_name.strip()):
        raise ValueError("Provide an Apollo person ID or a full name and company.")
    key = (os.environ.get("APOLLO_ENRICHMENT_API_KEY", "").strip()
           or os.environ.get("APOLLO_API_KEY", "").strip())
    if not key:
        raise ValueError("Set an Apollo key with People Enrichment access on the Python server.")

    conn = HTTPSConnection(HOST, timeout=20)
    try:
        query = {"id": person_id} if person_id else {"name": name, "organization_name": organization_name}
        query.update({flag: "false" for flag in (
            "reveal_personal_emails", "reveal_phone_number", "run_waterfall_email", "run_waterfall_phone")})
        path = "/api/v1/people/match?" + urlencode(query)
        conn.request("POST", path, body=b"",
                     headers={"X-Api-Key": key, "Accept": "application/json"})
        response = conn.getresponse()
        print(f'DEV: source_leads says: "Apollo enrichment returned HTTP {response.status}."')
        if response.status != 200:
            raise ApolloEnrichmentError(response.status)
        data = json.load(response)
        if receipt_path is not None:
            with Path(receipt_path).open("x", encoding="utf-8") as handle:
                os.fchmod(handle.fileno(), 0o600)
                json.dump(data, handle, ensure_ascii=False, allow_nan=False)
                handle.flush()
                os.fsync(handle.fileno())
    finally:
        conn.close()
        print('DEV: source_leads says: "Enrichment connection closed."')

    if not isinstance(data, dict) or "person" not in data:
        raise ValueError("Unexpected Apollo enrichment response.")
    return data


def verified_work_person(person, *, person_id=None, name=None, organization_name=None, employer_organization=None):
    """Validate identity and individual work email without making a request."""
    import re
    from urllib.parse import urlsplit
    from qualification import _company_key, _text_key

    if person is None:
        print('DEV: source_leads says: "No enrichment match. Skipping this candidate."')
        return None
    if not isinstance(person, dict):
        raise ValueError("Unexpected Apollo person format.")
    if person.get("match_confidence") in {"none", "low"}:
        print('DEV: source_leads says: "Match confidence is none. Skipping this candidate."')
        return None
    if person_id and person.get("id") != person_id:
        raise ValueError("Apollo did not confirm the requested person's ID.")
    org = person.get("organization") or {}
    if not isinstance(org, dict):
        return None
    if name and _text_key(person.get("name") or " ".join(str(person.get(k) or "") for k in ("first_name", "last_name"))) != _text_key(name):
        raise ValueError("Apollo returned a different person name.")
    if organization_name and _company_key(org.get("name") or "") != _company_key(organization_name):
        raise ValueError("Apollo returned a different employer.")

    if (person.get("email_unsubscribed") or person.get("email_from_customer") is True
            or person.get("extrapolated_email_confidence") is not None
            or person.get("revealed_for_current_team") is False):
        print('DEV: source_leads says: "Email is suppressed, inferred, customer supplied, or unrevealed. Holding it."')
        return None
    # A catch-all domain alone does not invalidate an individually verified
    # mailbox. Require affirmative provider metadata; missing/unknown is held.
    if person.get("email_domain_catchall") is True and not (
        person.get("email_domain_catchall_verdict") == "allow"
        and person.get("match_confidence") == "high"
        and person.get("revealed_for_current_team") is True
    ):
        print('DEV: source_leads says: "Catch-all lacks affirmative individual verification. Holding it."')
        return None
    email = person.get("email")
    if not isinstance(email, str):
        return None
    email = email.strip()
    if person.get("email_status") != "verified" or email.count("@") != 1:
        print('DEV: source_leads says: "A verified email was not available. Skipping this candidate."')
        return None
    local, host = email.lower().split("@")
    domain = org.get("primary_domain") or urlsplit(org.get("website_url") or "").hostname
    # Discovery or operator-reviewed public company data may fill a missing
    # provider domain. Never derive employer ownership from the email itself.
    fallback = employer_organization or {}
    if not domain and isinstance(fallback, dict) and _company_key(fallback.get("name") or "") == _company_key(org.get("name") or ""):
        domain = fallback.get("primary_domain") or urlsplit(fallback.get("website_url") or "").hostname
        if domain:
            org = {**org, **{k: fallback[k] for k in ("primary_domain", "website_url", "domain_evidence") if fallback.get(k)}}
    domain = (domain or "").lower().strip().removeprefix("www.").rstrip(".")
    if not domain or not (host == domain or host.endswith("." + domain)):
        print('DEV: source_leads says: "Email does not match the employer domain. Skipping this candidate."')
        return None
    if not re.fullmatch(r"[a-z0-9!#$%&'*+/=?^_`{|}~.-]{1,64}", local):
        print('DEV: source_leads says: "Email mailbox format failed validation."')
        return None
    if local.startswith(".") or local.endswith(".") or ".." in local:
        print('DEV: source_leads says: "Email mailbox contains invalid dots."')
        return None
    if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host):
        print('DEV: source_leads says: "Email domain format failed validation."')
        return None

    shared = set(("info office hello sales support admin contact team staff help jobs careers billing "
                  "accounts marketing hr press media reception service booking bookings general mail "
                  "helpdesk frontdesk customerservice inquiries enquiries privacy abuse webmaster "
                  "postmaster recruiting legal accounting payroll orders partnerships operations").split())
    mailbox = local.partition("+")[0]
    if (re.split(r"[._-]", mailbox)[0] in shared or re.sub(r"[._-]", "", mailbox) in shared or
            re.sub(r"[._-]", "", mailbox) in {"noreply", "donotreply", "emailnotunlocked"}):
        print('DEV: source_leads says: "Shared or placeholder mailbox detected. Skipping it."')
        return None

    personal_hosts = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com",
                      "live.com", "yahoo.com", "icloud.com", "aol.com", "proton.me",
                      "protonmail.com", "me.com", "msn.com", "mail.com"}
    if domain in personal_hosts or any(isinstance(e, str) and e.strip().lower() == email.lower()
                                       for e in (person.get("personal_emails") or [])):
        print('DEV: source_leads says: "Personal email detected. Skipping it."')
        return None
    print('DEV: source_leads says: "Candidate passed the verified work-email checks."')
    return {**person, "email": email, "organization": org}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_campaign_arguments(parser)
    parser.add_argument("--segment", metavar="NAME", help="Search segment to preview or source")
    parser.add_argument("--list-segments", action="store_true", help="List the campaign's search segments and exit")
    parser.add_argument("--live", action="store_true", help="Send one search to Apollo")
    parser.add_argument(
        "--per-page", type=int, default=10, metavar="N",
        help="Candidates to request, from 1 to 100 (default: 10)",
    )
    args = parser.parse_args()
    print('DEV: source_leads says: "Starting up. Let the lead parade begin!"')
    if args.list_campaigns:
        print_campaigns()
        return
    if not 1 <= args.per_page <= 100:
        parser.error("--per-page must be between 1 and 100")
    campaign_dir = resolve_campaign(args.campaign)
    segments = load_filter_segments(campaign_dir)
    output_path = campaign_dir / "leads.jsonl"
    print(f'DEV: source_leads says: "Campaign: {campaign_dir.name}"')
    if args.list_segments:
        for name in segments:
            print(f'DEV: source_leads says: "Available search segment: {name}"')
        return
    if args.segment is not None or args.live:
        filters = select_filters(segments, args.segment)
        selected = {args.segment or next(iter(segments)): filters}
    else:
        selected = segments
    if not args.live:
        print('DEV: source_leads says: "Preview only. No request sent."')
        for name, filters in selected.items():
            print(f'DEV: source_leads says: "Search segment: {name}"')
            print(f'DEV: source_leads says: "Selected filters: {json.dumps(filters)}"')
        print(f'DEV: source_leads says: "Page size: {args.per_page}. Live output: {output_path} (merges with existing leads)."')
        return

    load_existing_leads(output_path)
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent / ".env")
    print('DEV: source_leads says: "Live mode selected. Sending one Apollo search."')
    people = search_apollo(filters, per_page=args.per_page)
    print('DEV: source_leads says: "Handing the incoming batch to the lead regulator."')
    report = regulate_leads(output_path, incoming_leads=people)
    print(f'DEV: source_leads says: "Found {len(people)} people on this page."')
    print(f'DEV: source_leads says: "Saved {report["final_leads"]} total campaign leads to {output_path}."')
    # Your sourcing logic starts here. A search result is only a candidate.
    for person in people:
        if not isinstance(person, dict):
            continue
        print(f'DEV: source_leads says: "Candidate: {person.get("id")} | {person.get("first_name")} | {person.get("title")}"')
    print('DEV: source_leads says: "Sourcing finished. Batch safely parked."')


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, HTTPException) as exc:
        sys.exit(f'DEV: source_leads says: "Stopped: {exc}"')
