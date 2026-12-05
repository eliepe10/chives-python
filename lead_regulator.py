import json
import argparse
import os
import sys
import tempfile
from pathlib import Path
from copy import deepcopy

from campaigns import add_campaign_arguments, print_campaigns, resolve_campaign

print('DEV: lead_regulator says: "hello from lead_regulator.py!"')

# ============================================================
# LOAD LEADS
# ============================================================

def load_leads(file_path):
    """Load JSON Lines or a legacy JSON list; a new campaign starts empty."""

    path = Path(file_path)
    print(f'DEV: lead_regulator says: "Reading existing records from {path}."')

    if not path.exists():
        print('DEV: lead_regulator says: "No lead file yet. Starting with an empty roster."')
        return []

    with path.open("r", encoding="utf-8") as file:
        if path.suffix.lower() == ".jsonl":
            leads = []
            for line_number, line in enumerate(file, start=1):
                if not line.strip():
                    continue
                try:
                    leads.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise ValueError(f"{path}:{line_number}: Invalid JSON: {exc.msg}") from exc
        else:
            leads = json.load(file)

    if not isinstance(leads, list):
        raise ValueError("Lead file must contain a JSON list.")

    print(f'DEV: lead_regulator says: "Read {len(leads)} existing record(s)."')
    return leads


# ============================================================
# NORMALIZATION
# ============================================================

def normalize_lead(lead):
    """Standardize a lead without discarding existing fields."""

    if not isinstance(lead, dict):
        raise ValueError("A lead must be a dictionary.")
    print('DEV: lead_regulator says: "Tidying one lead. No fields left behind!"')
    lead = deepcopy(lead)

    for key, value in lead.items():
        if isinstance(value, str):
            lead[key] = value.strip()

    if isinstance(lead.get("email"), str):
        lead["email"] = lead["email"].lower()

    if isinstance(lead.get("linkedin_url"), str):
        lead["linkedin_url"] = (
            lead["linkedin_url"]
            .lower()
            .split("?")[0]
            .rstrip("/")
        )

    if not lead.get("qualification_status"):
        lead["qualification_status"] = "pending"

    return lead


# ============================================================
# VALIDATION
# ============================================================

def validate_lead(lead):
    """Verify that a lead has a usable identity."""

    valid = isinstance(lead, dict) and any(
        isinstance(lead.get(key), (str, int))
        and not isinstance(lead.get(key), bool)
        and (key in ("id", "apollo_id") or isinstance(lead[key], str))
        and bool(str(lead[key]).strip())
        for key in ("id", "apollo_id", "email", "linkedin_url")
    )
    print(f'DEV: lead_regulator says: "Identity check: {"passed" if valid else "rejected"}."')
    return valid


# ============================================================
# IDENTITY
# ============================================================

def get_identifiers(lead):
    """Return all available unique lead identifiers."""

    identifiers = set()

    for key, prefix in (("id", "apollo"), ("apollo_id", "apollo"), ("email", "email"), ("linkedin_url", "linkedin")):
        value = lead.get(key)
        if (isinstance(value, (str, int)) and not isinstance(value, bool)
                and (key in ("id", "apollo_id") or isinstance(value, str))
                and str(value).strip()):
            identifiers.add(f"{prefix}:{value}")
    aliases = lead.get("_regulator_identifiers", [])
    if isinstance(aliases, list):
        identifiers.update(value for value in aliases if isinstance(value, str)
                           and value.startswith(("apollo:", "email:", "linkedin:")))
    print(f'DEV: lead_regulator says: "Found {len(identifiers)} identity marker(s)."')
    return identifiers


# ============================================================
# MERGING
# ============================================================

def merge_records(existing, incoming):
    """
    Preserve existing data.
    Fill missing fields using incoming data.
    """

    merged = deepcopy(existing)
    print('DEV: lead_regulator says: "Merging a duplicate and preserving existing details."')

    for key, value in incoming.items():
        if key not in merged or merged[key] in (
            None, "", [], {}
        ):
            merged[key] = deepcopy(value)

    return merged


# ============================================================
# DEDUPLICATION
# ============================================================

