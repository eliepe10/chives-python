# Campaign outreach policy — integration contract

The owner authorized deployment on December 5, 2026, then separately authorized
manual dashboard job starts. Python `1.1.0` and hosted `1.4.25` are deployed with
the reviewed connector installed. Operator-confirmed manual starts are enabled;
automatic jobs, legacy workers, automatic assignments and general snapshot
commits remain paused. Full Cycle delivery is scoped to an explicitly authorized
active job and new cards; existing cards and prior removals remain protected.
Hosted email-only enrichment is enabled for a newly operator-started, job-scoped
batch with an adjustable size; `automatic_backlog` remains false. Missing current
priority assessments still block lookup and do not trigger automatic research.
The hosted `/health` response reports `campaign_outreach: true`, `paid_jobs: true`,
`manual_jobs: true`, `automatic_jobs: false` and `snapshot_commits: false`.
No production job, assessment migration, research or email lookup was started
to deploy or verify this change.

## Configuration and scoring

`Write_your_book_config/sean_qualification_logic.md` owns Sean's rubric and its
explicit `Outreach policy` setting and `outreach-policy` JSON block. The generic
`outreach_policy.py` engine reads the selected campaign's configuration; it does
not identify clients by name or put Sean's rules into shared instructions.
Campaigns without an outreach policy retain their existing schema and behavior.
A declared but broken policy fails closed, rather than silently disabling itself.

The numeric scorer, weights, threshold, mandatory criteria and disqualifiers are
unchanged. `qualification_status` and `qualification_score` remain separate from
outreach priority. Future research for an enabled campaign adds the fields below
to its strict schema. The model's priority is a proposal; the server derives its
own decision from the evidence. Old or malformed assessments become `review`
without changing numerical qualification or automatically purchasing research.
The earlier ten-person comparison is a read-only analytical report, not an
automatic migration of old research into approved new-format evidence.
After a name/company-only lookup first learns an Apollo ID, the same claim gains
the verified person/organization aliases and the saved assessment hash is rebound
to the strengthened identity before sync. This must not create a second spending
authorization. The staged host must accept a null initial Apollo ID only with
verified full research identity and must validate any later same-owner/attempt
strengthening against the original receipt and existing work-email checks.

## Research and saved-record fields

The eleven assessment fields are:

| Field | Type / values |
|---|---|
| `outreach_priority` | `prioritize`, `review`, `hold` |
| `outreach_reader` | string or null; specific potential reader |
| `outreach_topic` | string or null; concrete teachable topic |
| `outreach_source_url` | string or null; public HTTP(S) teaching source |
| `outreach_reason` | one concise sentence, at most 500 characters |
| `outreach_evidence_status` | `direct_teaching`, `resume_only`, `partner_attributed`, `unclear` |
| `outreach_evidence_fact` | string or null; what this person explained/demonstrated/documented |
| `outreach_evidence_attributed_to` | string or null; exact researched full name |
| `outreach_publication_status` | `not_established`, `published_same_topic`, `project_status_unclear`, `different_project_evidenced` |
| `outreach_publication_evidence` | array of `{fact, source_url}` |
| `outreach_different_project_evidence` | array of `{fact, source_url}` |

A personally attributable teaching source, reader, topic and reason are needed
for `prioritize`. A résumé, another person's material, unclear attribution or
unclear book-project status requires `review`. Same-topic published work with
credible evidence and no different-project evidence requires `hold`. A claimed
different project needs both publication and different-project sources; conflicting
claims require review. Missing publication evidence is not proof of no publication.
Articles and interviews can establish teaching; writing intent is not required.

The saved record also contains:

- `outreach_policy_id`, `outreach_policy_version`, `outreach_policy_sha256`:
  strings identifying the selected campaign policy.
- `outreach_research_receipt_sha256`: SHA256 of the original saved provider
  research receipt; null means missing/unconfirmed and cannot authorize spending.
- `outreach_assessment_sha256`: deterministic digest binding identity, evidence,
  policy/receipt provenance and contact selection.
- `campaign_company_key`: company identity scoped to this campaign.
- `campaign_contact_role`: `primary` or `alternate`.
- `campaign_primary_contact_id`: the original record ID of the company primary.
- `campaign_alternate_contact_ids`: array of retained original contact IDs.
- `campaign_company_ambiguous`: boolean; true prevents spending.

