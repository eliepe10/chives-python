"""Conservative compatibility for the earlier Chives research output. No provider calls."""

from copy import deepcopy


def _alias(row, old, new):
    if old in row:
        if new in row and row[new] != row[old]:
            raise ValueError(f"Conflicting {old} and {new} fields in saved research.")
        row[new] = row.pop(old)


def _sources(row):
    choices = [row[key] for key in ("source_urls", "sources") if key in row]
    if len(choices) > 1 and choices[0] != choices[1]:
        raise ValueError("Conflicting source lists in a saved criterion.")
    return choices[0] if choices else None


def normalize_receipt(raw):
    """Never pair multiple free-text claims and URLs by position or infer evidence."""
    result = deepcopy(raw)
    _alias(result, "criteria_evaluation", "criteria_evaluations")
    _alias(result, "disqualifiers", "identified_disqualifiers")
    identity = result.get("prospect_identity")
    if isinstance(identity, dict):
        _alias(identity, "company", "current_company")
        _alias(identity, "title", "current_position")
        for item in (identity.get("identity_evidence") if isinstance(identity.get("identity_evidence"), list) else []):
            if isinstance(item, dict) and isinstance(item.get("source_urls"), list) and len(item["source_urls"]) == 1:
                if "source_url" in item and item["source_url"] != item["source_urls"][0]:
                    raise ValueError("Conflicting sources on a saved identity fact.")
                item["source_url"] = item["source_urls"][0]
    completion = result.get("research_completion_status")
    if isinstance(completion, dict):
        status = completion.get("status")
        if isinstance(status, str) and status.strip().casefold() in {"complete", "completed", "completed_with_unresolved_items"}:
            result["research_completion_status"] = status
    evaluations = result.get("criteria_evaluations")
    if not isinstance(evaluations, list):
        return result
    for row in evaluations:
        if not isinstance(row, dict):
            continue
        evidence = row.get("evidence")
        if not isinstance(evidence, list):
            continue
        if any(isinstance(item, str) for item in evidence):
            sources = _sources(row)
            if (len(evidence) != 1 or not isinstance(evidence[0], str)
                    or not isinstance(sources, list) or len(sources) != 1
                    or not isinstance(sources[0], str)):
                raise ValueError("A criterion has text evidence without unambiguous fact-to-source attribution.")
            row["evidence"] = [{"fact": evidence[0], "source_url": sources[0]}]
    return result
