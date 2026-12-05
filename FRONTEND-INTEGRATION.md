# Automatic work-email enrichment: frontend integration

## Hosted inventory email-only batches (API 1.0.5)

This is separate from `enrich`, which processes the local campaign roster.
The existing hosted inventory uses `enrich_backlog` and retains its original
research, qualification decisions, hosted IDs and assignment checks. No model
research, People Search, local-roster import or outreach occurs in this action.
Only unattempted, eligible, unsuppressed hosted records are selected by default;
unavailable and ambiguous attempts are held rather than automatically retried.

Require both `/api/v1/server` capability `hosted_email_backlog: true` and paired
connector capability `connector_hosted_email_backlog: true`. Use the existing
authenticated start command with campaign `Write_your_book_config` and job:

```json
{"action":"enrich_backlog","limit":100,"confirm_live":true}
```

`limit` is an adjustable positive whole-number batch size, independent of the
25-request research limit. It is a maximum number of records, not a promise of
verified addresses. The saved campaign email limit is snapshotted into the job;
an optional `email_lookup_limit` overrides it. Zero pauses lookup and rejects a
new backlog job. No OpenAI or discovery key is needed; the existing iMac People
Enrichment key remains private. Creating a job still requires explicit operator
confirmation of possible Apollo credit use.

The paired device protocol uses POST `/api/python-device/email-{open,next,complete,status}`
with `{campaign,job_id,...}`, using the stable Python job ID. `open` also sends
`{limit,email_lookup_limit,confirm_live:true}`. `next` returns
`{job_id,state,candidate}` where candidate is null or the original hosted record's
`{id,name,company,apollo,linkedin,employerWebsite,expertiseSource,capacitySource,token}`.
States are `open`, `completed`, `stopped`, or `paused`. Only one reservation per
job is outstanding, and repeated `next` must return the same identity and token.
The hosted reservation must be ineligible for the legacy worker's expired-lease
retry. Default selection must exclude prior attempts, suppression and duplicates.

`complete` sends `{campaign,job_id,id,token,outcome,person,reason}`. Outcomes are
`verified`, `unavailable`, or `held`; `verified` proposes independent validation
of the bounded provider person projection, rather than asserting eligibility.
The host rechecks the original identity, evidence, exclusions, verified work email,
duplicate proof and assignment gates, and can downgrade the outcome. Its reply
is `{job_id,id,token,outcome,visible_to_sean}`. The complete acknowledgement is
idempotent and must accept the same reserved token after a paused/stopped run,
while still rechecking identity and suppression. A terminal run never grants
another candidate. `open` and `status` return
`{job_id,state,limit,email_lookup_limit,reserved,verified,unavailable,held,visible_to_sean}`,
with `visible_to_sean` a nonnegative integer count for that batch.

Python persists private intent before the lookup and the exact completion before
acknowledgement. It replays a lost acknowledgement at most once per call; later
batches first reconcile any older unacknowledged receipt. An intent without a
receipt becomes held and never automatically causes a repeated paid request.
Provider identity receipts are shared across duplicate hosted IDs. API progress
reports `processed`, `verified`, `unavailable`, `held`, `lookups_attempted`,
`recovered_receipts`, `visible_to_sean`, `limit`, `stage` and an optional `reason`.
Account/provider errors stop further lookup and preserve partial results.

Offline acceptance tests: dashboard/connector/API/worker routing, batches above
25, adjustable saved limits, explicit confirmation, missing research credentials,
unchanged local roster, provider opt-out and customer/inferred/catch-all flags,
duplicate starts and identities, permission blocks, interrupted attempts and lost
acknowledgements. Test hosts and provider responses are simulated; release checks
must not start a paid production batch.

## Release contract

Python API version `1.0.2` adds automatic email enrichment after qualification,
saved campaign email settings, and email-only catch-up jobs. Existing research
requests still work; they use saved campaign settings. The paired connector in
`connectors/chives_python_connector.py` includes the new operations below.

The hosted frontend source is maintained in a separate workspace. Backend
implementation and passing API tests do not mean the hosted controls are live.
Update the hosted device-operation allowlist, console UI, and downloadable
connector together. Preserve existing qualified/work-email/exclusion gates.

## Saved dashboard control

Use the existing authenticated Python session and campaign selection:

- `GET /api/v1/campaigns/{name}/email-settings`
- `POST /api/v1/campaigns/{name}/email-settings`

POST body:

```json
{"max_lookups_per_job": 100}
```

The field is required and accepts an integer >= 0 or `null`. There is no fixed
five-attempt default and no artificial numeric maximum on this setting.

- `null`: all eligible records in the selected batch; no additional lookup cap.
- `0`: pause email lookup; research can still run, and records remain private
  unless they independently meet the hosted delivery requirements.
