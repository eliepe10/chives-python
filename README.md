# Chives Python

Campaign-based lead sourcing, regulation, research, and qualification.

See [DEVLOG.md](DEVLOG.md) for published changes, verification, and remaining work.

## Full Cycle

The 1.0.3 API and matching connector support an operator-entered delivery goal for Sean’s campaign. Choose **Campaign actions → Full Cycle** and enter the number of new qualified people with verified individual work emails to deliver. Progress reflects distinct cards visible in Sean’s workspace. Existing cards remain in place and contribute zero to the new goal. The console requires explicit authorization before doing paid work. See [FRONTEND-INTEGRATION.md](FRONTEND-INTEGRATION.md) for the release contract.

## Previously verified production status

As of December 5, the iMac API is running `1.0.2`, and the frontend task reports
hosted dashboard release `1.4.16` deployed. The production API's saved-setting
read/save/read check passed at 100 and was restored to all qualifying records in
the selected batch (`null`). The hosted connector matches the installed source.
The signed-in production dashboard also passed a save/reload check at 100 and
was restored to All qualifying leads in the batch. No paid provider jobs were
run for these deployment checks.

The command-line workflow and authenticated Python API support sourcing,
regulation, research, automatic scoring, and saved campaign records. The hosted
Chives console connects to the iMac through a paired outbound connector. Its
frontend deployment is maintained separately from this repository.

The December 4 integration audit fixed the research JSON contract, added
configuration checks before live jobs, and preserved useful validation errors
through the connector. Local backend version `1.0.1` was verified against the
production frontend origin. Provider calls were simulated during testing; a
real research response with the new contract has not been requested in this audit.

The existing CLI regression suite last passed 78 offline tests. Those tests
currently live in the original Codex workspace, outside this repository. That
result does not establish API/backend test coverage.

The repository now includes 12 offline sourcing regression tests, including the
actual 14-segment campaign, legacy configurations, previews, simulated sourcing,
and segment handoff through the draft API. Run them with:

```bash
python -B -m unittest discover -s tests -p 'test_sourcing_segments.py' -v
```

Network access is blocked during these tests; the API checks use temporary data
and do not start a live worker. The combined suite passed 90 tests after the
segment integration fix. This focused coverage does not establish deployment
readiness for the complete backend.

The integration audit added 10 portable dashboard/API tests, bringing the
combined offline suite to **100 passing tests**. Run all tests in this repository
with `python -B -m unittest discover -s tests -v` (22 tests). The older 78 tests
still live outside the repository.

## Frontend connection and updates

Pushing to GitHub publishes source. The running Python process must restart to
load Python code changes; the hosted frontend is a separate deployment. Keep
the API on `127.0.0.1:8000` when using the paired connector. The connector forwards
authenticated console operations to that local API, so a phone can use the
hosted dashboard without connecting directly to the iMac's localhost address.

```bash
python -m chives_api
```

The launcher loads the project `.env` before reading host/port settings. If
`CHIVES_ADMIN_PASSWORD` is absent, it prompts for the existing console password
in Terminal. Set `CHIVES_ALLOWED_ORIGINS` to the frontend's exact origin, such as
`https://chives.revitalizebookings.com`. Start only one API instance per data
directory. Check `/health` for the running version.

Provider keys belong in the Python project's private `.env` or its process
environment. `APOLLO_API_KEY` enables sourcing; `OPENAI_API_KEY` enables research.
Research-qualified leads automatically receive an Apollo work-email lookup.
`APOLLO_ENRICHMENT_API_KEY` can hold a separate key; when blank, enrichment uses
`APOLLO_API_KEY`. That key needs People Enrichment (`api/v1/people/match`)
permission. The sourcing key is separate. After changing credentials, restart the
API. The status endpoint reports key presence, not provider validation.

There is no fixed five-attempt enrichment default. Each campaign's saved email
settings support all qualifying leads in the selected batch (`null`), an
operator-selected nonnegative maximum, or paused (`0`). The setting is saved in
SQLite and snapshotted into new jobs; changing it does not alter a running job.
An optional `email_lookup_limit` on a job overrides the saved setting. The
dashboard setting controls API jobs; `CHIVES_EMAIL_MAX_LOOKUPS_PER_JOB` is an
optional CLI/default fallback, and blank means all qualifying leads in the batch.

Email lookup runs after scoring in both CLI research and API research jobs. A
separate API `enrich` job finishes saved qualified leads without another model
request. Email-only batch size is adjustable and has no research-only 25-record
ceiling. The qualification rules remain unchanged. Records needing review or
disqualified records use no enrichment credits.

