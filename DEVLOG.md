# Development log

## December 5, 2026 — Manual dashboard job starts

The owner authorized restoring manual dashboard starts while leaving automatic
work stopped and Sean's existing cards unchanged. Hosted `1.4.25` separates
operator-confirmed starts from automatic workers: `paid_jobs` and `manual_jobs`
are true; `automatic_jobs`, `legacy_workers`, `automatic_assignment` and general
`snapshot_commits` remain false. Full Cycle transfer/delivery is restricted to
an active, explicitly authorized job rather than background roster ingestion.
Existing card contents and prior manual removals remain protected.

The initial `1.4.24` rollout still blocked the hosted email-only backlog path.
Final release `1.4.25` (`21b70ce`, hosted devlog commit `acfdbb7`) restores that
path only for a newly operator-started job, with the operator's adjustable batch
size. Live health confirms `hosted_backlog`, `manual_hosted_backlog` and
`hosted_backlog_job_scoped` true while `automatic_backlog` remains false. Existing
reservations/retries are not automatically resumed, and current priority,
primary-contact, suppression and verified-email checks still apply. All 14
pending hosted records currently lack priority assessments, so zero are eligible
for paid lookup; no assessments were fabricated or automatically researched.

The final hosted rollout passed **21 offline checks**. An offline fixture caught and
fixed a review-only lead being privately saved in a way that could block a later
valid delivery. The corrected fixture delivers one verified new card for the
authorized goal, preserves the existing card and manual removal, and rejects
further transfer after the job ends. No production start request or paid provider
call was used for verification. The frontend reported unchanged fingerprints for
**95 existing cards and 655 prospects** after deployment and heartbeat.

Python remains healthy at `1.1.0`; no backend restart was required. Read-only
local checks found zero queued/running jobs, unchanged status counts (six
completed, one completed-with-holds, three failed, one paused), and the same
49-record lead-file SHA256 recorded below. Existing pending email inventory,
research retries and the paused Python job were not resumed. No job was started
by this enablement.

## December 5, 2026 — Outreach policy deployment

The owner authorized backend and frontend deployment while preserving Sean's
existing cards and starting no paid jobs. The active project was fast-forwarded
from `0ee964e` to the tested `8ce5e8d` source (code revision `1267cfa`). The prior
API stopped with zero queued/running jobs. After the owner entered the existing
password locally, `/health` confirmed version `1.1.0`; the queue remained empty.
All **102 repository tests passed offline** again from the active project.

The 49-record campaign lead file retained SHA256
`ff99fb4b635366534e7621ad3035f9456b09625a6810ac618d4bd3ec9bfc52b4`.
Sean's campaign policy descriptor retained SHA256
`3b20bf16556da42b17e9c0f7b34ec281532bb0aa7451883a23b07beb63fa13dc`.
The reviewed connector was installed with SHA256
`367870752d6ac652563abad07a93fab10fbee16f1f12921595bb2f243b89c749`,
preserving the existing pairing and launch configuration. The previous connector
and a private rollout checkpoint are retained under `.chives/deployment-backups`.
Hostinger `1.4.23-r2` (hosted commit `59e8b9d`) is deployed. Hosted verification
passed 20 offline suites including compatibility with the prior production
database layout. A first startup preflight stopped before writable-store access
because it expected a suppression table absent from the old schema; the corrected
preflight was tested against that schema before successful activation. Sean's
existing cards remained **95 → 95** and total prospects **655 → 655**, with card,
visibility and access fingerprints identical.

The existing LaunchAgent restarted the reviewed connector, retaining its pairing.
Direct checks confirmed local `/health` version `1.1.0`, hosted `/health` release
`1.4.23`, the exact connector checksum above and `campaign_outreach: true`.
Hosted `paid_jobs` and `snapshot_commits` remain false; automatic assignment is
also paused. No research, sourcing, email lookup, assessment backfill or delivery
job was started during this rollout. The existing paused local job was not
resumed; all local job status counts and the campaign lead fingerprint remained
unchanged. Live heartbeat verification at 2:44:32 p.m. Denver confirmed the
paired iMac connected and healthy, with the exact campaign policy descriptor.
The hosted queue's last read showed zero running work and zero outstanding
reservations; 14 pending email records and three dormant research retries were
left paused. The four hosted fingerprint sets matched at startup, 95 seconds
before the heartbeat. This release does not recompute those fingerprints after
startup, so a separate post-heartbeat fingerprint measurement was not available.
The operator session had expired, preventing an independent authenticated Python
capability read through the console; no password or credential was reset.

