"""Explicit cached-assessment transfer for hosted records. Never calls a provider."""

from pathlib import Path
import hashlib
import json
import re

from connectors import chives_python_connector as device
from outreach_policy import load_policy, refresh, FIELDS, PROVENANCE, CONTACT_FIELDS, public_url, identity


def prepare_cached_assessments(campaign_dir, bindings):
    """Bind original host identities/evidence to real cached research, without writes."""
    from qualification import read_research, _text_key, _company_key
    from receipt_format import normalize_receipt
    folder = Path(campaign_dir).resolve()
    policy = load_policy(folder)
    if policy is None or not isinstance(bindings, list):
        raise ValueError("A configured campaign and explicit hosted research bindings are required.")
    rows, seen = [], set()
    for binding in bindings:
        if not isinstance(binding, dict) or binding.get("qualification_status") != "qualified":
            raise ValueError("Bindings must identify original source-qualified hosted records.")
        required = ("hosted_id", "name", "company", "research_source", "expertiseSource", "capacitySource")
        if any(not isinstance(binding.get(k), str) or not binding[k].strip() for k in required):
            raise ValueError("Missing hosted identity, evidence URLs or saved research receipt.")
        if binding["hosted_id"] in seen:
            raise ValueError("A hosted ID appears more than once in this review batch.")
        seen.add(binding["hosted_id"])
        revision = binding.get("expected_outreach_assessment_sha256")
        if revision is not None and (not isinstance(revision, str) or re.fullmatch(r"[a-f0-9]{64}", revision) is None):
            raise ValueError("An assessment update requires a canonical current revision hash.")
        source = Path(binding["research_source"])
        source = (folder / source).resolve() if not source.is_absolute() else source.resolve()
        if not source.is_relative_to((folder / "research_results").resolve()):
            raise ValueError("Research bindings must reference the campaign's existing receipt archive.")
        research = normalize_receipt(read_research(source))
        person = research["prospect_identity"]
        if (person.get("identity_verification_status") != "verified"
                or _text_key(person.get("name")) != _text_key(binding["name"])
                or _company_key(person.get("current_company")) != _company_key(binding["company"])):
            raise ValueError("Saved research does not match the original hosted identity.")
        sources = {e.get("source_url") for c in research.get("criteria_evaluations", []) for e in c.get("evidence", [])}
        if any(not public_url(binding[k]) or binding[k] not in sources for k in ("expertiseSource", "capacitySource")):
            raise ValueError("Hosted evidence URLs do not match the saved research.")
        row = {k: binding[k] for k in ("name", "company", "expertiseSource", "capacitySource")}
        row.update(id=binding["hosted_id"], apollo_id=binding.get("apollo_id"), qualification_status="qualified",
                   qualification={"qualification_status": "qualified", "research_source": str(source), "research": research})
        if binding.get("organization"):
            row["organization"] = binding["organization"]
        rows.append(row)
    refresh(folder, rows, policy)
    payload = []
    for row, binding in zip(rows, bindings):
        payload.append({"hosted_id": row["id"], "apollo_id": identity(row)["apollo"],
                        "expected_outreach_assessment_sha256": binding.get("expected_outreach_assessment_sha256"),
                        **{k: row[k] for k in ("name", "company", "expertiseSource", "capacitySource")},
                        **{k: row.get(k) for k in (*FIELDS, *PROVENANCE, *CONTACT_FIELDS)}})
    return policy, rows, payload


def transfer_cached_assessments(campaign_dir, bindings, *, send=None):
    """Explicit push only; callers must already possess matching cached evidence."""
    policy, rows, payload = prepare_cached_assessments(campaign_dir, bindings)
    descriptor = {k: policy[k] for k in ("id", "version", "sha256")}
    if not payload:
        return {"received": 0, "eligible": 0, "pages": 0}
    groups, current = [], []
    for row in payload:
        proposed = current + [row]
        body = {"campaign": policy["campaign"], "policy": descriptor, "rows": proposed}
        if len(proposed) > 100 or len(json.dumps(body, ensure_ascii=False).encode()) > 512 * 1024:
            if not current:
                raise ValueError("A cached assessment exceeds the hosted transfer limit.")
            groups.append(current); current = [row]
            body["rows"] = current
            if len(json.dumps(body, ensure_ascii=False).encode()) > 512 * 1024:
                raise ValueError("A cached assessment exceeds the hosted transfer limit.")
        else:
            current = proposed
    if current:
        groups.append(current)
    if send is None:
        key = device.KEY.read_text().strip()
        send = lambda body: device.host("sean-priorities", key, body)
    received = eligible = 0
    for group in groups:
        if (load_policy(campaign_dir) or {}).get("sha256") != policy["sha256"]:
            raise ValueError("Campaign policy changed; do not transfer a superseded assessment page.")
        for row in rows:
            if hashlib.sha256(Path(row["qualification"]["research_source"]).read_bytes()).hexdigest() != row["outreach_research_receipt_sha256"]:
                raise ValueError("Saved research changed; do not transfer a superseded assessment page.")
        status, reply = send({"campaign": policy["campaign"], "policy": descriptor, "rows": group})
        if (status != 200 or not isinstance(reply, dict) or reply.get("status") != 200
                or reply.get("revision_checked") is not True
                or type(reply.get("received")) is not int or reply["received"] != len(group)
                or type(reply.get("eligible")) is not int or not 0 <= reply["eligible"] <= len(group)):
            raise ValueError("Hosted assessment page was not acknowledged. Review before retrying; no lookup was started.")
        received += reply["received"]; eligible += reply["eligible"]
    print(f'DEV: outreach_transfer says: "Transferred {received} cached assessments; {eligible} passed hosted priority checks. No provider requests."')
    return {"received": received, "eligible": eligible, "pages": len(groups)}