Alternates are retained as separate records. Company identity uses saved company
names, organization IDs and independently known domains, never the returned email
to infer employer identity. Conflicting organization identities/domains require
review. Selection prefers qualified prioritized contacts, preserves an eligible
primary, then uses stable ID order. A previous company attempt freezes the primary
and blocks automatic switching even if another record/path later looks stronger.

## Exact assessment hash

`outreach_policy.assessment_hash` is the reference. Compute SHA256 over UTF-8
compact JSON with recursively sorted keys, no ASCII escaping and no NaN values:

```text
{
  identity: {id, apollo, name, company},
  ...eleven assessment fields listed above,
  outreach_policy_id, outreach_policy_version, outreach_policy_sha256,
  outreach_research_receipt_sha256,
  campaign_company_key, campaign_contact_role, campaign_primary_contact_id,
  campaign_alternate_contact_ids, campaign_company_ambiguous
}
```

Include every named key; use null for a missing value. There are **11 assessment,
4 provenance and 5 contact-selection fields**. The digest does not include itself.
`id` is the original record ID as a string. `apollo` uses `apollo_id`, `apollo`,
`person_id`, or a 24-hex original ID in that order; otherwise null. Name/company
come from the saved research identity, falling back to the canonical record.
Hash equality detects staleness; it is not a substitute for validating saved
evidence or authenticating the canonical record.

## Gates before paid lookup

For an enabled campaign require all of:

1. Existing qualification is `qualified` and existing suppression checks pass.
2. Priority re-derived from matching saved evidence is `prioritize`.
3. This is the unambiguous company `primary`, and primary ID equals record ID.
4. Current policy metadata, receipt hash and assessment hash match.
5. Both local and configured shared company claims authorize this owner.

`ensure_work_email` enforces this for CLI research/automatic email, CLI catch-up,
API research, API email-only jobs and Full Cycle. It reloads original receipts
and retains scores, addresses and qualification decisions when outreach is held.
The hosted-backlog worker applies the same gate to canonical host reservations
before persisting a paid attempt or consuming a lookup budget. Missing metadata
cannot fall back to the old permissive behavior. Raw `fetch_enrichment` and
`enrich_person` require a fresh campaign authorization; unscoped direct calls are
blocked before constructing an Apollo connection. Legacy callers should use the
campaign-aware workflow rather than making a raw paid request.
An authorization is single-use; replaying it directly cannot purchase another lookup.

A campaign lock serializes local paid paths. A private local ledger under
`research_results/outreach_company_claims.json` preserves company claims across
restarts, reordered/imported rosters, removed primaries and local/backlog paths.
Sean's configuration additionally requires `company_claim_authority: paired_host`
so the older hosted worker must participate in the same central claim before
spending. An unreachable claim authority pauses further paid work. Company claims
must not expire or be reset merely because a provider result is unknown.

## Paired frontend protocol

- Authenticated API `/api/v1/campaigns/{campaign}/outreach-policy` returns
  `{campaign, outreach_policy}`. Paired command `outreach-policy` reads it.
- API capability `campaign_outreach` and connector capability
  `connector_campaign_outreach` indicate this contract.
- Connector compact rows carry all assessment, provenance and contact fields.
- `sean-begin` and `email-open` carry
  `outreach_policy: {id, version, sha256}`. Descriptor parsing in the standalone
  connector reads campaign metadata only; it does not make priority decisions.
- A canonical `email-next` reservation includes `qualification_status: qualified`,
  existing identity fields and the complete assessment/provenance/contact fields.
  Python re-derives the priority and verifies its hash, policy, role and identity.

Before every new paid local/backlog lookup, POST paired endpoint
`/api/python-device/outreach-claim`:

```text
{
  campaign,
  policy: {id, version, sha256},
  owner: "local:<original local ID>" | "backlog:<original hosted ID>",
  attempt_id: <stable 32-character lowercase hex>,
  identifiers: {local_record_id, hosted_prospect_id, apollo_id},
  job_id: <original backlog job ID or null>,
  reservation_token: <original backlog reservation token or null>,
  contact: <canonical connector compact row>,
  company_aliases: ["name:...", "domain:...", "org:..."],
  person_aliases: ["record:...", "apollo:...", "name:..."]
}
```

Response:

```text
{campaign, owner, attempt_id, granted: boolean, primary_contact_id, company_key}
```