## December 5, 2026 — Campaign outreach policy (staged 1.1.0)

Implemented on the isolated `sean-outreach-priority` branch. Nothing from this
change is deployed or installed, and no existing campaign data or client cards
were modified. Sean's policy lives in the selected campaign Markdown with an
explicit policy setting. Shared scoring and universal instructions remain generic;
weights, mandatory criteria, threshold and numerical qualification are unchanged.

Campaign-enabled structured research and saved leads carry `prioritize`, `review`
or `hold`, a reader/topic/source/one-sentence reason, personal attribution and
publication/project evidence. The server derives priority rather than trusting
the model's proposal. Legacy, missing, stale or malformed evidence requires review
without automatic research. Company aliases select one primary per campaign;
other people remain separate alternates. Claims survive restart and prevent
automatic switching to another contact or payment path.

All local email entry points, including Full Cycle and hosted backlog, check
current evidence, primary role and campaign policy before a paid attempt or
budget increment. Raw Apollo helpers require campaign authorization. Sean's
configured paired-host claim authority also coordinates the legacy hosted worker;
outages fail closed. Existing verified emails and qualification are preserved
when outreach is held. The standalone connector carries the exact campaign
descriptor and complete decision/provenance fields for staged frontend enforcement.

The matching frontend contract is in `OUTREACH-POLICY-INTEGRATION.md`; it was sent
to the frontend chat with explicit instructions not to deploy or change cards.
Offline regression checks cover unchanged scoring and unrelated campaigns, all
priority branches, one primary with retained alternates, every email path,
legacy/stale evidence, source-helper bypass and shared-claim outages. No live
provider requests, production jobs, service restart or connector install occurred.

Replay/history hardening adds a durable attempt ID echoed by the shared host,
separate original local/hosted/Apollo identifiers and backlog job/reservation
binding. Lost claim ACKs retain a pending company claim and reuse the same ID
before any paid-email intent. Raw authorization is single-use. Historical local
attempts are checked before a different contact/path can spend; compact sync also
carries bounded attempt history for host reconciliation without exposing paths.
The host must reconcile a complete policy-bearing roster before enabling new
legacy/backlog spending. These are staged protocol changes, not a production
migration. **98 repository tests pass offline** with actual sockets prohibited.

The staged frontend passed 17 offline host suites against `2b65583`, covering
priority/primary exclusions, forged or stale proof, cross-path duplicate spend,
attempt/reservation validation, historical failures and preservation of existing
cards and scores. Follow-up integration adds an explicit bounded cached-assessment
transfer for original hosted IDs, with expected-revision acknowledgement to block
superseded pages. It does not export/research missing inventory or run automatically.
Name/company-only provider matches now strengthen the existing company aliases
and rebind the assessment hash when Apollo first returns an ID. Saved verified
email reuse still makes no repeated request. **102 local repository tests pass
offline** against Python commit `1267cfa`.

Final compatibility passed **19 offline hosted suites** against that exact Python
revision, including clean-patch reproduction (hosted staging commit `2970b40`).
Checks cover UUID-only lookup and same-owner identity strengthening, cached-email
reuse without another request, revision-checked atomic stale-page rejection,
100-row/512 KiB transfer boundaries, and preservation of existing card bodies,
versions and qualification. A staged host display-length mismatch was corrected
without weakening full-text privacy checks. Legacy records without matched cached
assessments remain blocked. The frontend chat retains the matching patch and QA
report. No production access, deployment, installation, paid calls, backfill or
existing-card changes occurred during this implementation and compatibility QA.

## December 5, 2026 — Existing hosted email backlog (1.0.5)

The older hosted email inventory was separate from the iMac campaign roster and
could not use the iMac's configured enrichment key. Added `enrich_backlog` and
paired-device capabilities for adjustable email-only batches over the original
hosted records. Research and sourcing are never called; records are not imported
into the local campaign file or assigned synthetic modern qualification scores.
The existing saved email limit applies across the batch. No fixed five-attempt
limit or research batch ceiling applies to the operator-selected batch size.

