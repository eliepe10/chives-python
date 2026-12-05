"""Campaign-configured outreach decisions. Numeric qualification is independent."""

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
import fcntl
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import threading
from urllib.parse import urlsplit
from uuid import uuid4

from campaigns import qualification_logic_path

PRIORITIES = ("prioritize", "review", "hold")
FIELDS = ("outreach_priority", "outreach_reader", "outreach_topic", "outreach_source_url", "outreach_reason",
          "outreach_evidence_status", "outreach_evidence_fact", "outreach_evidence_attributed_to",
          "outreach_publication_status", "outreach_publication_evidence", "outreach_different_project_evidence")
PROVENANCE = ("outreach_policy_id", "outreach_policy_version", "outreach_policy_sha256",
              "outreach_research_receipt_sha256", "outreach_assessment_sha256")
CONTACT_FIELDS = ("campaign_company_key", "campaign_contact_role", "campaign_primary_contact_id",
                  "campaign_alternate_contact_ids", "campaign_company_ambiguous")


class OutreachBlocked(ValueError):
    pass


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                                     separators=(",", ":")).encode()).hexdigest()


def load_policy(campaign_dir):
    """An explicit campaign setting enables policy; broken settings fail closed."""
    folder = Path(campaign_dir)
    text = qualification_logic_path(folder).read_text(encoding="utf-8")
    settings = re.findall(r"^- Outreach policy:\s*(\S+)\s*$", text, re.M)
    blocks = re.findall(r"^```outreach-policy\s*\n(.*?)\n```", text, re.M | re.S)
    if not settings and not blocks:
        return None
    if len(settings) != 1 or len(blocks) != 1:
        raise ValueError("Campaign outreach policy setting and block must both be defined exactly once.")
    policy = json.loads(blocks[0])
    required = {"id", "version", "campaign", "engine", "paid_email_priority", "one_primary_per_company", "company_claim_authority"}
    if (not isinstance(policy, dict) or set(policy) != required or policy["id"] != settings[0]
            or policy["campaign"] != folder.name or policy["engine"] != "reader_teaching_v1"
            or policy["paid_email_priority"] != "prioritize" or policy["one_primary_per_company"] is not True
            or policy["company_claim_authority"] not in {"local", "paired_host"}
            or not isinstance(policy["version"], str) or not policy["version"].strip()):
        raise ValueError("Invalid campaign outreach policy configuration.")
    section = text[text.index("## Outreach Priority Policy"):]
    return {**policy, "sha256": hashlib.sha256(section.encode()).hexdigest()}


def public_url(value):
    if not isinstance(value, str):
        return False
    try:
        u = urlsplit(value)
        if u.scheme not in {"https", "http"} or not u.hostname or u.username or u.password:
            return False
        host = u.hostname.lower()
        if host == "localhost" or host.endswith((".localhost", ".local")) or "." not in host:
            return False
        try:
            return ipaddress.ip_address(host).is_global
        except ValueError:
            return True
    except ValueError:
        return False


def facts(value):
    return isinstance(value, list) and bool(value) and all(
        isinstance(x, dict) and isinstance(x.get("fact"), str) and x["fact"].strip()
        and public_url(x.get("source_url")) for x in value)