The host independently derives aliases from canonical data, checks the policy,
qualification, priority, original identity, suppression and primary role, and
claims atomically in a table shared by its legacy worker and backlog worker.
Backlog job/token must match its canonical reservation; reuse that reservation
rather than granting a second attempt. Unused identity/context fields are null.
Preserve original local, original hosted and Apollo IDs as separate identifiers;
normal reconciliation must not silently change the owner identity. Do not trust
browser flags or supplied aliases alone. An existing same-owner, same-attempt
claim is idempotent; a different attempt, owner/contact/path is denied even for a
duplicate of the same person. Python persists the attempt ID as a pending company
claim before the RPC. A lost acknowledgement reuses that exact ID; it does not
create a fresh one or purchase an email. The ACK must echo the exact attempt ID.

Historical host AND iMac attempts must be reconciled before new spending. Compact
rows include bounded `email_enrichment: {status, attempts, http_status}` without
messages or private receipt paths. Reconcile these histories only when a complete
policy-bearing `sean-begin/page/commit` snapshot is accepted; do not enable legacy
or backlog paid work before that reconciliation. Locally, the authorizer also
checks historic campaign attempts directly before each claim, including private
unavailable/failed records. A different owner/path is held even if a previous
attempt predates this policy or has never appeared on a client card. Do not modify
existing cards while seeding claims. A denial holds the contact; invalid acknowledgement or
host outage pauses the job before additional provider work. Python requires an
acknowledgement of the exact campaign, owner, attempt and primary ID before spending.

Keep existing client cards intact. Apply the new policy prospectively to paid
lookups and new assignments; do not let missing new fields withdraw or mutate
already visible cards. Old paid receipts may be acknowledged/replayed without
another lookup, using the existing identity, suppression and assignment checks.

## Offline validation

Run from the isolated checkout with an installed project environment:

```bash
/Users/emersonliepe/Chives/chives-python/.venv/bin/python -B -m unittest discover -s tests
```

The fixture harness blocks real socket connections. Tests cover all priority
branches, publication ambiguity, partner attribution, required reader/source,
unchanged numeric decisions and other campaigns, legacy/malformed receipts,
primary/alternate retention, persistent cross-path claims, central outages,
direct helper bypass, Full Cycle, hosted backlog, CLI and API email paths,
structured output, compact transfer, descriptor/hash agreement and read-only
score preview. No production configuration, cards or provider jobs are used.

## Explicit cached assessments for legacy hosted records

New Python-managed assessments use normal compact roster sync. For an original
hosted record that never existed in `leads.jsonl`, `outreach_transfer.py` provides
an explicit `prepare_cached_assessments` (read-only) and `transfer_cached_assessments`
helper. Nothing invokes transfer automatically. It never calls research,
enrichment, scoring or assignment and never writes the roster. Missing matched
cached evidence remains review/blocked; no receipt is fabricated or purchased.

Bindings must supply original `hosted_id`, optional `apollo_id`, full `name`,
`company`, canonical `qualification_status: qualified`, original `expertiseSource`
and `capacitySource`, and `research_source` pointing inside the campaign's existing
`research_results` archive. Both evidence URLs and verified full identity must
match the saved receipt. The host independently checks its original qualification
and evidence; the binding cannot change them. All company contacts in the review
batch are selected together before pagination, with final global conflicts still
controlled by the host. No hosted research export is assumed to exist.

The paired `sean-priorities` endpoint receives `{campaign,policy,rows}`. Each row
contains original `hosted_id` (used as `id` when hashing), `apollo_id`, name,
company, expertise/capacity URLs, the complete assessment/provenance/contact
fields, and `expected_outreach_assessment_sha256`. The latter is revision metadata,
excluded from the assessment hash: null means create-only; an update requires
the current canonical hash. An identical current incoming hash may replay
idempotently. A different incoming assessment may replace only when the expected
hash matches the current one; otherwise the entire page is rejected with 409.
Validate identity, evidence and revisions before any assessment writes.

Pages are bounded to 100 rows and 512 KiB. The host acknowledges HTTP 200 with
`{status:200,received:<exact page count>,eligible:<count>,revision_checked:true}`.
An older handler without the revision acknowledgement is rejected. Python checks
policy and source-receipt fingerprints again before every page; it never silently
replays a superseded page. Original research paths are not transmitted. This
operation stores assessments only; scores, email proofs, prospect bodies and
existing client cards must stay unchanged.