The host owns eligibility, suppression, reservation and final verified-email
assignment checks. Python retains a private intent before each provider call,
archives the original response, and sends only the bounded verification fields
needed by the host, including negative and nested verification flags. Keys stay
on the iMac. Duplicate starts are idempotent. Duplicate provider identities reuse
their receipt. Lost acknowledgements can be replayed; an interrupted attempt
without a receipt is held rather than automatically paid again. Default hosted
selection excludes previous attempts and unavailable records. Account errors
pause the batch with saved partial progress.

Validation: 72 repository tests passed offline, including 17 new backlog checks.
Coverage includes the actual single-request Apollo code with simulated HTTP,
no OpenAI/search calls, unchanged campaign file, adjustable batches and saved
limits, explicit consent, provider errors, duplicate identities and lost ACKs.
No production batch, paid lookup, research request or outreach was started for
this implementation. Hosted deployment and runtime activation are tracked below.

### Hosted integration and activation

The frontend workspace ran the exact `eebdbaa` Python worker and reviewed connector
against its hosted SQLite implementation in a temporary test database, using
14 synthetic provider responses. Three valid fixtures became redacted client-visible
cards, one was unavailable and ten were held. Original hosted IDs and research
were unchanged. Both simulated
disconnect cases recovered after stop/restart with zero repeated lookups; all
14 hosted checks passed. Provider opt-out and suppression fields remain intact.
The frontend task retained `Chives-1.4.20-Contract-QA.zip` with its report,
harnesses, logs and reproduction steps, SHA256
`05aa8a5287126cef13c9b2e5837cac5e876e9fe339a6732483acdfbd30bdcf90`.

Hostinger release 1.4.20 is deployed. Its connector download, repository source
and installed iMac connector match SHA256
`9b0f3b7a2d43249528a199aad6653c99aebf381e3670f65dadc1cdc3f1d9304e`.
The existing live Full Cycle job was allowed to finish before activation. After
the owner restarted Python, `/health` returned 1.0.5, and authenticated `/server`
confirmed the backlog capability and configured enrichment key. A 556-record
request with `confirm_live:false` returned 422 and added no job. The short-lived
verification session was revoked.

Independently inspected `/operator` in Safari: it now reports the paired iMac
and Python API connected and separates eligible unattempted records from
unavailable, held and reserved records. Its link opens
`/control/python#hosted-email`. No production email-backlog batch was started.

After the owner signed in, independently verified the real Safari console shows
Python 1.0.5, a loaded saved email setting, the `Get work emails for existing
hosted leads` action and the `Existing hosted prospects to check` input. Changed
that input from 10 to 437 to verify adjustment beyond the research-only ceiling.
The live-provider authorization checkbox remained unchecked, `Start job` remained
disabled and the queue showed no running/waiting jobs. The page was left ready
for operator review; no paid batch was authorized or started.

## December 5, 2026 — Verified catch-all receipts (1.0.4)

The authorized one-person live test exposed a blanket catch-all rejection. Apollo
can verify an individual mailbox on a catch-all domain. Such results now require
verified status, an explicit `allow` verdict, high identity confidence and an
affirmative reveal flag. Shared, personal, unsubscribed, customer-supplied,
inferred and unverified addresses remain held. The real catch-all flag, verdict
and match confidence survive storage and connector transfer.

When enrichment omits an employer domain, matching saved company data can supply
it; the email itself is never used to infer the employer's domain. A held paid
receipt can be revalidated locally without another provider call, preserving the
original receipt and attempt count. The live receipt was recovered this way with
network access disabled after a public primary source confirmed the company site.

The research instructions also clarify that a criterion asking for public
business indicators does not require private financial disclosure. Campaign
criteria, mandatory gates, weights and threshold were unchanged. The live test
used one discovery search, two model responses and two enrichment requests (one
permission rejection, one successful response). Original evidence remains private;
no outreach was sent. A verified email is provider evidence, not a delivery guarantee.

Validation: all 55 repository tests passed offline. Of 78 older workspace checks,
75 passed; three expect invalid research to leave a lead pending, which conflicts
with the separately merged 1.0.3 receipt-hold behavior. They are unrelated to this
email change. Hosted compatibility and actual Sean assignment are verified
separately from the local receipt recovery.

### Production verification

