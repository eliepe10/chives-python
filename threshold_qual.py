from pathlib import Path
import argparse
import hashlib
import json
import os
import sys
from uuid import uuid4

from campaigns import (
    add_campaign_arguments, print_campaigns, qualification_logic_path, resolve_campaign,
)
from lead_regulator import get_identifiers, prepare_leads, regulate_leads, save_leads
from qualification import load_scoring_rules, score_saved_response
from research_contract import ResearchResultError, research_schema
from email_delivery import EmailBudget, ensure_work_email, enrich_saved_qualified
from outreach_policy import load_policy, FIELDS, PROVENANCE, CONTACT_FIELDS

BASE_DIR = Path(__file__).resolve().parent


def init_config(campaign=None):
    # Initialize the research client only when the research step needs it.
    from openai import OpenAI
    from dotenv import load_dotenv

    print('DEV: threshold_qual says: "Building the research configuration."')
    load_dotenv(BASE_DIR / ".env")
    campaign_dir = resolve_campaign(campaign, base_dir=BASE_DIR)

    rules_path = qualification_logic_path(campaign_dir)
    print(f'DEV: threshold_qual says: "Reading campaign rules from {rules_path}."')
    rules = rules_path.read_text(encoding="utf-8")
    universal_path = BASE_DIR / "universal_research_instructions.md"
    print(f'DEV: threshold_qual says: "Reading shared instructions from {universal_path}."')
    universal = universal_path.read_text(encoding="utf-8")
    print('DEV: threshold_qual says: "Initializing the OpenAI client. No model request sent yet."')
    config = {
        "client": OpenAI(max_retries=0, timeout=180),
        "campaign_dir": campaign_dir,
        "model": os.environ.get("OPENAI_MODEL", "gpt-6-luna"),
        "tools": [{"type": "web_search"}],
        "qualification_logic": rules,
        "universal_research_instructions": universal,
        "email_budget": EmailBudget.from_env(),
    }
    print(f'DEV: threshold_qual says: "Configuration ready for {campaign_dir.name}."')
    return config


def load_leads(path=None, *, campaign=None):
    """Read one lead object per nonblank line from the sourcing output."""
    path = Path(path) if path is not None else (
        resolve_campaign(campaign, base_dir=BASE_DIR) / "leads.jsonl"
    )
    print(f'DEV: threshold_qual says: "Opening lead file: {path}."')
    leads = []
    try:
        with path.open(encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                try:
                    lead = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(
                        f"{path}:{line_number}: Invalid JSON: {exc.msg}"
                    ) from exc
                if not isinstance(lead, dict):
                    raise ValueError(
                        f"{path}:{line_number}: Expected a JSON object for a lead."
                    )
                leads.append(lead)
                print(f'DEV: threshold_qual says: "Loaded lead record {len(leads)} from line {line_number}."')
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"Leads file not found: {path}") from exc
    print(f'DEV: threshold_qual says: "Finished reading {len(leads)} lead record(s)."')
    return leads


def send_prompt(
    client, model, prompt, tools, *, instructions="You are a research assistant.",
    output_schema=None,
):
    """Send one live Responses API request and return the full response."""
    print(f'DEV: threshold_qual says: "Sending a research request to model {model} with {len(tools)} tool(s)."')
    options = {}
    if output_schema is not None:
        options["text"] = {"format": {"type": "json_schema", "name": "chives_research",
                                      "strict": True, "schema": output_schema}}
    response = client.responses.create(
        model=model,
        instructions=instructions,
        input=prompt,
        tools=tools,
        tool_choice="required",
        **options,
    )
    print('DEV: threshold_qual says: "Model response received. The research pigeon has landed!"')
    return response


