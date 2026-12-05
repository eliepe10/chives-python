"""Paired-host transport for campaign-configured company claims. No provider calls."""
from http.client import HTTPException

from connectors import chives_python_connector as device
from outreach_policy import OutreachBlocked, company_aliases, person_aliases, identity


class CompanyClaimUnavailable(OutreachBlocked):
    global_block = True


def remote_company_claim(folder, row, policy, owner):
    contact = device.compact(row)
    if identity(row)["apollo"] and not contact.get("apollo_id"):
        contact["apollo_id"] = identity(row)["apollo"]
    body = {"campaign": policy["campaign"], "policy": {k: policy[k] for k in ("id", "version", "sha256")},
            "owner": owner, "contact": contact, "company_aliases": sorted(company_aliases(row)),
            "person_aliases": sorted(person_aliases(row))}
    try:
        key = device.KEY.read_text().strip()
        status, result = device.host("outreach-claim", key, body)
    except (OSError, ValueError, TypeError, HTTPException) as exc:
        raise CompanyClaimUnavailable("The shared company claim could not be confirmed. No paid lookup is allowed.") from exc
    if status != 200 or not isinstance(result, dict) or result.get("campaign") != policy["campaign"] or result.get("owner") != owner:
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