Hostinger release 1.4.18 added the corresponding hosted validation. The production
download, reviewed repository connector and installed iMac connector match SHA256
`3a81b980b40950f256f660390ee1238c28f249d598a1e093efae1800de4c5f7c`.
After the owner restarted Python and entered the password locally, `/health`
returned version 1.0.4 and status `ok`.

Independently checked the real owner controls: the live-test identity has exactly
one visible assignment, and its private review says `Verified work email`.
Sean's actual preview increased from 74 to 75 qualified prospects; the new card's
company and evidence match the saved research. Existing contact-sharing restrictions
remain enabled. No new provider requests were made during receipt recovery or
delivery verification, and no outreach was sent. Private contact data and receipts
are excluded from Git.

## December 5, 2026 — Full Cycle delivery targets (1.0.3)

Full Cycle accepts the desired number of new qualified people with verified individual work emails visible in Sean’s workspace. It pages through configured Apollo searches, checks suppressions, reuses saved research, enriches after qualification and reconciles against hosted assignment receipts. The stored campaign email limit applies across the entire goal. Duplicates, pre-existing cards, research holds and failed email checks receive no delivery credit. Provider errors, budget exhaustion and search depletion retain the partial count. The hosted console checks both worker and connector capabilities.

The integration test connects the API, worker, connector, qualification scorer, email validator and the hosted SQLite assignment and client-view code with synthetic provider responses. It also exercises repeated starts, missing confirmation, budget exhaustion, and source exhaustion. These are offline tests. They do not represent live deliveries.

## December 5, 2026 — Isolate unscorable research receipts (1.0.3)

One completed but malformed response used to fail the entire job and leave its input pending for another paid request. The worker and CLI now attach a private hold to the original input record before continuing with other selected people. Failed validation cannot qualify the person or initiate a new email lookup. Filesystem errors, ambiguous input identity, cancellation and provider/account errors still stop the affected workflow. A mixed job reports how many were scored and held. A batch in which every receipt fails validation remains visibly failed. Stored evidence and raw receipts are retained.

Older receipts can be scored offline when the original data states an unambiguous fact and source. The compatibility reader recognizes legacy field names and completion objects. It rejects ambiguous parallel fact and URL lists. Current campaign rules, matching, suppression, verified-email and assignment checks are unchanged. The receipt fix alone does not require a new connector or hosted dashboard. Full Cycle requires both.

For private historical review, run `python review_saved_research.py CAMPAIGN_FOLDER PATH_TO_RECEIPT`. To preview the existing deterministic scorer without changing the roster, run `python threshold_qual.py --campaign CAMPAIGN_FOLDER --score-response PATH_TO_RECEIPT --preview-score`. Neither command uses a provider. API startup checks saved failed-job receipts. Unscorable research is bound to a pending lead only on a unique full-name and employer match and any recorded target ID must agree. It never promotes a historical lead or changes an existing decision. Ambiguous identities remain for operator review. The original failed job and receipt are retained.

Regression checks used one malformed response followed by four valid responses, held-lead retry prevention, before/after receipt hashes, exact identity requirements and replay of historical receipts. The original private receipt was also read with providers disabled. No production jobs or outreach were started. Git publication does not install or restart the iMac API.

## December 5, 2026 — Runtime activation and hosted dashboard deployment

- The owner approved coordination with the separate Chives Frontend chat. The
  backend contract, connector operations, and exact reviewed connector checksum
  were sent there for the hosted control and device-allowlist deployment.
- The owner restarted Python. The actual iMac `/health` endpoint returned HTTP
  200 and version `1.0.2`; the production-origin preflight also returned 200.
- An authenticated production API read/save/read check successfully set the
  campaign maximum to 100, then restored the previous all-qualifying-in-batch
  value (`null`). The short-lived local test session was revoked afterward.
- The frontend task reports Hostinger release `1.4.16` live, preserving 629
  prospects, 1,585 inbox records, and Sean's 74 existing cards, with sending off.
- Independently downloaded the production connector and verified its SHA256
  matches both the reviewed source and installed iMac connector:
  `80b52336f3617d10359604b52869f420823b770eeed97cb0d54ef53f583fee92`.
- The dashboard/connector/settings flow passed an isolated read/save/read and
  restart test in the frontend workspace. After the owner unlocked the Mac and
  signed in, the real production dashboard displayed Python API `1.0.2` and the
  new Automatic work-email lookup controls.