def deduplicate_leads(leads):
    """Merge duplicate records using shared identifiers."""

    unique = []
    identity_sets = []
    print(f'DEV: lead_regulator says: "Checking {len(leads)} valid record(s) for duplicates."')

    for lead in leads:
        identifiers = get_identifiers(lead)

        matches = [
            index
            for index, existing_identifiers in enumerate(identity_sets)
            if identifiers & existing_identifiers
        ]

        if not matches:
            unique.append(lead)
            identity_sets.append(identifiers)
            continue

        primary = matches[0]
        identity_sets[primary].update(identifiers)

        for index in reversed(matches[1:]):
            identity_sets[primary].update(identity_sets[index])
            unique[primary] = merge_records(
                unique[primary],
                unique[index]
            )

            unique.pop(index)
            identity_sets.pop(index)

        unique[primary] = merge_records(
            unique[primary],
            lead
        )
        # Keep alternate IDs after merging, so the next import can still
        # recognize a duplicate whose original ID was not the primary one.
        if identity_sets[primary] - get_identifiers(unique[primary]):
            unique[primary]["_regulator_identifiers"] = sorted(identity_sets[primary])

    print(f'DEV: lead_regulator says: "Removed {len(leads) - len(unique)} duplicate record(s)."')
    return unique


def prepare_leads(leads):
    """Normalize, validate and deduplicate in memory without writing files."""
    if not isinstance(leads, list):
        raise ValueError("Leads must be a list.")
    print(f'DEV: lead_regulator says: "Regulating {len(leads)} record(s). Clipboard ready!"')
    valid, rejected = [], []
    for lead in leads:
        if not isinstance(lead, dict):
            print('DEV: lead_regulator says: "Rejected a record that is not a lead object."')
            rejected.append(lead)
            continue
        normalized = normalize_lead(lead)
        if validate_lead(normalized):
            valid.append(normalized)
        else:
            rejected.append(lead)
    final = deduplicate_leads(valid)
    print(f'DEV: lead_regulator says: "Ready: {len(final)} unique lead(s); rejected: {len(rejected)}."')
    return final, rejected


# ============================================================
# SAFE JSON STORAGE
# ============================================================

def save_leads(file_path, leads):
    """Write JSONL or a legacy JSON list atomically."""

    path = Path(file_path)
    print(f'DEV: lead_regulator says: "Saving {len(leads)} record(s) atomically to {path}."')

    path.parent.mkdir(parents=True, exist_ok=True)

    temporary_path = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            suffix=".tmp",
            delete=False
        ) as temporary_file:

            temporary_path = temporary_file.name

            if path.suffix.lower() == ".jsonl":
                for lead in leads:
                    temporary_file.write(json.dumps(lead, ensure_ascii=False, allow_nan=False) + "\n")
            else:
                json.dump(leads, temporary_file, indent=4, ensure_ascii=False, allow_nan=False)

            temporary_file.flush()
            os.fsync(temporary_file.fileno())

        os.replace(temporary_path, path)
        print('DEV: lead_regulator says: "Save complete. Records safely parked."')

    finally:
        if temporary_path and os.path.exists(temporary_path):
            os.remove(temporary_path)


# ============================================================
# MAIN REGULATOR
# ============================================================

def regulate_leads(file_path, incoming_leads=None):
    """
    Load, normalize, validate, deduplicate,
    merge and save campaign leads.
    """

    existing_leads = load_leads(file_path)
    print('DEV: lead_regulator says: "Combining the existing roster with the incoming batch."')

    incoming_leads = (
        incoming_leads if incoming_leads is not None else []
    )

    if not isinstance(incoming_leads, list):
        raise ValueError("Incoming leads must be a list.")

    combined = existing_leads + incoming_leads

    final_leads, rejected = prepare_leads(combined)

    if rejected:
        path = Path(file_path)

        rejected_path = path.with_name(
            f"{path.stem}_rejected.json"
        )

        previous_rejected = load_leads(rejected_path)
        print(f'DEV: lead_regulator says: "Archiving rejected records in {rejected_path}."')

        for record in rejected:
            if record not in previous_rejected:
                previous_rejected.append(record)

        save_leads(rejected_path, previous_rejected)

    save_leads(file_path, final_leads)

    report = {
        "existing_leads": len(existing_leads),
        "incoming_leads": len(incoming_leads),
        "total_processed": len(combined),
        "invalid_leads": len(rejected),
        "duplicates_removed": (
            len(combined) - len(rejected) - len(final_leads)
        ),
        "final_leads": len(final_leads),
        "file_path": str(file_path),
    }

    print(f'DEV: lead_regulator says: "All done: {report["final_leads"]} lead(s), {report["duplicates_removed"]} duplicate(s) merged, {report["invalid_leads"]} invalid record(s) archived."')
    return report


def main():
    parser = argparse.ArgumentParser(description="Normalize and deduplicate saved campaign leads locally.")
    add_campaign_arguments(parser)
    args = parser.parse_args()
    if args.list_campaigns:
        print_campaigns()
        return
    campaign_dir = resolve_campaign(args.campaign)
    regulate_leads(campaign_dir / "leads.jsonl")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        sys.exit(f'DEV: lead_regulator says: "Stopped: {exc}"')
