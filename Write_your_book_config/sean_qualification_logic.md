# Campaign Qualification Configuration - Sean Short 

## Campaign
- Client: Blooming Scribe Media
- Campaign: Write Your Book Challenge
- Version: 1.0
- Maximum score: 100
- Qualification threshold: 70
- Outreach policy: sean_nonfiction_outreach

## Evaluation Scale

- strongly_supported: 1.0
- partially_supported: 0.5
- unknown: 0.0
- contradicted: 0.0

## Weighted Criteria

### C01: Earned Subject-Matter Expertise
- Weight: 30
- Mandatory: true

Evaluate whether the prospect possesses meaningful
real-world knowledge, experience, or professional
expertise sufficient to support useful nonfiction.

Evidence may include:
- Industry experience
- Professional accomplishments
- Specialized knowledge
- Business operations
- Credentials
- Research
- Demonstrable results

### C02: Purchasing Power
- Weight: 30
- Mandatory: true

Evaluate whether credible professional or business
indicators suggest the ability to invest $2,997.

Evidence may include:
- Annual business revenue of $100,000–$1,000,000
- Established business operations
- Employees or team size
- Substantial clients or contracts
- Executive or senior professional position
- Established independent practice

Revenue is a targeting signal, not a strict range
or proof of personal liquidity.

Never claim that purchasing power is confirmed
solely through these indicators.

### C03: Existing Source Material
- Weight: 15
- Mandatory: true

Evaluate whether the prospect has sufficient
existing knowledge or experience to develop
useful nonfiction.

Evidence may include:
- Operating methods
- Industry knowledge
- Professional experiences
- Research
- Customer education
- Technical processes
- Stories and frameworks
- Presentations or educational content

Previously published material is not required.

### C04: Professional Track Record
- Weight: 10
- Mandatory: false

Evaluate the strength of the prospect's
established professional or operational history.

Evidence may include:
- Established business history
- Professional recognition
- Customer results
- Industry reputation
- Leadership responsibilities
- Career accomplishments

### C05: Application of Expertise
- Weight: 10
- Mandatory: false

Evaluate whether the prospect's expertise could
support a meaningful professional outcome.

Potential applications:
- Business growth
- Customer education
- Professional authority
- Consulting
- Teaching
- Knowledge preservation
- Differentiation
- Succession planning

The prospect does not need to recognize or
express interest in these opportunities.

### C06: Buying Triggers
- Weight: 5
- Mandatory: false

Evaluate whether identifiable circumstances
make deploying their expertise particularly timely.

Examples:
- Business expansion
- Upcoming speaking engagements
- Consulting launch
- Succession planning
- New methodology
- Educational initiatives
- Existing nonfiction writing project

## Hard Disqualifiers

Reject when credible evidence establishes:

- No meaningful earned expertise
- Insufficient purchasing power
- Desire for authority without real experience
- Primary interest in fiction writing instruction
- Desire for AI to write content without participation
- Unwillingness to verify claims or accept authorship
- Seeking attention rather than creating useful work

Do not infer these conditions from missing evidence.

## Explicit Non-Disqualifiers

Never reject solely because of:

- No existing writing intent
- No published content
- No existing book idea
- No social media presence
- No interest in AI
- No self-identification as an expert
- Preference for shorter nonfiction content
- Lack of business ownership

## Final Decision Rules

A prospect qualifies only when:

1. Weighted score meets the qualification threshold.
2. Every mandatory criterion is strongly supported.
3. No hard disqualifier is confirmed.

Unknown mandatory criteria require additional
research or review.

## Research Standards

- Evaluate each criterion independently.
- Use credible publicly available evidence.
- Provide supporting source URLs.
- Distinguish facts from reasonable inferences.
- Never fabricate evidence.
- Never interpret missing evidence as contradiction.
- Do not modify criterion weights or thresholds.
- Do not infer private financial circumstances.

## Outreach Priority Policy

This policy applies only to this campaign, after the existing qualification
decision. It does not change scores, weights, thresholds, mandatory criteria or
hard disqualifiers. Writing intent is optional. No policy decision automatically
removes or modifies an existing client card.

```outreach-policy
{"id":"sean_nonfiction_outreach","version":"1","campaign":"Write_your_book_config","engine":"reader_teaching_v1","paid_email_priority":"prioritize","one_primary_per_company":true,"company_claim_authority":"paired_host"}
```

Return the campaign's structured outreach fields separately from the criteria.
Use `prioritize` only when the evidence identifies a specific reader, a concrete
topic this person could teach that reader, and a credible source documenting
this person's own explanation, demonstration or documented method. Record the
reader, topic, source URL, personally attributed evidence fact, and one concise
sentence Sean can use to explain the reader benefit. A résumé, title, business
success or a claim that the company educates customers is insufficient alone.

Use `review` when evidence is mainly a résumé, company claims, belongs to a
business partner, lacks a usable specific teaching source, or describes a book
project with unclear publication status. A partner's profile about this person's
own documented work can be evidence; a partner's own methods cannot be credited
to this person. Never substitute company experience for personal attribution.

Use `hold` when credible evidence establishes an already published book or
completed nonfiction project on the proposed topic without evidence of a
different project. Articles, posts and interviews may demonstrate teaching;
they are not automatically a same-topic book. A different project must have
its own source evidence. Missing publication evidence is `not_established`,
not proof that the person has never published. Never invent publication status.

Record `outreach_evidence_status` as `direct_teaching`, `resume_only`,
`partner_attributed` or `unclear`. Attribute a direct teaching fact to the exact
researched full name. Record `outreach_publication_status` as `not_established`,
`published_same_topic`, `project_status_unclear` or `different_project_evidenced`,
with publication facts and source URLs and separate different-project evidence.
Missing or malformed evidence requires review; it must not trigger new research
automatically or fail the unchanged numerical qualification decision.

Only a qualified `prioritize` primary contact may initiate paid email lookup.
Select one primary contact per company in this campaign. Prefer a qualified,
prioritized contact, preserve an established eligible primary, and resolve ties
by stable contact ID. Once a company has an email attempt, do not automatically
switch primary contacts or spend on an alternate. Retain the other records as
alternates; never merge people merely because they work at the same company.
Ambiguous company identity needs review. Publication status, policy version,
receipt provenance and primary selection must be checked again before spending.
The paired host owns a durable company claim shared with its legacy and backlog
workers. The iMac must obtain that same claim before any new paid email request;
an unavailable host cannot be bypassed by a local-only company selection.