def assess(research, policy):
    """Derive priority from explicit evidence; never trust the model's priority alone."""
    from qualification import _text_key
    result = {key: deepcopy(research.get(key)) for key in FIELDS}
    result["outreach_priority"] = "review"
    malformed = False
    for key in ("outreach_reader", "outreach_topic", "outreach_source_url", "outreach_evidence_fact", "outreach_evidence_attributed_to"):
        if result[key] is not None and not isinstance(result[key], str):
            result[key] = None
            malformed = True
    for key in ("outreach_publication_evidence", "outreach_different_project_evidence"):
        if not isinstance(result[key], list) or result[key] and not facts(result[key]):
            result[key] = []
            malformed = True
    for key, allowed in (("outreach_evidence_status", {"direct_teaching", "resume_only", "partner_attributed", "unclear"}),
                         ("outreach_publication_status", {"not_established", "published_same_topic", "project_status_unclear", "different_project_evidenced"})):
        if not isinstance(result[key], str) or result[key] not in allowed:
            result[key] = "unclear" if key == "outreach_evidence_status" else "not_established"
            malformed = True
    if not isinstance(result["outreach_reason"], str) or malformed:
        result["outreach_reason"] = "Campaign outreach evidence is missing or malformed; review is required before email lookup."
        return result
    name = (research.get("prospect_identity") or {}).get("name")
    publication = result.get("outreach_publication_status")
    if publication == "published_same_topic" and facts(result.get("outreach_publication_evidence")):
        if (not name or _text_key(result.get("outreach_evidence_attributed_to")) != _text_key(name)
                or result.get("outreach_evidence_status") == "partner_attributed"
                or not isinstance(result.get("outreach_topic"), str) or not result["outreach_topic"].strip()
                or facts(result.get("outreach_different_project_evidence"))):
            result["outreach_reason"] = "Publication attribution, proposed topic or a different-project claim needs review."
            return result
        result.update(outreach_priority="hold", outreach_reason="A published work already covers the proposed topic; no different project is evidenced.")
        return result
    if publication == "project_status_unclear":
        result["outreach_reason"] = "The cited book project's publication status needs review."
        return result
    if publication not in {"not_established", "different_project_evidenced"}:
        result["outreach_reason"] = "Publication evidence is missing, malformed or inconsistent; review the saved research."
        return result
    if publication == "different_project_evidenced" and not (
            facts(result.get("outreach_publication_evidence")) and facts(result.get("outreach_different_project_evidence"))):
        result["outreach_reason"] = "A different project was claimed without supporting publication and project sources."
        return result
    if result.get("outreach_evidence_status") != "direct_teaching":
        result["outreach_reason"] = "Research needs a personally attributable teaching example rather than a résumé, company or partner claim."
        return result
    if not name or _text_key(result.get("outreach_evidence_attributed_to")) != _text_key(name):
        result["outreach_reason"] = "The teaching evidence is not attributed to the researched person."
        return result
    if not all(isinstance(result.get(k), str) and result[k].strip() for k in (
            "outreach_reader", "outreach_topic", "outreach_reason", "outreach_evidence_fact")) or not public_url(result.get("outreach_source_url")):
        result["outreach_reason"] = "A specific reader, teachable topic, credible source and usable reason are required."
        return result
    if ("\n" in result["outreach_reason"] or len(result["outreach_reason"]) > 500
            or len(re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", result["outreach_reason"].strip())) > 1):
        result["outreach_reason"] = "Provide one concise sentence explaining the reader benefit."
        return result
    result["outreach_priority"] = policy["paid_email_priority"]
    return result


def identity(row):
    q = (row.get("qualification") or {}).get("research") or {}
    p = q.get("prospect_identity") or {}
    org = row.get("organization") or {}
    record_id = str(row.get("id") or row.get("apollo_id") or "")
    apollo = row.get("apollo_id") or row.get("apollo") or row.get("person_id")
    if not apollo and re.fullmatch(r"[a-fA-F0-9]{24}", record_id):
        apollo = record_id
    return {"id": record_id,
            "apollo": apollo,
            "name": p.get("name") or row.get("name"),
            "company": p.get("current_company") or row.get("company") or row.get("company_name") or org.get("name")}


def assessment_hash(row):
    return digest({"identity": identity(row), **{key: row.get(key) for key in FIELDS},
                   **{key: row.get(key) for key in PROVENANCE if key != "outreach_assessment_sha256"},
                   **{key: row.get(key) for key in CONTACT_FIELDS}})


def attach(row, policy):
    """Rebuild a decision from the original saved receipt, not imported output flags."""
    from qualification import read_research, _company_key, _text_key
    from receipt_format import normalize_receipt
    q = row.get("qualification") or {}
    try:
        receipt = Path(q["research_source"])
        research = normalize_receipt(read_research(receipt))
        p = research["prospect_identity"]
        known = identity(row)
        if (_text_key(p["name"]) != _text_key(known["name"])
                or _company_key(p["current_company"]) != _company_key(known["company"])
                or research != q["research"]):
            raise ValueError("Research receipt no longer matches")
        decision = assess(research, policy)
        receipt_hash = hashlib.sha256(receipt.read_bytes()).hexdigest()
    except (OSError, ValueError, KeyError, TypeError):
        decision = {key: None for key in FIELDS}
        decision.update(outreach_priority="review", outreach_reason="Matching saved research is missing or changed; no email lookup is allowed.")
        receipt_hash = None
    row.update(decision, outreach_policy_id=policy["id"], outreach_policy_version=policy["version"],
               outreach_policy_sha256=policy["sha256"], outreach_research_receipt_sha256=receipt_hash)
    row["outreach_assessment_sha256"] = assessment_hash(row)


def company_aliases(row):
    from qualification import _company_key
    org = row.get("organization") or {}
    known = identity(row)
    aliases = set()
    if known["company"]:
        aliases.add("name:" + _company_key(known["company"]))
    if org.get("id"):
        aliases.add("org:" + str(org["id"]).lower())
    site = org.get("website_url")
    domain = org.get("primary_domain") or (urlsplit(site).hostname if isinstance(site, str) else None)
    if isinstance(domain, str) and domain.strip():
        aliases.add("domain:" + domain.lower().removeprefix("www.").rstrip("."))
    return aliases


def person_aliases(row):
    from qualification import _text_key
    p = identity(row)
    values = {"record:" + p["id"]}
    aid = p.get("apollo") or p["id"]
    if re.fullmatch(r"[a-fA-F0-9]{24}", str(aid)):
        values.add("apollo:" + str(aid).lower())
    if p["name"]:
        values.add("name:" + _text_key(p["name"]))
    return values


def claims_path(folder):
    return Path(folder) / "research_results" / "outreach_company_claims.json"


def read_claims(folder):
    path = claims_path(folder)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def strengthen_claim(folder, row):
    """Keep newly verified provider aliases on the existing primary claim."""
    from lead_regulator import save_leads
    claims = read_claims(folder)
    changed = False
    for claim in claims:
        if claim["record_id"] == identity(row)["id"]:
            companies = sorted(set(claim["company_aliases"]) | company_aliases(row))
            people = sorted(set(claim["person_aliases"]) | person_aliases(row))
            changed |= companies != claim["company_aliases"] or people != claim["person_aliases"]
            claim.update(company_aliases=companies, person_aliases=people)
    if changed:
        save_leads(claims_path(folder), claims)


def candidate_rank(row):
    return (
        not not_suppressed(row),
        row.get("qualification_status") != "qualified",
        row.get("outreach_priority") != "prioritize",
        -float(row.get("qualification_score") or 0),
        identity(row)["id"],
    )


def assign_contacts(folder, rows):
    """Retain every record; join company aliases and select a stable primary."""
    claims = read_claims(folder)
    groups = []
    for row in rows:
        aliases = company_aliases(row)
        joined = [g for g in groups if aliases & g[0]]
        for g in joined:
            aliases |= g[0]
        members = [row]
        for g in joined:
            members.extend(g[1]); groups.remove(g)
        groups.append((aliases, members))
    for aliases, group in groups:
        known = [c for c in claims if aliases & set(c["company_aliases"])]
        orgs = {a for a in aliases if a.startswith("org:")}
        domains = {a for a in aliases if a.startswith("domain:")}
        ambiguous = not aliases or len(known) > 1 or len(orgs) > 1 or len(domains) > 1
        previous = [r for r in group if r.get("campaign_contact_role") == "primary"]
        paid = [r for r in group if (r.get("email_enrichment") or {}).get("attempts", 0)]
        # Only a durable claim or a prior lookup locks the company to a contact.
        if len(known) == 1:
            primary = known[0]["record_id"]
        elif paid:
            winner = (previous[0] if len(previous) == 1 and previous[0] in paid
                      else min(paid, key=lambda r: identity(r)["id"]))
            primary = identity(winner)["id"]
        else:
            primary = identity(min(group, key=candidate_rank))["id"]
        key = known[0]["company_key"] if len(known) == 1 else Path(folder).name + ":" + digest(sorted(aliases))
        alternate_ids = sorted(identity(r)["id"] for r in group if identity(r)["id"] != primary)
        for row in group:
            row.update(campaign_company_key=key, campaign_primary_contact_id=primary,
                       campaign_contact_role="primary" if identity(row)["id"] == primary else "alternate",
                       campaign_alternate_contact_ids=alternate_ids, campaign_company_ambiguous=ambiguous)


def refresh(folder, rows, policy=None):
    policy = load_policy(folder) if policy is None else policy
    if policy is None:
        return rows
    for row in rows:
        attach(row, policy)
    assign_contacts(folder, rows)
    for row in rows:
        row["outreach_assessment_sha256"] = assessment_hash(row)
    print('DEV: outreach_policy says: "Campaign outreach decisions refreshed; qualification scores stayed put."')
    return rows


@contextmanager
def email_lock(folder):
    policy = load_policy(folder)
    if policy is None:
        yield
        return
    root = Path(folder) / "research_results"
    root.mkdir(parents=True, exist_ok=True)
    with (root / "outreach_email.lock").open("a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def not_suppressed(row):
    keys = ("email_unsubscribed", "suppressed", "unsubscribed", "opted_out", "do_not_contact",
            "existing_contact", "local_holdout", "is_suppressed")
    for obj in (row, row.get("contact")):
        if isinstance(obj, dict) and (obj.get("skipReason") or obj.get("skip_reason") or any(
                str(obj.get(key, "")).lower() in {"true", "yes", "1", "suppressed", "opted_out"} for key in keys)):
            return False
    return True


def eligible(row, policy):
    return (row.get("qualification_status") == "qualified"
            and ("qualification" not in row or (row.get("qualification") or {}).get("qualification_status") == "qualified")
            and not_suppressed(row)
            and row.get("outreach_priority") == policy["paid_email_priority"]
            and row.get("campaign_contact_role") == "primary"
            and row.get("campaign_primary_contact_id") == identity(row)["id"]
            and not row.get("campaign_company_ambiguous")
            and bool(row.get("campaign_company_key"))
            and row.get("outreach_policy_id") == policy["id"]
            and row.get("outreach_policy_version") == policy["version"]
            and row.get("outreach_policy_sha256") == policy["sha256"]
            and re.fullmatch(r"[a-f0-9]{64}", str(row.get("outreach_research_receipt_sha256") or "")) is not None
            and row.get("outreach_assessment_sha256") == assessment_hash(row))


@dataclass(frozen=True)
class EmailAuthorization:
    folder: Path
    snapshot: dict
    owner: str
    policy_sha256: str | None
    attempt_id: str | None
    _used: bool = field(default=False, init=False, repr=False, compare=False)
    _use_lock: object = field(default_factory=threading.Lock, init=False, repr=False, compare=False)

    def check(self, person_id, name, organization_name):
        with self._use_lock:
            if self._used:
                raise OutreachBlocked("This paid-email authorization was already used.")
            object.__setattr__(self, "_used", True)
        from qualification import _company_key, _text_key
        policy = load_policy(self.folder)
        if (policy or {}).get("sha256") != self.policy_sha256:
            raise OutreachBlocked("Campaign outreach policy changed before the email request.")
        expected = identity(self.snapshot)
        if self.snapshot.get("qualification_status") != "qualified":
            raise OutreachBlocked("Email authorization requires a qualified saved contact.")
        if policy is not None:
            claims = [c for c in read_claims(self.folder) if company_aliases(self.snapshot) & set(c["company_aliases"])]
            if (not eligible(self.snapshot, policy) or len(claims) != 1 or claims[0]["owner"] != self.owner
                    or claims[0].get("authority") != policy["company_claim_authority"]
                    or claims[0].get("attempt_id") != self.attempt_id or claims[0].get("claim_state") != "granted"
                    or not person_aliases(self.snapshot) & set(claims[0]["person_aliases"])):
                raise OutreachBlocked("Primary-contact authorization is missing or stale.")
            if self.owner.startswith("local:"):
                from lead_regulator import load_leads
                matches = [r for r in load_leads(self.folder / "leads.jsonl") if identity(r)["id"] == expected["id"]]
                if len(matches) != 1 or matches[0].get("qualification_status") != "qualified" or not not_suppressed(matches[0]):
                    raise OutreachBlocked("Saved contact changed before the email request.")
                receipt = Path((matches[0].get("qualification") or {}).get("research_source") or "")
                if hashlib.sha256(receipt.read_bytes()).hexdigest() != self.snapshot["outreach_research_receipt_sha256"]:
                    raise OutreachBlocked("Research changed before the email request.")
        if person_id and str(person_id).lower() not in {str(expected.get("apollo") or "").lower(), expected["id"].lower()}:
            raise OutreachBlocked("Email authorization belongs to a different person.")
        if _text_key(name) != _text_key(expected["name"]) or _company_key(organization_name) != _company_key(expected["company"]):
            raise OutreachBlocked("Email authorization does not match the researched identity.")


def authorize(folder, row, *, owner, job_id=None, reservation_token=None):
    """Called under email_lock immediately before the persisted paid attempt."""
    policy = load_policy(folder)
    attempt_id = None
    if policy is not None:
        if not eligible(row, policy):
            raise OutreachBlocked("Campaign outreach requires current prioritize evidence and the primary company contact.")
        claims = read_claims(folder)
        aliases = company_aliases(row)
        from lead_regulator import load_leads, save_leads
        for historical in load_leads(Path(folder) / "leads.jsonl"):
            enrichment = historical.get("email_enrichment") or {}
            if (isinstance(enrichment, dict) and isinstance(enrichment.get("attempts"), int)
                    and enrichment["attempts"] > 0 and aliases & company_aliases(historical)
                    and owner != "local:" + identity(historical)["id"]):
                raise OutreachBlocked("A historical local company lookup already exists. A different contact or path needs review.")
        matches = [c for c in claims if aliases & set(c["company_aliases"])]
        if matches:
            if len(matches) != 1 or not person_aliases(row) & set(matches[0]["person_aliases"]) or matches[0]["owner"] != owner:
                raise OutreachBlocked("This company already has a primary email attempt. Retain this contact for review.")
        if not matches:
            claim = {"company_aliases": sorted(aliases), "person_aliases": sorted(person_aliases(row)),
                     "company_key": row["campaign_company_key"], "record_id": identity(row)["id"], "owner": owner,
                     "authority": policy["company_claim_authority"], "attempt_id": uuid4().hex,
                     "claim_state": "pending"}
            claims.append(claim)
            save_leads(claims_path(folder), claims)
        else:
            claim = matches[0]
        attempt_id = claim.get("attempt_id")
        if not isinstance(attempt_id, str) or re.fullmatch(r"[a-f0-9]{32}", attempt_id) is None:
            raise OutreachBlocked("A historical company claim needs reconciliation before another lookup.")
        if policy["company_claim_authority"] == "paired_host":
            from company_claims import remote_company_claim
            remote = remote_company_claim(folder, row, policy, owner, attempt_id=attempt_id,
                                          job_id=job_id, reservation_token=reservation_token)
            row["campaign_company_key"] = remote["company_key"]
            row["outreach_assessment_sha256"] = assessment_hash(row)
        claim.update(company_key=row["campaign_company_key"], claim_state="granted")
        save_leads(claims_path(folder), claims)
    print('DEV: outreach_policy says: "Paid email gate passed for this campaign and contact."')
    return EmailAuthorization(Path(folder), deepcopy(row), owner, (policy or {}).get("sha256"), attempt_id)


def hosted_row(candidate, policy):
    """Canonical host reservation carries a policy-bound decision, not browser flags."""
    row = {**candidate, "qualification_status": candidate.get("qualification_status"),
           "organization": candidate.get("organization") or {"name": candidate.get("company"), "website_url": candidate.get("employerWebsite")}}
    research = {**{key: candidate.get(key) for key in FIELDS},
                "prospect_identity": {"name": candidate.get("name"), "current_company": candidate.get("company")}}
    computed = assess(research, policy)
    if any(row.get(key) != computed.get(key) for key in FIELDS):
        raise OutreachBlocked("Hosted outreach decision does not match its evidence.")
    if not eligible(row, policy):
        raise OutreachBlocked("Hosted contact lacks current prioritize evidence or primary-contact approval.")
    return row
