"""Paired-host transport for campaign-configured company claims. No provider calls."""
from http.client import HTTPException
import re

from connectors import chives_python_connector as device
from outreach_policy import OutreachBlocked, company_aliases, person_aliases, identity


class CompanyClaimUnavailable(OutreachBlocked):
    global_block = True


def remote_company_claim(folder, row, policy, owner, *, attempt_id, job_id=None, reservation_token=None):
    if not isinstance(attempt_id, str) or re.fullmatch(r"[a-f0-9]{32}", attempt_id) is None:
        raise OutreachBlocked("A durable email-attempt ID is required before claiming a company.")
    if owner.startswith("backlog:"):
        if (not isinstance(job_id, str) or re.fullmatch(r"[a-f0-9]{32}", job_id) is None
                or not isinstance(reservation_token, str) or not reservation_token or len(reservation_token) > 500):
            raise OutreachBlocked("A hosted backlog claim requires its original job and reservation token.")
    elif not owner.startswith("local:") or job_id is not None or reservation_token is not None:
        raise OutreachBlocked("Invalid paid-email owner or reservation scope.")
    contact = device.compact(row)
    if identity(row)["apollo"] and not contact.get("apollo_id"):
        contact["apollo_id"] = identity(row)["apollo"]
    body = {"campaign": policy["campaign"], "policy": {k: policy[k] for k in ("id", "version", "sha256")},
            "owner": owner, "contact": contact, "company_aliases": sorted(company_aliases(row)),
            "person_aliases": sorted(person_aliases(row)), "attempt_id": attempt_id,
            "job_id": job_id, "reservation_token": reservation_token,
            "identifiers": {"local_record_id": identity(row)["id"] if owner.startswith("local:") else None,
                            "hosted_prospect_id": identity(row)["id"] if owner.startswith("backlog:") else None,
                            "apollo_id": identity(row)["apollo"]}}
    try:
        key = device.KEY.read_text().strip()
        status, result = device.host("outreach-claim", key, body)
    except (OSError, ValueError, TypeError, HTTPException) as exc:
        raise CompanyClaimUnavailable("The shared company claim could not be confirmed. No paid lookup is allowed.") from exc
    if (status != 200 or not isinstance(result, dict) or result.get("campaign") != policy["campaign"]
            or result.get("owner") != owner or result.get("attempt_id") != attempt_id):
        raise CompanyClaimUnavailable("The host did not acknowledge the current company claim. Further paid work is paused.")
    if result.get("granted") is False:
        raise OutreachBlocked("The shared company primary is already claimed or needs review. No paid lookup is allowed.")
    if (result.get("granted") is not True
            or result.get("primary_contact_id") != identity(row)["id"]
            or not isinstance(result.get("company_key"), str) or not result["company_key"]
            or len(result["company_key"]) > 200):
        raise CompanyClaimUnavailable("The host returned an invalid primary-contact claim. Further paid work is paused.")
    print('DEV: company_claims says: "The paired host confirmed this company primary before spending."')
    return result