def research_lead(lead, config):
    """Research one lead, save its raw response, then score and persist the result."""
    prepared, rejected = prepare_leads([lead])
    if rejected:
        raise ValueError("Cannot research a lead without a usable identity.")
    if "campaign_dir" not in config:
        raise ValueError("Research configuration needs campaign_dir. Use init_config(campaign).")
    campaign_dir = resolve_campaign(config["campaign_dir"], base_dir=BASE_DIR)
    rules = load_scoring_rules(campaign_dir)
    if Path(rules["rules_path"]).read_text(encoding="utf-8") != config["qualification_logic"]:
        raise ValueError("Campaign rules changed. Call init_config again before researching.")
    lead = prepared[0]
    if lead.get("research_hold"):
        raise ValueError("A paid research receipt already exists. Review the saved response offline.")
    # Previous model evaluations and scores are outputs, not new research inputs.
    prospect = {key: value for key, value in lead.items()
                if key not in {"qualification", "qualification_score", "qualification_status", *FIELDS, *PROVENANCE, *CONTACT_FIELDS}}
    response_dir = campaign_dir / "research_results"
    response_dir.mkdir(parents=True, exist_ok=True)
    print('DEV: threshold_qual says: "Combining campaign rules and prospect data into a research prompt."')
    prompt = (
        "CAMPAIGN QUALIFICATION RULES:\n\n"
        f"{config['qualification_logic']}\n\n"
        "PROSPECT DATA:\n\n"
        f"{json.dumps(prospect, ensure_ascii=False, indent=2)}"
    )
    response = send_prompt(
        client=config["client"],
        model=config["model"],
        prompt=prompt,
        tools=config["tools"],
        instructions=config["universal_research_instructions"],
        output_schema=research_schema(rules["criteria"], load_policy(campaign_dir)),
    )
    print('DEV: threshold_qual says: "Research request complete for this lead."')
    decision = save_and_score_research(response, lead, {**config, "campaign_dir": campaign_dir}, rules=rules)
    if "email_budget" in config and decision["qualification_status"] == "qualified":
        ensure_work_email(campaign_dir, lead, config["email_budget"])
    return response


def save_and_score_research(response, lead, config, *, rules):
    """Keep a receipt before validating; a bad response cannot overwrite a decision."""
    campaign_dir = Path(config["campaign_dir"])
    response_dir = campaign_dir / "research_results"
    response_dir.mkdir(parents=True, exist_ok=True)
    response_path = response_dir / f"response_{uuid4().hex}.json"
    payload = response.model_dump_json(indent=2)
    with response_path.open("x", encoding="utf-8") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    print(f'DEV: threshold_qual says: "Raw response saved to {response_path}. Scoring starts now!"')
    # Reload after every response so later saves retain earlier results in a batch.
    current_leads = load_leads(campaign=campaign_dir)
    lead_id = lead.get("id")
    if lead_id is None or lead_id == "":
        lead_id = lead.get("apollo_id")
    try:
        decision = score_saved_response(
            campaign_dir, current_leads, response_path, lead_id=lead_id, rules=rules,
        )
    except ValueError as exc:
        # Bind the private hold to the actual request input, never the model's claimed identity.
        ids = get_identifiers(lead)
        matches = [r for r in current_leads if ids & get_identifiers(r)]
        if len(matches) != 1:
            raise RuntimeError("Cannot safely bind the saved receipt to one input lead; batch stopped.") from exc
        record = matches[0]
        record["research_hold"] = {"response_file": str(response_path.relative_to(campaign_dir)),
                                   "sha256": hashlib.sha256(response_path.read_bytes()).hexdigest()}
        if record.get("qualification_status", "pending") == "pending":
            record["qualification_status"] = "needs_review"
        save_leads(campaign_dir / "leads.jsonl", current_leads)
        raise ResearchResultError(str(exc), str(response_path.relative_to(campaign_dir))) from exc
    print(f'DEV: threshold_qual says: "Research, scoring and saving complete: {decision["qualification_status"]}."')
    return decision


def select_research_leads(leads, limit=1, lead_id=None):
    """Share pending-lead selection between the CLI and frontend API."""
    if limit < 1:
        raise ValueError("Research limit must be positive.")
    if lead_id is not None:
        candidates = [lead for lead in leads if any(
            str(lead.get(key)) == str(lead_id) for key in ("id", "apollo_id")
            if lead.get(key) is not None
        )]
        if any(r.get("research_hold") for r in candidates):
            raise ValueError("This lead already has a saved receipt awaiting offline review.")
        if len(candidates) != 1:
            raise ValueError("Lead ID must match exactly one campaign lead.")
    else:
        candidates = [lead for lead in leads if lead.get("qualification_status") == "pending" and not lead.get("research_hold")]
    return candidates[:limit]


