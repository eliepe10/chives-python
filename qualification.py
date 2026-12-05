"""Score saved research against the selected campaign's Markdown rules."""

from copy import deepcopy
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from receipt_format import normalize_receipt
from campaigns import qualification_logic_path
from lead_regulator import save_leads

STATUSES = {"strongly_supported", "partially_supported", "unknown", "contradicted"}


def _section(text, title):
    match = re.search(rf"^##\s+{re.escape(title)}\s*\n(.*?)(?=^##\s|\Z)", text, re.M | re.S | re.I)
    if not match:
        raise ValueError(f"Campaign rules are missing the '{title}' section.")
    return match.group(1)


def _setting(text, label):
    values = re.findall(rf"^\s*-\s+{re.escape(label)}:\s*(.+)$", text, re.M | re.I)
    if len(values) != 1:
        raise ValueError(f"Define exactly one '{label}' setting in the campaign rules.")
    return values[0].strip()


def _number(value, label):
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid number for {label}: {value}") from exc
    if not number.is_finite() or number < 0:
        raise ValueError(f"{label} must be a finite, nonnegative number.")
    return number


def load_scoring_rules(campaign_dir):
    path = qualification_logic_path(campaign_dir)
    print(f'DEV: qualification says: "Reading scoring rules from {path}."')
    text = path.read_text(encoding="utf-8")
    campaign = _section(text, "Campaign")
    maximum = _number(_setting(campaign, "Maximum score"), "Maximum score")
    threshold = _number(_setting(campaign, "Qualification threshold"), "Qualification threshold")
    scale_text = _section(text, "Evaluation Scale")
    scale = {name: _number(_setting(scale_text, name), name) for name in STATUSES}
    if any(value > 1 for value in scale.values()):
        raise ValueError("Evaluation scale multipliers must be between 0 and 1.")
    criteria = {}
    blocks = re.finditer(
        r"^###\s+([A-Za-z][A-Za-z0-9_-]*):\s*([^\n]+)\n(.*?)(?=^###\s|\Z)",
        _section(text, "Weighted Criteria"), re.M | re.S,
    )
    for match in blocks:
        identifier, name, body = match.groups()
        if identifier in criteria:
            raise ValueError(f"Duplicate campaign criterion: {identifier}")
        mandatory = _setting(body, "Mandatory").lower()
        if mandatory not in {"true", "false"}:
            raise ValueError(f"Mandatory must be true or false for {identifier}.")
        criteria[identifier] = {
            "name": name.strip(), "weight": _number(_setting(body, "Weight"), identifier),
            "mandatory": mandatory == "true",
        }
    if not criteria or maximum <= 0 or sum(c["weight"] for c in criteria.values()) != maximum:
        raise ValueError("Campaign criterion weights must add up to the positive maximum score.")
    if threshold > maximum:
        raise ValueError("Qualification threshold exceeds the maximum score.")
    disqualifiers = re.findall(r"^\s*-\s+(.+)$", _section(text, "Hard Disqualifiers"), re.M)
    print(f'DEV: qualification says: "Loaded {len(criteria)} criteria. Maximum: {maximum}; threshold: {threshold}."')
    return {
        "criteria": criteria, "scale": scale, "maximum": maximum, "threshold": threshold,
        "hard_disqualifiers": disqualifiers, "rules_path": str(path),
        "rules_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }


def read_research(path):
    print(f'DEV: qualification says: "Opening saved research: {path}. No model request needed."')
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Research must be a JSON object.")
    if "output" in data:
        if data.get("status") != "completed" or data.get("error"):
            raise ValueError("Only a completed, successful API response can be scored.")
        output = data["output"]
        if not isinstance(output, list) or not all(isinstance(item, dict) for item in output):
            raise ValueError("Saved API response has invalid output items.")
        parts = []
        for item in output:
            if item.get("type") != "message":
                continue
            content = item.get("content", [])
            if not isinstance(content, list) or not all(isinstance(part, dict) for part in content):
                raise ValueError("Saved API response has invalid message content.")
            for part in content:
                if part.get("type") == "output_text":
                    if not isinstance(part.get("text"), str):
                        raise ValueError("Saved API response has invalid research text.")
                    parts.append(part["text"])
        if not parts:
            raise ValueError("Saved API response contains no research text.")
        data = json.loads("\n".join(parts))
    if not isinstance(data, dict):
        raise ValueError("The model's research result must be a JSON object.")
    return data


def _text_key(value):
    return " ".join(re.findall(r"\w+", str(value).casefold()))


def score_research(research, rules):
    """Apply deterministic scoring; missing or malformed evaluations never pass."""
    if not isinstance(research, dict):
        raise ValueError("Research must be a JSON object.")
    identity = research.get("prospect_identity")
    if not isinstance(identity, dict) or not isinstance(identity.get("name"), str) or not identity["name"].strip():
        raise ValueError("Research must identify the prospect by name.")
    if not isinstance(identity.get("identity_verification_status"), str):
        raise ValueError("Research must report identity_verification_status.")
    unresolved = research.get("unresolved_information")
    if not isinstance(unresolved, list) or not all(isinstance(item, str) for item in unresolved):
        raise ValueError("Research must include an unresolved_information list of strings.")
    completion = research.get("research_completion_status")
    if not isinstance(completion, str) or not completion.strip():
        raise ValueError("Research must include research_completion_status.")
    evaluations = research.get("criteria_evaluations")
    if not isinstance(evaluations, list):
        raise ValueError("Research must contain a criteria_evaluations list.")
    by_id = {}
    for item in evaluations:
        if not isinstance(item, dict) or not isinstance(item.get("criterion_id"), str):
            raise ValueError("Each criterion evaluation must have a criterion_id.")
        identifier = item["criterion_id"]
        if identifier in by_id:
            raise ValueError(f"Duplicate research criterion: {identifier}")
        if identifier not in rules["criteria"]:
            raise ValueError(f"Research includes an unknown criterion: {identifier}")
        status = item.get("status")
        if not isinstance(status, str) or status not in rules["scale"]:
            raise ValueError(f"Invalid evaluation status for {identifier}.")
        evidence = item.get("evidence")
        if not isinstance(evidence, list) or (status != "unknown" and not evidence):
            raise ValueError(f"Evidence is missing or invalid for {identifier}.")
        for fact in evidence:
            if not isinstance(fact, dict) or not isinstance(fact.get("fact"), str) or not fact["fact"].strip():
                raise ValueError(f"Evidence must include a fact for {identifier}.")
            url = fact.get("source_url")
            if not isinstance(url, str):
                raise ValueError(f"Evidence must include a source URL for {identifier}.")
            parsed = urlsplit(url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ValueError(f"Invalid evidence URL for {identifier}.")
        by_id[identifier] = item
    missing = set(rules["criteria"]) - set(by_id)
    if missing:
        raise ValueError(f"Research is missing criteria: {', '.join(sorted(missing))}")
    disqualifiers = research.get("identified_disqualifiers")
    if not isinstance(disqualifiers, dict):
        raise ValueError("Research must include identified_disqualifiers.")
    for category in ("confirmed", "not_established", "unknown"):
        values = disqualifiers.get(category)
        if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
            raise ValueError(f"Disqualifier category '{category}' must be a list of strings.")
    score = Decimal(0)
    rows, mandatory_unresolved, mandatory_contradicted = [], [], []
    for identifier, criterion in rules["criteria"].items():
        status = by_id[identifier]["status"]
        multiplier = rules["scale"][status]
        points = criterion["weight"] * multiplier
        score += points
        rows.append({
            "criterion_id": identifier, "status": status, "weight": float(criterion["weight"]),
            "mandatory": criterion["mandatory"], "multiplier": float(multiplier), "points": float(points),
        })
        if criterion["mandatory"]:
            if status == "contradicted":
                mandatory_contradicted.append(identifier)
            elif status != "strongly_supported":
                mandatory_unresolved.append(identifier)
        print(f'DEV: qualification says: "{identifier}: {status}; earned {points} of {criterion["weight"]} points."')
    allowed_disqualifiers = {_text_key(value) for value in rules["hard_disqualifiers"]}
    confirmed = disqualifiers["confirmed"]
    recognized = [value for value in confirmed if _text_key(value) in allowed_disqualifiers]
    unrecognized = [value for value in confirmed if _text_key(value) not in allowed_disqualifiers]
    reasons = []
    if recognized or mandatory_contradicted:
        status = "disqualified"
        reasons.extend(f"Confirmed campaign disqualifier: {value}" for value in recognized)
        reasons.extend(f"Mandatory criterion contradicted: {value}" for value in mandatory_contradicted)
    elif mandatory_unresolved or unrecognized or identity.get("identity_verification_status") != "verified":
        status = "needs_review"
        reasons.extend(f"Mandatory criterion is not strongly supported: {value}" for value in mandatory_unresolved)
        reasons.extend(f"Unrecognized disqualifier requires review: {value}" for value in unrecognized)
        if identity.get("identity_verification_status") != "verified":
            reasons.append("Prospect identity has not been verified.")
    elif score >= rules["threshold"]:
        status = "qualified"
        reasons.append("Score meets the threshold, all mandatory criteria are strongly supported, and no hard disqualifier is confirmed.")
    else:
        status = "disqualified"
        reasons.append("Score is below the campaign qualification threshold.")
    print(f'DEV: qualification says: "Score: {score}/{rules["maximum"]}. Decision: {status}."')
    return {
        "score": float(score), "maximum_score": float(rules["maximum"]),
        "threshold": float(rules["threshold"]), "qualification_status": status,
        "criterion_scores": rows, "reasons": reasons,
        "rules_path": rules["rules_path"], "rules_sha256": rules["rules_sha256"],
    }


def _company_key(value):
    words = _text_key(value).split()
    while words and words[-1] in {"llc", "inc", "incorporated", "ltd", "limited", "corp", "corporation"}:
        words.pop()
    return " ".join(words)


def score_saved_response(campaign_dir, leads, response_path, lead_id=None, *, rules=None, preview=False):
    """Match the research to one lead and atomically save its qualification."""
    campaign_dir = Path(campaign_dir)
    research = normalize_receipt(read_research(response_path))
    decision = score_research(research, load_scoring_rules(campaign_dir) if rules is None else rules)
    identity = research["prospect_identity"]
    name = _text_key(identity["name"])
    matches = []
    for index, lead in enumerate(leads):
        lead_name = lead.get("name") or " ".join(str(lead.get(k) or "") for k in ("first_name", "last_name"))
        if lead_id is not None:
            selected = any(str(lead.get(key)) == str(lead_id) for key in ("id", "apollo_id") if lead.get(key) is not None)
        else:
            selected = _text_key(lead_name) == name
        if selected:
            matches.append((index, lead, lead_name))
    if len(matches) != 1:
        raise ValueError("Research must match exactly one campaign lead. Use --lead-id to resolve an ambiguous name.")
    index, lead, lead_name = matches[0]
    partial_discovery_name = False
    if _text_key(lead_name) != name:
        # People Search can return only a first name and masked surname. Bind
        # the researched identity to the explicitly selected Apollo record and
        # employer; the email step independently confirms that ID and full name.
        first = _text_key(lead.get("first_name") or "")
        organization = lead.get("organization") or {}
        saved_company = lead.get("company") or (organization.get("name") if isinstance(organization, dict) else None)
        partial_discovery_name = bool(
            lead_id is not None and not lead.get("name") and not lead.get("last_name")
            and first and (name == first or name.startswith(first + " "))
            and any(re.fullmatch(r"[0-9a-fA-F]{24}", str(lead.get(key) or "")) for key in ("id", "apollo_id"))
            and identity.get("identity_verification_status") == "verified"
            and saved_company and identity.get("current_company")
            and _company_key(saved_company) == _company_key(identity["current_company"])
        )
        visible_surname = re.sub(r"[^A-Za-z]", "", str(lead.get("last_name_obfuscated") or ""))
        if visible_surname and not name.split()[-1].startswith(visible_surname[0].casefold()):
            partial_discovery_name = False
        if not partial_discovery_name:
            raise ValueError("Research prospect name does not match the selected lead.")
    organization = lead.get("organization") or {}
    company = lead.get("company") or (organization.get("name") if isinstance(organization, dict) else None)
    researched_company = identity.get("current_company")
    if company and researched_company and _company_key(company) != _company_key(researched_company):
        raise ValueError("Research company differs from the saved lead; review the identity before scoring.")
    updated = deepcopy(leads)
    if partial_discovery_name:
        updated[index]["name"] = identity["name"]
    updated[index]["qualification_status"] = decision["qualification_status"]
    updated[index]["qualification_score"] = decision["score"]
    updated[index]["qualification"] = {
        **decision, "research_source": str(Path(response_path).resolve()), "research": research,
    }
    hold = lead.get("research_hold")
    if hold:
        receipt = Path(response_path).resolve()
        if receipt != (campaign_dir / hold["response_file"]).resolve():
            raise ValueError("This lead is held for a different saved receipt. Review before replacing it.")
        if hashlib.sha256(receipt.read_bytes()).hexdigest() != hold["sha256"]:
            raise ValueError("The held receipt has changed. The qualification was not updated.")
        updated[index].pop("research_hold", None)
    if preview:
        from outreach_policy import load_policy, refresh, FIELDS, PROVENANCE, CONTACT_FIELDS
        policy = load_policy(campaign_dir)
        if policy:
            refresh(campaign_dir, updated, policy)
            return {**decision, **{k: updated[index].get(k) for k in (*FIELDS, *PROVENANCE, *CONTACT_FIELDS)}}
        return decision
    from outreach_policy import refresh, load_policy, FIELDS, PROVENANCE, CONTACT_FIELDS
    policy = load_policy(campaign_dir)
    refresh(campaign_dir, updated, policy)
    if policy:
        decision = {**decision, **{k: updated[index].get(k) for k in (*FIELDS, *PROVENANCE, *CONTACT_FIELDS)}}
    save_leads(campaign_dir / "leads.jsonl", updated)
    print(f'DEV: qualification says: "Saved {lead_name}: {decision["score"]:g}/{decision["maximum_score"]:g}, {decision["qualification_status"]}."')
    return decision