- Positive integer: at most this many new email requests in that job.

The response contains `campaign`, `max_lookups_per_job`, `configured`,
`applies_to: "new_jobs"`, and `mode` (`all_qualified_in_batch`, `paused`, `limited`).
`configured` indicates key presence, not a successful permission/credit check.
Settings persist across API restarts. Editing settings does not change a queued
or running job's snapshotted budget.

Recommended UI: an "Automatic work-email lookup" section with an enabled toggle,
an "All qualifying leads in this batch" choice, a custom numeric maximum with
no hardcoded five/25 ceiling, a Save button, and clear saved/error states. State
that new lookups may consume Apollo credits. Do not request provider keys in
the browser. Show enrichment status and held-back reasons on campaign records.

## Paired connector operations

The authenticated hosted device proxy must allow these operation shapes:

```json
{"op":"email-settings","campaign":"Write_your_book_config","token":"PYTHON_SESSION"}
```

```json
{"op":"save-email-settings","campaign":"Write_your_book_config","token":"PYTHON_SESSION","settings":{"max_lookups_per_job":100}}
```

Keep the token inside the existing authenticated transport. Forward local 4xx
JSON error details instead of discarding them. These settings operations start
no research or enrichment requests.

Existing `start` research commands may optionally include `email_lookup_limit`
(nonnegative integer or null). Omission uses the saved setting. Preserve the
existing idempotency key and live-call confirmation.

## Finish emails without repeating research

Expose an optional "Get work emails for qualified leads" action:

```json
{
  "op":"start",
  "campaign":"Write_your_book_config",
  "token":"PYTHON_SESSION",
  "key":"UNIQUE_IDEMPOTENCY_KEY",
  "job":{"action":"enrich","limit":100,"confirm_live":true}
}
```

The email-only `limit` is a positive adjustable batch size. It has no fixed
research-batch ceiling. `confirm_live` must be true. The job uses saved lookup
settings or an explicit `email_lookup_limit` override. It never calls OpenAI.
Already completed lookup attempts are skipped; it does not invent addresses.

## Results and validation

Authenticated campaign records include `email_enrichment.status`, `message`,
`attempts`, and `updated_at`, plus a private relative receipt path when relevant.
Statuses include `verified`, `pending`, `unavailable`, `blocked`, `needs_review`,
and `lookup_started` (interrupted or in progress). Only an independently validated
Apollo match receives a new `email_status: "verified"` and email address.

No address from a model response is promoted to verified. The returned person ID
(when known), full name, and employer are checked. Native search records with
masked surnames retain their Apollo identity; enrichment confirms the researched
full name against that exact record before saving a work email.

Job results include per-lead email statuses. Provider permission, credit, or
rate-limit blocks stop further paid work and return an actionable job failure;
completed research remains saved. A missing address leaves the person private.
No outreach starts from this change.

## Release verification

1. Run the offline suite, including `tests/test_email_delivery.py`.
2. Deploy the updated hosted UI and device allowlist; update the download and
   its displayed checksum using the exact reviewed connector bytes.
3. Update the installed paired connector without replacing its device key.
4. Restart the Python API and check `/health` reports `1.0.2`.
5. From the real dashboard, read/save/read settings, including a value above 25,
   paused, and all qualifying records. These operations spend no provider credits.
6. Verify polling shows the saved values after a page refresh and API restart.
7. A live research/enrichment validation must be separately started by the owner
   with the dashboard's displayed batch size and lookup setting. None was run
   while developing this feature.

## Full Cycle delivery goals in 1.0.3

The paired operator console offers Full Cycle for `Write_your_book_config` when both the local API and the connector advertise support. A start request uses the existing authenticated campaign jobs endpoint and an idempotency key. Example body:

```json
{"action":"full_cycle","target":"100","confirm_live":true}
```

`target` is a positive decimal whole number. The console transmits digits as a string so JavaScript preserves the value. A blank segment searches the configured campaign segments. The saved campaign email limit applies to the entire job. Its existing optional override still requires explicit operator consent. The target is a delivery count and may exceed 25.

The worker opens a hosted goal using the existing paired-device credential. The host records existing visible IDs and checks proposed IDs against prior claims, visible cards, saved exclusions and manual removals. Each subsequent compacted roster snapshot passes the existing qualification, individual work-email verification, duplicate, suppression and access checks. Only a claimed, distinct, currently eligible and visible card absent from the baseline counts. Stop on the exact goal. Surface the confirmed count and remaining shortfall if the search is exhausted, the email budget is reached or the host cannot acknowledge a delivery. Never start outreach. The existing 25,000-row and 32 MiB snapshot transport limits still apply.

Requesting a goal authorizes potentially many paid research and Apollo calls. Installing, opening the page, editing the quantity, checking the device, and running the offline test suite do not start a job.
