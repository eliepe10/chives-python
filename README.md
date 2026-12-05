# Chives Python

Campaign-based lead sourcing, regulation, research, and qualification.

See [DEVLOG.md](DEVLOG.md) for published changes, verification, and remaining work.

## Current status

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
`APOLLO_ENRICHMENT_API_KEY` is used only by the separate enrichment helper, which
is not automatically called by sourcing. After changing credentials, restart
the API. The status endpoint reports key presence, not provider validation.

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