API 1.0.5 also supports `enrich_backlog` for the existing hosted Write Your Book
inventory. This email-only action reserves original eligible hosted records,
uses the iMac's existing enrichment key, and returns verification to the same
records for the normal Sean assignment checks. It never imports them into the
local campaign roster, searches for new leads, or repeats model research. The
operator selects a positive batch size; the saved whole-job email limit still
applies. Default selection excludes previous attempts, unavailable records,
verified addresses and suppressed records. Private intent and provider receipts
are stored under `.chives/hosted_email_receipts/`. An interrupted attempt is held;
an unacknowledged saved result can be replayed without another paid lookup.

Every lookup validates the returned person, employer, and verified individual
work mailbox. Shared, personal, uncertain catch-all, customer-supplied, unsubscribed,
unverified, and identity-mismatched addresses are held back. Phone, personal-email,
and waterfall options are explicitly disabled. The attempt is saved before the
request and the response is archived privately. Completed, unavailable, timed-out,
or malformed lookups are not automatically repeated. Known authentication, credit,
or rate-limit rejections may be retried by a new explicitly started job after the
underlying issue is resolved. Account/provider blocks stop further paid work in
the job and preserve completed research.

The backend and connector implement these controls. The separately hosted
dashboard must expose them before an operator can adjust them there; see
[FRONTEND-INTEGRATION.md](FRONTEND-INTEGRATION.md) for the exact contract and
deployment checklist. This repository does not itself deploy the hosted page.

Live job submissions with missing keys, invalid research rules/instructions, or
invalid explicit lead selections are rejected before being queued. Model output
uses a strict JSON schema with campaign-specific criterion IDs, followed by the
existing scoring and identity checks. An invalid saved result remains available
for offline review; its error identifies the failed validation and response file.
No automatic paid retry occurs.

The reviewed connector is in `connectors/chives_python_connector.py`. On an
already paired iMac, update it from the project directory with:

```bash
python connectors/chives_python_connector.py install
```

This preserves a valid pairing and restarts the connector. It also supports the
hosted console's existing saved-roster sync. Qualification, verified work email,
and hosted exclusions still determine whether a record can reach a client
workspace. Sourcing or changing a local record does not itself qualify it.

## Local setup

The active iMac project uses Python 3.14. `requirements.txt` records the principal
installed dependencies; it is not a complete deployment lock file.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Fill in the required credentials in `.env` locally. Keep provider keys on the
backend; do not put them in a frontend bundle.

## Campaign files

Each campaign folder contains `filter_config.py`, `qualification_logic.md`, and
a local `leads.jsonl`. Existing names such as `sean_qualification_logic.md` are
also supported. `universal_research_instructions.md` is shared across campaigns.
The repository intentionally excludes lead data and saved model responses.
The regulator creates an empty local lead file when a campaign has none.

```bash
python threshold_qual.py --list-campaigns
python source_leads.py --campaign Write_your_book_config --per-page 5
python threshold_qual.py --campaign Write_your_book_config
```

Sourcing accepts named searches in `SEARCH_FILTERS`, as well as an older single
`FILTERS` dictionary. Without `--segment`, preview prints every search separately.
Use these commands to list names or preview one search:

```bash
python source_leads.py --campaign Write_your_book_config --list-segments
python source_leads.py --campaign Write_your_book_config --segment agriculture --per-page 5
```

For campaigns with multiple searches, `--live` also requires `--segment NAME`.
It sends one search for that segment; segment constraints are never combined.
Single-search campaigns continue to work without `--segment`.
The API accepts `segment` on sourcing jobs and `?segment=NAME` on
its filters endpoint; without that query, multi-search campaigns return a
`segments` mapping.

Sourcing defaults to preview. Qualification defaults to local cleanup and
counting. Live sourcing requires `--live`; live research requires `--research`.
Research automatically archives its response, scores it using the selected
campaign's rules, and saves the qualification on the matching lead. These live
operations can incur provider charges.

## Source map

- `threshold_qual.py`: CLI entry point and research-to-scoring workflow.
- `source_leads.py`: sourcing preview and explicit Apollo searches.
- `lead_regulator.py`: normalization, validation, duplicate merging, and storage.
- `qualification.py`: research validation, campaign scoring, and persistence.
- `campaigns.py`: folder selection and campaign configuration.
- `chives_api/main.py`: HTTP API and authentication.
- `chives_api/worker.py`: background job worker.
- `chives_api/storage.py`: SQLite sessions and job persistence.
- `chives_api/settings.py`: backend settings and path handling.
- `research_contract.py`: campaign-aware structured research output schema.
- `connectors/chives_python_connector.py`: paired iMac connector and roster sync.

`.gitignore` excludes credentials, the virtual environment, lead files,
research results, databases, and local backups.
