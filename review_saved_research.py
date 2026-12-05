"""Inspect archived research with zero provider calls. Never assign, enrich or qualify."""
import argparse
import hashlib
import json
from pathlib import Path
import re

from lead_regulator import load_leads, save_leads
from qualification import read_research, load_scoring_rules, _text_key, _company_key, score_research
from receipt_format import normalize_receipt


def receipt_review(path, rules):
    raw = read_research(path)
    identity = raw.get("prospect_identity")
    if not isinstance(identity, dict):
        raise ValueError("Missing prospect identity in saved research.")
    rows = raw.get("criteria_evaluations", raw.get("criteria_evaluation"))
    if not isinstance(rows, list):
        raise ValueError("Missing criterion evaluations.")
    statuses = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Unrecognized evaluation format.")
        key, status = row.get("criterion_id"), row.get("status")
        if not isinstance(key, str) or key not in rules["criteria"] or key in statuses:
            raise ValueError("Unknown or duplicate criterion in receipt.")
        if not isinstance(status, str) or status not in rules["scale"]:
            raise ValueError("Unrecognized criterion rating.")
        statuses[key] = status
    if set(statuses) != set(rules["criteria"]):
        raise ValueError("Incomplete criterion set.")
    reason = None
    try:
        score_research(normalize_receipt(raw), rules)
    except ValueError as exc:
        reason = str(exc)
    return {"name": identity.get("name"), "company": identity.get("current_company") or identity.get("company"),
            "reported_ratings": statuses,
            "mandatory_not_strongly_supported": [k for k, c in rules["criteria"].items()
                                                 if c["mandatory"] and statuses[k] != "strongly_supported"],
            "scorer_error": reason, "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest()}


def reconcile_history(store, settings):
    """Backfill a private hold for a failed job only on exact, unambiguous roster identity."""
    from chives_api.settings import campaign_path
    with store.connect() as db:
        jobs = db.execute("SELECT id,campaign,error,payload,result FROM jobs WHERE action='research' AND status='failed' AND error LIKE '%Saved response:%'").fetchall()
    for job in jobs:
        try:
            old = json.loads(job["result"]) if job["result"] else {}
            if not isinstance(old, dict) or "receipt_review_v1" in old or "research_holds" in old:
                continue
            pattern = r"(?:^|\s)Saved response: (research_results/response_[0-9a-f]{32}\.json)(?=[.\s]|$)"
            names = set(re.findall(pattern, job["error"]))
            if len(names) != 1:
                continue
            relative, = names
            folder = campaign_path(settings.campaign_root, job["campaign"])
            path = folder / relative
            if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
                continue
            review = receipt_review(path, load_scoring_rules(folder))
            # The migration never promotes a historical lead; local scoring is a separate operation.
            if not review["scorer_error"]:
                state = "available_for_offline_scoring"
            else:
                name, company = _text_key(review["name"] or ""), _company_key(review["company"] or "")
                roster_path = folder / "leads.jsonl"
                rows = load_leads(roster_path)
                targeted_id = json.loads(job["payload"]).get("lead_id")
                def match(row):
                    if not isinstance(row, dict) or len(name.split()) < 2 or not company:
                        return False
                    org = row.get("organization")
                    saved_company = row.get("company") or row.get("company_name") or (org.get("name") if isinstance(org,dict) else "")
                    saved_name = row.get("name") or row.get("full_name") or " ".join(str(row.get(k) or "") for k in ("first_name","last_name"))
                    if targeted_id is not None and not any(str(row.get(k)) == str(targeted_id) for k in ("id","apollo_id") if row.get(k) is not None):
                        return False
                    return _text_key(saved_name) == name and _company_key(saved_company or "") == company
                candidates = [row for row in rows if match(row)]
                state = "review_identity_offline"
                if len(candidates) == 1:
                    row = candidates[0]
                    hold = {"response_file": relative, "sha256": review["sha256"]}
                    if row.get("research_hold") == hold:
                        state = "held_for_offline_review"
                    elif row.get("qualification_status", "pending") == "pending" and not row.get("qualification") and not row.get("research_hold"):
                        row.update(qualification_status="needs_review", research_hold=hold)
                        save_leads(roster_path, rows)
                        state = "held_for_offline_review"
                    else:
                        state = "existing_decision_preserved"
            old["receipt_review_v1"] = {"state": state, "response_file": relative,
                                        "sha256": review["sha256"], "mandatory_not_strongly_supported": review["mandatory_not_strongly_supported"]}
            with store.connect() as db:
                db.execute("UPDATE jobs SET result=? WHERE id=? AND status='failed'", (json.dumps(old),job["id"]))
        except (ValueError, OSError, TypeError, KeyError):
            # One unreadable historical record cannot block API startup or authorize new work.
            print("Historical receipt could not be reconciled. Existing evidence retained for manual review.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign_directory", type=Path)
    parser.add_argument("response_file", type=Path)
    args = parser.parse_args()
    print(json.dumps(receipt_review(args.response_file, load_scoring_rules(args.campaign_directory)), indent=2))