def main():
    parser = argparse.ArgumentParser(description="Clean campaign leads; optionally research, score and save them in one run.")
    add_campaign_arguments(parser)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--research", action="store_true", help="Make live model requests, then automatically score and save each result")
    mode.add_argument("--score-response", metavar="FILE", help="Score a saved research result locally, without API calls")
    parser.add_argument("--preview-score", action="store_true", help="Validate and score the saved response without writing anything")
    parser.add_argument("--limit", type=int, default=1, help="Maximum pending leads to research (default: 1)")
    parser.add_argument("--lead-id", help="Select one specific lead for research or saved-response scoring")
    args = parser.parse_args()
    if args.preview_score and not args.score_response:
        parser.error("--preview-score requires --score-response")
    if args.lead_id and not (args.score_response or args.research):
        parser.error("--lead-id requires --research or --score-response")
    if args.limit < 1:
        parser.error("--limit must be a positive integer")
    print(f'DEV: threshold_qual says: "Starting in {"live research" if args.research else "local cleanup/scoring"} mode."')
    if args.list_campaigns:
        print_campaigns(BASE_DIR)
        return
    campaign_dir = resolve_campaign(args.campaign, base_dir=BASE_DIR)
    lead_path = campaign_dir / "leads.jsonl"
    if args.score_response:
        response_path = Path(args.score_response).expanduser()
        if not response_path.is_absolute():
            in_campaign = campaign_dir / response_path
            response_path = in_campaign if in_campaign.is_file() else BASE_DIR / response_path
        decision = score_saved_response(campaign_dir, load_leads(path=lead_path), response_path,
                                        lead_id=args.lead_id, preview=args.preview_score)
        print(f"{'Preview only' if args.preview_score else 'Saved'}: {decision['qualification_status']}")
        return
    print('DEV: threshold_qual says: "Automatic lead cleanup is starting. The regulator has the wheel!"')
    report = regulate_leads(lead_path)
    leads = load_leads(path=lead_path)
    print(f'DEV: threshold_qual says: "Campaign: {campaign_dir.name}"')
    print(f'DEV: threshold_qual says: "Loaded {len(leads)} leads."')
    print(f'DEV: threshold_qual says: "Cleanup saved: {report["duplicates_removed"]} duplicate(s) merged; {report["invalid_leads"]} invalid record(s) archived."')
    if args.research:
        from dotenv import load_dotenv
        load_dotenv(BASE_DIR / ".env")
        selected = select_research_leads(leads, args.limit, args.lead_id)
        print(f'DEV: threshold_qual says: "Selected {len(selected)} lead(s) for research, scoring and saving."')
        if not selected:
            enrich_saved_qualified(campaign_dir, EmailBudget.from_env(), max_records=args.limit)
            print('DEV: threshold_qual says: "No pending leads to research. No model requests sent."')
            return
        from openai import OpenAIError
        try:
            config = init_config(campaign_dir)
            held = []
            for number, lead in enumerate(selected, start=1):
                print(f'DEV: threshold_qual says: "Processing lead {number} of {len(selected)}."')
                try:
                    research_lead(lead, config)
                except ResearchResultError as exc:
                    held.append(str(exc))
                    print(exc, file=sys.stderr)
                    continue
                if config.get("email_budget") and config["email_budget"].blocked:
                    raise RuntimeError(config["email_budget"].blocked + " Saved research is preserved; no further provider requests were sent.")
            if held:
                raise RuntimeError(f"{len(held)} saved research result(s) need offline review. No automatic paid retry.")
            enrich_saved_qualified(campaign_dir, config.get("email_budget", EmailBudget(0)),
                                   exclude={lead.get("id") or lead.get("apollo_id") for lead in selected},
                                   max_records=max(0, args.limit - config.get("email_budget", EmailBudget(0)).used))
            if config.get("email_budget") and config["email_budget"].blocked:
                raise RuntimeError(config["email_budget"].blocked + " Saved research is preserved; no further provider requests were sent.")
        except OpenAIError as exc:
            raise RuntimeError(f"OpenAI research failed: {exc}") from exc
        print('DEV: threshold_qual says: "Research batch complete. Every successful response was scored and saved."')
        return
    print('DEV: threshold_qual says: "Loading complete. No research requests sent."')


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError) as exc:
        sys.exit(f'DEV: threshold_qual says: "Stopped: {exc}"')
