"""The research output contract shared by model requests and qualification."""


class ResearchResultError(ValueError):
    """Research was saved but could not be validated or scored."""

    def __init__(self, reason, response_file):
        self.reason = reason
        self.response_file = response_file
        super().__init__(
            f"Research completed but could not be scored: {reason} "
            f"Saved response: {response_file}. No automatic paid retry was made."
        )


def research_schema(criteria, outreach_policy=None):
    """Require the exact field names and types consumed by the scoring engine."""
    print(f'DEV: research_contract says: "Setting the output contract for {len(criteria)} campaign criteria."')
    def obj(properties):
        return {"type": "object", "properties": properties,
                "required": list(properties), "additionalProperties": False}

    def array(items):
        return {"type": "array", "items": items}

    text = {"type": "string"}
    evidence = obj({"fact": text, "source_url": text})
    properties = {
        "prospect_identity": obj({
            "name": text, "current_company": text, "current_position": text,
            "identity_verification_status": {"type": "string", "enum": ["verified", "unverified", "ambiguous"]},
            "identity_evidence": array(evidence),
        }),
        "criteria_evaluations": array(obj({
            "criterion_id": {"type": "string", "enum": list(criteria)},
            "status": {"type": "string", "enum": ["strongly_supported", "partially_supported", "unknown", "contradicted"]},
            "evidence": array(evidence), "assessment": text,
        })),
        "identified_disqualifiers": obj({
            "confirmed": array(text), "not_established": array(text), "unknown": array(text),
        }),
        "unresolved_information": array(text),
        "research_completion_status": text,
    }
    if outreach_policy is not None:
        nullable = {"type": ["string", "null"]}
        properties.update({
            "outreach_priority": {"type": "string", "enum": ["prioritize", "review", "hold"]},
            **{key: nullable for key in ("outreach_reader", "outreach_topic", "outreach_source_url",
                                        "outreach_evidence_fact", "outreach_evidence_attributed_to")},
            "outreach_reason": text,
            "outreach_evidence_status": {"type": "string", "enum": ["direct_teaching", "resume_only", "partner_attributed", "unclear"]},
            "outreach_publication_status": {"type": "string", "enum": ["not_established", "published_same_topic", "project_status_unclear", "different_project_evidenced"]},
            "outreach_publication_evidence": array(evidence),
            "outreach_different_project_evidence": array(evidence),
        })
    return obj(properties)
