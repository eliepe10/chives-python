"""Authenticated API for a separately hosted frontend."""

from contextlib import asynccontextmanager
import fcntl
import os
import secrets
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictInt, field_validator

from campaigns import discover_campaigns, load_filter_segments, load_filters, select_filters
from lead_regulator import load_leads
from qualification import load_scoring_rules
from threshold_qual import select_research_leads
from email_delivery import EmailBudget, enrichment_key_present
from .settings import Settings, campaign_path, response_path
from .storage import Conflict, Store
from .worker import Worker

VERSION = "1.1.0"


class BodyLimit:
    def __init__(self, app, maximum=2 * 1024 * 1024):
        self.app, self.maximum = app, maximum

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH"}:
            return await self.app(scope, receive, send)
        events, size = [], 0
        while True:
            event = await receive()
            if event["type"] == "http.disconnect":
                return
            size += len(event.get("body", b""))
            if size > self.maximum:
                return await JSONResponse({"detail": "Request body exceeds 2 MiB."}, status_code=413)(scope, receive, send)
            events.append(event)
            if not event.get("more_body", False):
                break
        async def replay():
            if events:
                return events.pop(0)
            return await receive()
        await self.app(scope, replay, send)


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: SecretStr


class ImportLeads(BaseModel):
    model_config = ConfigDict(extra="forbid")
    leads: list[dict] = Field(min_length=1, max_length=1000)


class JobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["regulate", "research", "source", "score", "enrich", "full_cycle", "enrich_backlog"]
    limit: StrictInt = Field(default=1, ge=1)
    target: str | None = Field(default=None, pattern=r"^[1-9][0-9]*$")
    per_page: int = Field(default=5, ge=1, le=100)
    segment: str | None = Field(default=None, min_length=1, max_length=200)
    lead_id: str | None = Field(default=None, max_length=200)
    response_file: str | None = Field(default=None, max_length=500)
    confirm_live: bool = Field(default=False, strict=True)
    email_lookup_limit: StrictInt | None = Field(default=None, ge=0)

    @field_validator("target", mode="before")
    @classmethod
    def decimal_target(cls, value):
        return str(value) if type(value) is int else value


class EmailSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_lookups_per_job: StrictInt | None = Field(ge=0)


