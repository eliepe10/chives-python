# Chives Python

Campaign-based lead sourcing, regulation, research, and qualification.

## Current status

The command-line workflow is implemented. The `chives_api/` frontend API and
worker are **unfinished drafts**. Backend development was paused at the owner's
request. No deployment was performed, and the frontend adapter and deployment
bundle have not been completed.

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
readiness for the paused backend.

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
The paused API draft accepts `segment` on sourcing jobs and `?segment=NAME` on
its filters endpoint; without that query, multi-search campaigns return a
`segments` mapping. This compatibility change does not complete the backend.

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
- `chives_api/main.py`: draft HTTP API and authentication.
- `chives_api/worker.py`: draft background job worker.
- `chives_api/storage.py`: draft SQLite sessions and job persistence.
- `chives_api/settings.py`: draft backend settings and path handling.

`.gitignore` excludes credentials, the virtual environment, lead files,
research results, databases, and local backups.
