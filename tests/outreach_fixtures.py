"""Synthetic campaign evidence and canonical hosted reservations for offline tests."""
from pathlib import Path
from outreach_policy import load_policy, FIELDS, assessment_hash, company_aliases, digest


def direct_fields(name):
    return dict(outreach_priority="prioritize", outreach_reader="Owners of small specialist practices",
                outreach_topic="Documenting an operational teaching method", outreach_source_url="https://example.org/teaching",
                outreach_reason="This person's documented method could help practice owners improve their operations.",
                outreach_evidence_status="direct_teaching", outreach_evidence_fact="The named person explains a concrete operating method in a recorded lesson.",
                outreach_evidence_attributed_to=name, outreach_publication_status="not_established",
                outreach_publication_evidence=[], outreach_different_project_evidence=[])


def with_outreach(research, **changes):
    return {**research, **direct_fields(research["prospect_identity"]["name"]), **changes}


def ticket(folder, row):
    p = load_policy(folder)
    row.update(direct_fields(row["name"]), qualification_status="qualified", outreach_policy_id=p["id"],
               outreach_policy_version=p["version"], outreach_policy_sha256=p["sha256"],
               outreach_research_receipt_sha256="a" * 64, campaign_contact_role="primary",
               campaign_primary_contact_id=row["id"], campaign_alternate_contact_ids=[], campaign_company_ambiguous=False)
    row["campaign_company_key"] = Path(folder).name + ":" + digest(sorted(company_aliases(row)))
    row["outreach_assessment_sha256"] = assessment_hash(row)
    return row