- In the signed-in production dashboard, selected a custom maximum of 100,
  saved it, and used Reload saved limit to read it back. Restored All qualifying
  leads in the batch and saved again. The UI confirmed "Saved and verified.
  No job was started." This verifies the actual hosted page, device proxy,
  installed connector, Python API, and campaign settings together.
- No paid Apollo/OpenAI jobs, outreach, new client assignments, or live email
  lookups were initiated for these deployment checks. The configured lookup
  maximum remains all qualifying records in the selected batch, with no fixed
  five-attempt cap.

## December 4, 2026 — Automatic email lookup and dashboard settings (1.0.2)

### Implemented in Python and the connector

- Newly research-qualified leads automatically receive an Apollo work-email
  lookup. Saved qualified leads can finish email lookup without repeating model
  research. A separate `enrich` API job supports an adjustable email-only batch.
- Enrichment uses a dedicated `APOLLO_ENRICHMENT_API_KEY` if configured and
  otherwise uses `APOLLO_API_KEY`. The selected key needs People Enrichment access.
- Removed the proposed fixed five-attempt default. Authenticated per-campaign
  settings persist an operator-selected maximum, paused (`0`), or all qualifying
  records in the selected batch (`null`). Jobs snapshot settings at submission;
  per-job overrides are supported. Email-only jobs have no 25-record ceiling.
- Added connector operations to read/save settings and start email-only jobs.
- Native Apollo search records with masked names can bind a researched full name
  to an explicitly selected Apollo ID and matching employer. Email lookup then
  independently checks that exact Apollo ID, full name, and employer.
- Verified, individual employer-domain email is required. Shared, personal,
  catch-all, customer-supplied, unsubscribed, low-confidence, and unverified
  results are rejected. Missing email does not change the research score.
- Saved attempts before requests and archived responses privately. Completed or
  uncertain billable lookups are not automatically repeated. Known account,
  permission, credit, and rate-limit rejections return actionable errors and
  stop further paid work in the job. Existing research remains saved.
- Stale imported verification flags are held back when a new lookup cannot
  confirm the address. Reusing a completed lookup checks its verification receipt.
- Fixed an API idempotency-header variable that was overwritten during provider
  preflight; independent job submissions retain their own idempotency keys.
- **121 offline tests passed**, including **43 repository tests** and 78 older
  workspace tests. New tests cover research-to-email, email-only jobs, saved
  dashboard settings and snapshots, adjustable values above 25, provider-key
  fallback, identity matching, privacy gates, receipts, interruption, and repeat
  request prevention. Provider calls were simulated.

### Release status

The backend and connector contract is ready for integration. The new hosted
dashboard control has not been deployed from this local workspace. Its source
is in the separately maintained Chives Frontend workspace; coordination was
requested. The Python process also needs a restart to load version `1.0.2`.
No live Apollo/OpenAI calls, outreach, or production lead edits were performed
while building this feature. A paid live validation remains owner-triggered.

See `FRONTEND-INTEGRATION.md` for UI fields, operation shapes, and deployment checks.

## December 4, 2026 — Frontend/Python integration audit

### Confirmed cause

- The production dashboard and paired iMac could communicate. The failed
  research job had a completed, saved OpenAI response; scoring rejected its
  JSON structure. It used `criteria_evaluation`, separate text evidence/source
  lists, and an object-valued completion status instead of the scorer's contract.
- The worker replaced the useful validation failure with a generic error. The
  installed connector also discarded HTTP 4xx JSON error bodies.
- Apollo credentials were absent from the local project configuration. A healthy
  connection does not establish that provider credentials exist or are valid.
- The installed connector was older than the hosted release and lacked its
  unattended saved-roster sync.

### Fixes and runtime verification

- Added a campaign-aware strict JSON schema to research requests, retaining the
  independent scoring, evidence, identity, and mandatory-criterion checks.
- Saved-response validation errors now identify the issue and receipt filename;
  provider exception text remains hidden and configured secret values are
  redacted. The original failed response remains available for review.
- API submissions reject missing provider keys and invalid research setup before
  queueing paid work. Server status includes configuration guidance.
- Both research and live sourcing load the project `.env` by an explicit path.
  The server launcher loads settings before startup and supports hidden password
  entry when the password exists only in the running process.