def create_app(settings=None, *, start_worker=True):
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app):
        settings.initialize()
        lock = (settings.state_dir / "server.lock").open("a+")
        try:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("Run exactly one Chives API process/worker per data directory.") from exc
            app.state.store = Store(settings.state_dir / "api.sqlite")
            app.state.store.recover()
            from review_saved_research import reconcile_history
            reconcile_history(app.state.store, settings)
            app.state.worker = Worker(app.state.store, settings)
            if start_worker:
                app.state.worker.start()
            print('DEV: api says: "Frontend API is ready. No research starts automatically."')
            yield
        finally:
            if hasattr(app.state, "worker"):
                app.state.worker.close()
            lock.close()

    app = FastAPI(title="Chives API", version=VERSION, lifespan=lifespan)
    app.add_middleware(BodyLimit)
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.allowed_origins), allow_credentials=False,
                       allow_methods=["GET", "POST", "OPTIONS"], allow_headers=["Authorization", "Content-Type", "Idempotency-Key"])
    bearer = HTTPBearer(auto_error=False)

    def require_session(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
        if credentials is None or credentials.scheme.lower() != "bearer" or not app.state.store.valid_session(credentials.credentials):
            raise HTTPException(401, "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"})
        return credentials.credentials

    def folder(name):
        try:
            return campaign_path(settings.campaign_root, name)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(404, "Campaign not found.") from exc

    def enqueue(name, action, payload, key):
        folder(name)
        try:
            return app.state.store.enqueue(name, action, payload, key)
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.exception_handler(ValueError)
    async def bad_data(request, exc):
        return JSONResponse({"detail": "Campaign data or configuration is invalid. Check the saved files."}, status_code=422)

    @app.exception_handler(OSError)
    async def storage_error(request, exc):
        return JSONResponse({"detail": "Campaign storage is unavailable. Check server configuration."}, status_code=503)

    @app.get("/health")
    def health():
        return {"status": "ok", "version": VERSION}

    @app.post("/api/v1/auth/login")
    def login(body: Login, request: Request, response: Response):
        ip = request.client.host if request.client else "unknown"
        if not app.state.store.login_allowed(ip):
            raise HTTPException(429, "Too many login attempts. Try again in 15 minutes.")
        if not secrets.compare_digest(body.password.get_secret_value().encode(), settings.admin_password.encode()):
            raise HTTPException(401, "Incorrect password.")
        token, expires = app.state.store.create_session(settings.session_seconds)
        response.headers["Cache-Control"] = "no-store"
        return {"access_token": token, "token_type": "bearer", "expires_at": expires}

    @app.post("/api/v1/auth/logout", status_code=204)
    def logout(token=Depends(require_session)):
        app.state.store.revoke_session(token)
        return Response(status_code=204)

    @app.get("/api/v1/server", dependencies=[Depends(require_session)])
    def server_info():
        configured = {"openai": bool(os.environ.get("OPENAI_API_KEY", "").strip()),
                      "apollo": bool(os.environ.get("APOLLO_API_KEY", "").strip())}
        return {"version": VERSION, "model": os.environ.get("OPENAI_MODEL", "gpt-6-luna"),
                "providers_configured": configured, "full_cycle": True, "hosted_email_backlog": True,
                "configuration_issues": [
                    {"provider": provider, "message": f"Set {key} in the Python project's .env or server environment and restart Python."}
                    for provider, key in (("openai", "OPENAI_API_KEY"), ("apollo", "APOLLO_API_KEY"))
                    if not configured[provider]
                ],
                "research_output_contract": "chives_research_v1",
                "campaign_outreach": True,
                "email_enrichment": {"configured": enrichment_key_present(), "automatic_after_qualification": True,
                                     "max_lookups_per_job": EmailBudget.from_env().limit}}

    @app.get("/api/v1/campaigns", dependencies=[Depends(require_session)])
    def campaigns():
        result = []
        for path in discover_campaigns(settings.campaign_root):
            if path.is_symlink() or path.resolve().parent != settings.campaign_root.resolve():
                continue
            records = load_leads(path / "leads.jsonl")
            counts = {}
            for lead in records:
                status = lead.get("qualification_status", "pending") if isinstance(lead, dict) else "invalid"
                counts[status] = counts.get(status, 0) + 1
            result.append({"name": path.name, "lead_count": len(records), "status_counts": counts})
        return {"campaigns": result}

    @app.get("/api/v1/campaigns/{name}/ghl/status", dependencies=[Depends(require_session)])
    def ghl_status(name: str):
        from . import ghl
        if name != ghl.CAMPAIGN:
            raise HTTPException(404, "Integration not configured for this campaign.")
        folder(name)
        return JSONResponse(ghl.check(), headers={"Cache-Control": "no-store"})

    @app.get("/api/v1/campaigns/{name}/filters", dependencies=[Depends(require_session)])
    def filters(name: str, segment: str | None = None):
        segments = load_filter_segments(folder(name))
        if segment is None and len(segments) > 1:
            return {"campaign": name, "segments": segments}
        try:
            return {"campaign": name, "filters": select_filters(segments, segment)}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/v1/campaigns/{name}/outreach-policy", dependencies=[Depends(require_session)])
    def outreach_policy_info(name: str):
        from outreach_policy import load_policy
        return {"campaign": name, "outreach_policy": load_policy(folder(name))}

    def email_settings_for(name):
        saved = app.state.store.email_settings(name)
        limit = saved.get("max_lookups_per_job", EmailBudget.from_env().limit)
        return {"campaign": name, "max_lookups_per_job": limit,
                "configured": enrichment_key_present(), "applies_to": "new_jobs",
                "mode": "all_qualified_in_batch" if limit is None else "paused" if limit == 0 else "limited"}

    @app.get("/api/v1/campaigns/{name}/email-settings", dependencies=[Depends(require_session)])
    def email_settings(name: str):
        folder(name)
        return email_settings_for(name)

    @app.post("/api/v1/campaigns/{name}/email-settings", dependencies=[Depends(require_session)])
    def update_email_settings(name: str, body: EmailSettings):
        folder(name)
        app.state.store.save_email_settings(name, body.model_dump())
        return email_settings_for(name)

    @app.get("/api/v1/campaigns/{name}/leads", dependencies=[Depends(require_session)])
    def leads(name: str, offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500), status: str | None = None):
        records = load_leads(folder(name) / "leads.jsonl")
        if status:
            records = [lead for lead in records if isinstance(lead, dict) and lead.get("qualification_status", "pending") == status]
        return {"campaign": name, "total": len(records), "offset": offset, "limit": limit, "leads": records[offset:offset + limit]}

    @app.post("/api/v1/campaigns/{name}/leads", status_code=202, dependencies=[Depends(require_session)])
    def import_leads(name: str, body: ImportLeads, key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]):
        return enqueue(name, "import", body.model_dump(), key)

    @app.post("/api/v1/campaigns/{name}/jobs", status_code=202, dependencies=[Depends(require_session)])
    def start_job(name: str, body: JobRequest, key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]):
        path = folder(name)
        if body.action == "enrich_backlog":
            from .email_backlog import CAMPAIGN
            if name != CAMPAIGN or body.model_fields_set - {"action", "confirm_live", "limit", "email_lookup_limit"}:
                raise HTTPException(422, "Hosted email backlog accepts only Sean's campaign and email batch settings.")
        if body.action == "full_cycle":
            from .full_cycle import CAMPAIGN
            if name != CAMPAIGN or body.target is None or body.model_fields_set - {"action","confirm_live","target","segment","email_lookup_limit"}:
                raise HTTPException(422, "Full Cycle accepts only Sean’s campaign and its cycle settings.")
            if not os.environ.get("APOLLO_API_KEY", "").strip():
                raise HTTPException(422, "Apollo discovery key missing. No request sent.")
        if body.action in {"research", "source", "enrich", "full_cycle", "enrich_backlog"} and not body.confirm_live:
            raise HTTPException(422, "Set confirm_live=true to request live provider calls.")
        if body.action == "research" and body.limit > 25:
            raise HTTPException(422, "Research batches support up to 25 model requests. Email-only jobs use their own adjustable size.")
        if body.action in {"research", "enrich", "full_cycle", "enrich_backlog"}:
            email_limit = body.email_lookup_limit if "email_lookup_limit" in body.model_fields_set else email_settings_for(name)["max_lookups_per_job"]
            if body.action in {"full_cycle", "enrich_backlog"} and email_limit == 0:
                raise HTTPException(422, "Email lookup is paused. No job was started.")
            if email_limit != 0 and not enrichment_key_present():
                raise HTTPException(422, "An Apollo key with People Enrichment access is required for automatic work-email lookup. Add APOLLO_API_KEY or APOLLO_ENRICHMENT_API_KEY to the Python server. No provider request was sent.")
        if body.action in {"research", "source","full_cycle"}:
            provider_key = "OPENAI_API_KEY" if body.action != "source" else "APOLLO_API_KEY"
            if not os.environ.get(provider_key, "").strip():
                raise HTTPException(422, f"{provider_key} is missing on the Python server. Add it to the project's .env or server environment, then restart Python. No provider request was sent.")
        if body.action in {"research","full_cycle"}:
            try:
                load_scoring_rules(path)
                instructions = (settings.project_dir / "universal_research_instructions.md").read_text(encoding="utf-8")
                if not instructions.strip():
                    raise ValueError("Universal research instructions are empty.")
                select_research_leads(load_leads(path / "leads.jsonl"), body.limit, body.lead_id)
            except (ValueError, OSError) as exc:
                raise HTTPException(422, "Research configuration or lead selection is invalid. Check campaign rules, shared instructions, and the selected lead before starting a paid job.") from exc
        if body.action in {"source","full_cycle"}:
            try:
                if body.action == "full_cycle" and body.segment is None:
                    load_filter_segments(path)
                else:
                    load_filters(path, body.segment)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        if body.action == "score":
            if not body.response_file:
                raise HTTPException(422, "response_file is required for saved-response scoring.")
            response_path(path, body.response_file)
        payload = body.model_dump()
        if body.action in {"research", "enrich", "full_cycle", "enrich_backlog"}:
            payload["email_lookup_limit"] = email_limit
        return enqueue(name, body.action, payload, key)

    @app.get("/api/v1/jobs", dependencies=[Depends(require_session)])
    def jobs(campaign: str | None = None):
        if campaign:
            folder(campaign)
        return {"jobs": app.state.store.list_jobs(campaign)}

    @app.get("/api/v1/jobs/{identity}", dependencies=[Depends(require_session)])
    def job(identity: str):
        result = app.state.store.get_job(identity)
        if result is None:
            raise HTTPException(404, "Job not found.")
        return result

    @app.post("/api/v1/jobs/{identity}/cancel", dependencies=[Depends(require_session)])
    def cancel(identity: str):
        if app.state.store.get_job(identity) is None:
            raise HTTPException(404, "Job not found.")
        if not app.state.store.cancel(identity):
            raise HTTPException(409, "Only queued jobs can be cancelled. A running provider request is allowed to finish.")
        return app.state.store.get_job(identity)

    return app


app = create_app()
