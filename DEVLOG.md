# Development log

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