- Preserved the production frontend origin in local private configuration.
- Installed the reviewed connector update, preserving the existing pairing and
  forwarding HTTP 4xx JSON details. Included its source in the repository.
- Resolved a duplicate-server lock conflict after confirming no active jobs.
  The owner restarted the server. `/health` returned version `1.0.1`, and the
  production-origin CORS preflight returned HTTP 200.
- The live hosted console displayed "iMac connected. Python is ready." An older
  open Safari tab still used the retired direct-to-localhost connection; reloading
  it loaded the current connector-based console. The refreshed page requires the
  existing Python password to sign in again.
- Added the verified format diagnosis and saved-response path to the historical
  failed job, retaining its original generic error in the job result. No lead
  qualification was changed.
- **100 offline tests passed**: 78 older tests plus 22 repository tests. New
  checks cover dashboard/API research, saved failures, missing credentials,
  preflight validation, CORS/authentication, secret redaction, connector error
  forwarding, and actual SDK serialization through a simulated HTTP transport.
- No live Apollo or OpenAI requests were initiated during the audit. The new
  model output contract still requires a separately authorized live verification.

### Operational boundaries

- GitHub source, the running iMac API, the installed connector, and the hosted
  frontend are separate update steps. A Git push does not reload a Python process
  or deploy frontend code.
- Apollo sourcing remains unavailable until its key is configured on the iMac.
- The existing completed research response was preserved; the audit did not
  invent missing fact-to-source attribution or overwrite a qualification to make
  malformed research pass.
- Client assignment still requires qualified research, verified individual work
  email, and the hosted exclusion/duplicate checks. No outreach was sent.

## December 4, 2026 — Sourcing segment integration

### Published fix

Commit: [3904657 — Fix campaign search segment selection](https://github.com/eliepe10/chives-python/commit/39046579452e3c0c235d61faeedb5caabe6229b1)

- Fixed the mismatch between the campaign's 14 named `SEARCH_FILTERS` searches
  and the loader's earlier requirement for a single `FILTERS` dictionary.
- Preserved support for existing single-`FILTERS` campaigns.
- Added `--list-segments` and `--segment NAME` to sourcing.
- Default preview displays all searches separately. Live sourcing in a campaign
  with multiple segments requires one segment; it sends one search and does not
  combine segment constraints.
- Passed segment selection through the existing draft API filters endpoint,
  sourcing job validation, and worker. Backend development remains paused.
- Updated the README with preview commands and test instructions.

### Verification

- The combined offline suite passed **90 tests**: 78 existing regression tests
  outside the repository and 12 new sourcing tests in
  `tests/test_sourcing_segments.py`.
- Coverage includes the actual 14-segment configuration, every segment's
  preview, legacy filters, invalid selections, simulated sourcing and merging,
  and segment handoff through the draft API.
- Final previews ran with network access blocked. No live Apollo or OpenAI
  research requests were made, and the campaign's saved lead file was unchanged.
- The fix was pushed to GitHub's `main` branch.

### Architecture review: existing deduplication

This was a review of existing behavior, not a new deduplication implementation.

- `lead_regulator.py` matches any shared `id`/`apollo_id`, email, or LinkedIn URL.
  The two ID fields use the same identifier namespace.
- Normalization trims text, lowercases emails, and lowercases LinkedIn URLs
  while removing query parameters and trailing slashes.
- Connected duplicate groups merge into one record. Existing populated values
  take precedence; incoming records fill missing fields. Alternate identifiers
  are retained for future matching.
- Sourcing merges incoming records with saved campaign leads through the
  regulator. The normal qualification command regulates saved leads before
  processing; draft API imports and sourcing also use the regulator.
- Matching is limited to each campaign's lead file. There is no fuzzy
  name/company matching or cross-campaign deduplication. Conflicting populated
  fields are preserved from the earlier record rather than reconciled.

### Remaining work

- The frontend adapter, deployment package, and full backend integration tests
  remain unfinished. The focused API sourcing checks do not establish backend
  deployment readiness; no deployment was performed.
- Move the older offline regression tests into the repository and remove their
  dependencies on local workspace paths and saved private fixtures.
- Live Apollo behavior was not verified as part of this fix. Offline tests
  establish filter selection and simulated request/storage behavior.
