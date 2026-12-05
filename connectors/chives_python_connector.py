"""Chives operator console connector. Fixed HTTPS host and fixed local REST operations."""
import getpass
import hashlib
import http.client
import json
import os
from pathlib import Path
import plistlib
import re
import secrets
import subprocess
import sys
import tempfile
import time
import threading
from urllib.parse import quote, urlencode

SITE = "chives.revitalizebookings.com"
ROOT = Path.home() / "Library/Application Support/Chives Python Connector"
KEY = ROOT / "device.key"
LABEL = "com.revitalizebookings.chives-python-connector"
LIMIT = 2 * 1024 * 1024


def matches(value, pattern):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def counted(v, a, b):
    return type(v) is int and a <= v <= b


def host(action, credential, data):
    if action not in {"pair", "poll", "result","sean-begin","sean-page","sean-commit","sean-state","goal-open","goal-claim","goal-status",
                      "email-open", "email-next", "email-complete", "email-status", "outreach-claim", "sean-priorities"}:
        raise ValueError("Unknown device operation")
    conn = http.client.HTTPSConnection(SITE, 443, timeout=20)
    try:
        conn.request("POST", "/api/python-device/" + action, json.dumps(data, ensure_ascii=False).encode(),
                     {"Authorization": "Bearer " + credential, "Content-Type": "application/json", "Cache-Control": "no-store"})
        res = conn.getresponse()
        raw = res.read(32769)
        if len(raw) > 32768:
            raise ValueError("Device message too large")
        return res.status, json.loads(raw) if res.status == 200 else {}
    finally:
        conn.close()


def local(method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", 8000, timeout=8)
    try:
        hdr = dict(headers or {})
        if body is not None:
            hdr["Content-Type"] = "application/json"
        conn.request(method, path, None if body is None else json.dumps(body).encode(), hdr)
        resp = conn.getresponse()
        if resp.status == 204:
            return resp.status, None
        if not 200 <= resp.status < 300 and not 400 <= resp.status < 500:
            return 502, None
        raw = resp.read(LIMIT + 1)
        if len(raw) > LIMIT or resp.getheader("Content-Type", "").split(";")[0] != "application/json":
            return 502, None
        return resp.status, json.loads(raw)
    finally:
        conn.close()


def execute(cmd):
    if not isinstance(cmd, dict):
        return 400, None
    op = cmd.get("op")
    if not isinstance(op, str):
        return 400, None
    def shape(*fields):
        return set(cmd) == {"op", *fields}
    if op == "login" and shape("password") and isinstance(cmd["password"], str) and 0 < len(cmd["password"].encode()) <= 2048:
        return local("POST", "/api/v1/auth/login", {"password": cmd["password"]})
    if not matches(cmd.get("token"), r"[A-Za-z0-9._~-]{1,250}"):
        return 401, None
    headers = {"Authorization": "Bearer " + cmd["token"]}
    if op in {"server", "campaigns", "logout"} and shape("token"):
        if op == "logout":
            return local("POST", "/api/v1/auth/logout", headers=headers)
        status, data = local("GET", "/api/v1/" + op, headers=headers)
        if op == "server" and status == 200 and isinstance(data, dict):
            data["connector_full_cycle"] = True
            data["connector_hosted_email_backlog"] = True
            data["connector_campaign_outreach"] = True
        return status, data
    if not matches(cmd.get("campaign"), r"[A-Za-z0-9 _-]{1,150}"):
        return 400, None
    base = "/api/v1/campaigns/" + quote(cmd["campaign"], safe="") + "/"
    if op == "jobs" and shape("token", "campaign"):
        return local("GET", "/api/v1/jobs?" + urlencode({"campaign": cmd["campaign"]}), headers=headers)
    if op == "filters" and shape("campaign", "token"):
        return local("GET", base + "filters", headers=headers)
    if op == "outreach-policy" and shape("campaign", "token"):
        return local("GET", base + "outreach-policy", headers=headers)
    if op == "email-settings" and shape("campaign", "token"):
        return local("GET", base + "email-settings", headers=headers)
    if op == "save-email-settings" and shape("campaign", "token", "settings"):
        settings = cmd["settings"]
        if (isinstance(settings, dict) and set(settings) == {"max_lookups_per_job"}
                and (settings["max_lookups_per_job"] is None or
                     type(settings["max_lookups_per_job"]) is int and settings["max_lookups_per_job"] >= 0)):
            return local("POST", base + "email-settings", settings, headers=headers)
        return 400, None
    if op == "leads" and shape("token", "campaign", "offset", "limit") and counted(cmd["offset"], 0, 999999999) and counted(cmd["limit"], 1, 25):
        return local("GET", base + "leads?" + urlencode({"offset": cmd["offset"], "limit": cmd["limit"]}), headers=headers)
    if op == "start" and shape("token", "campaign", "job", "key") and matches(cmd["key"], r"[A-Za-z0-9_-]{16,128}"):
        job = cmd["job"]
        if not isinstance(job, dict):
            return 400, None
        a = job.get("action")
        common = {"action", "confirm_live"}
        if ((a == "regulate" and set(job) == common and job["confirm_live"] is False) or
            (a == "research" and set(job) in (common | {"limit"}, common | {"limit", "email_lookup_limit"})
             and job["confirm_live"] is True and counted(job["limit"], 1, 25)
             and ("email_lookup_limit" not in job or job["email_lookup_limit"] is None
                  or type(job["email_lookup_limit"]) is int and job["email_lookup_limit"] >= 0)) or
            (a == "enrich" and set(job) in (common | {"limit"}, common | {"limit", "email_lookup_limit"})
             and job["confirm_live"] is True and type(job["limit"]) is int and job["limit"] >= 1
             and ("email_lookup_limit" not in job or job["email_lookup_limit"] is None
                  or type(job["email_lookup_limit"]) is int and job["email_lookup_limit"] >= 0)) or
            (a == "enrich_backlog" and cmd["campaign"] == "Write_your_book_config"
             and set(job) in (common | {"limit"}, common | {"limit", "email_lookup_limit"})
             and job["confirm_live"] is True and type(job["limit"]) is int and job["limit"] >= 1
             and ("email_lookup_limit" not in job or job["email_lookup_limit"] is None
                  or type(job["email_lookup_limit"]) is int and job["email_lookup_limit"] >= 0)) or
            (a == "full_cycle" and cmd["campaign"] == "Write_your_book_config"
             and set(job) >= common | {"target"} and set(job) <= common | {"target","segment","email_lookup_limit"}
             and job["confirm_live"] is True and matches(job["target"], r"[1-9][0-9]*")
             and ("segment" not in job or matches(job["segment"], r"[A-Za-z0-9 _-]{1,150}"))
             and ("email_lookup_limit" not in job or job["email_lookup_limit"] is None
                  or type(job["email_lookup_limit"]) is int and job["email_lookup_limit"] >= 0)) or
            (a == "source" and set(job) in (common | {"per_page"}, common | {"per_page", "segment"}) and job["confirm_live"] is True
             and counted(job["per_page"], 1, 100) and ("segment" not in job or matches(job["segment"], r"[A-Za-z0-9 _-]{1,150}")))):
            headers["Idempotency-Key"] = cmd["key"]
            return local("POST", base + "jobs", job, headers)
    return 400, None


def ready():
    try:
        status, body = local("GET", "/health")
        return status == 200 and isinstance(body, dict) and body.get("status") == "ok"
    except (OSError, ValueError, http.client.HTTPException):
        return False


CAMPAIGN = "Write_your_book_config"
FLAGS = "skipReason skip_reason email_unsubscribed suppressed unsubscribed opted_out do_not_contact existing_contact local_holdout is_suppressed"
OUTREACH = ("outreach_priority outreach_reader outreach_topic outreach_source_url outreach_reason "
            "outreach_evidence_status outreach_evidence_fact outreach_evidence_attributed_to "
            "outreach_publication_status outreach_publication_evidence outreach_different_project_evidence "
            "outreach_policy_id outreach_policy_version outreach_policy_sha256 outreach_research_receipt_sha256 "
            "outreach_assessment_sha256 campaign_company_key campaign_contact_role campaign_primary_contact_id "
            "campaign_alternate_contact_ids campaign_company_ambiguous")

def subset(value, keys):
    if not isinstance(value, dict):
        return {}
    return {k: value[k] for k in keys.split() if k in value}

def compact(x):
    if not isinstance(x, dict):
        raise ValueError("Invalid campaign record")
    y = subset(x, "id apollo_id name first_name last_name company company_name linkedin_url email qualification_status _regulator_identifiers " + FLAGS)
    y.update(subset(x, OUTREACH))
    y["email_enrichment"] = subset(x.get("email_enrichment"), "status attempts http_status")
    y["organization"] = subset(x.get("organization"), "id name")
    y["contact"] = subset(x.get("contact"), FLAGS)
    if x.get("qualification_status") != "qualified":
        return y
    y.update(subset(x, "title industry contact_id organization_id email_status email_domain_catchall email_domain_catchall_verdict match_confidence email_from_customer extrapolated_email_confidence revealed_for_current_team"))
    y["organization"].update(subset(x.get("organization"), "website_url primary_domain industry"))
    # Only send personal addresses that would invalidate a candidate work address.
    contact = x.get("contact") or {}
    y["contact"].update(subset(contact, "id person_id organization_id name organization_name email email_status email_domain_catchall email_from_customer"))
    emails = [subset(e, "email email_status free_domain email_from_customer extrapolated_email_confidence email_domain_catchall email_unsubscribed") for e in contact.get("contact_emails") or []]
    y["contact"]["contact_emails"] = emails
    addresses = {str(s or '').strip().lower() for s in [x.get('email'), *(e.get('email') for e in emails)]}
    y["personal_emails"] = [s for s in x.get("personal_emails") or [] if isinstance(s,str) and s.strip().lower() in addresses]
    q = x.get("qualification") or {}
    r = q.get("research") or {}
    ratings = [subset(c, "criterion_id mandatory status") for c in q.get("criterion_scores") or []]
    facts = []
    for c in r.get("criteria_evaluations") or []:
        if isinstance(c,dict) and c.get("criterion_id") in {"C01","C02","C03"}:
            facts.append({**subset(c,"criterion_id status"), "evidence":[subset(e,"fact source_url") for e in c.get("evidence") or []]})
    y["qualification"] = {**subset(q,"score threshold qualification_status"),"criterion_scores":ratings,"research":{
        "prospect_identity":subset(r.get("prospect_identity"),"name current_company identity_verification_status"),
        "identified_disqualifiers":subset(r.get("identified_disqualifiers"),"confirmed"),"criteria_evaluations":facts}}
    return y

def campaign_file():
    project = Path.home() / "Chives/chives-python"
    root = os.environ.get("CHIVES_CAMPAIGN_ROOT")
    if root is None and (project / ".env").is_file():
        from dotenv import dotenv_values
        root = dotenv_values(project / ".env").get("CHIVES_CAMPAIGN_ROOT")
    root = (project / (root or ".")).resolve()
    folder = root / CAMPAIGN
    path = folder / "leads.jsonl"
    if folder.is_symlink() or path.is_symlink() or not path.is_file():
        raise FileNotFoundError("Campaign file unavailable")
    return path


def outreach_descriptor(folder):
    """Read campaign metadata only; policy decisions belong to the application."""
    generic = folder / "qualification_logic.md"
    paths = [generic] if generic.is_file() else sorted(folder.glob("*_qualification_logic.md"))
    if len(paths) != 1:
        raise ValueError("Campaign qualification configuration is missing or ambiguous")
    text = paths[0].read_text(encoding="utf-8")
    settings = re.findall(r"^- Outreach policy:\s*(\S+)\s*$", text, re.M)
    blocks = re.findall(r"^```outreach-policy\s*\n(.*?)\n```", text, re.M | re.S)
    if not settings and not blocks:
        return None
    if len(settings) != 1 or len(blocks) != 1:
        raise ValueError("Invalid campaign outreach descriptor")
    policy = json.loads(blocks[0])
    if policy.get("id") != settings[0] or policy.get("campaign") != folder.name:
        raise ValueError("Outreach descriptor belongs to another campaign")
    return {"id": policy["id"], "version": policy["version"],
            "sha256": hashlib.sha256(text[text.index("## Outreach Priority Policy"):].encode()).hexdigest()}

def sync_once(key, path, send=None):
    if send is None: send=host
    def stamp():
        s=path.stat()
        return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns)
    before=stamp()
    if before[2] > 256 * 1024 * 1024:
        raise OverflowError()
    rows, total_bytes, digest = [], 0, hashlib.sha256()
    with path.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip(): continue
            row=json.dumps(compact(json.loads(line)),ensure_ascii=False,separators=(",",":"),sort_keys=True,allow_nan=False)
            encoded=(row+"\n").encode()
            total_bytes+=len(encoded)
            if len(encoded)>512000 or total_bytes>32*1024*1024 or len(rows)>=25000: raise OverflowError()
            rows.append(row)
            digest.update(encoded)
    if before!=stamp(): raise OSError("Roster changed; retry sync before confirming deliveries")
    def request(op, data):
        code, res=send("sean-"+op,key,data)
        if code!=200: raise OSError("Snapshot declined")
        return res
    start=request("begin",{"campaign":CAMPAIGN,"digest":digest.hexdigest(),"total":len(rows),
                           "outreach_policy":outreach_descriptor(path.parent)})
    if start.get("current"): return True
    transfer=start["id"]
    i=0
    while i<len(rows):
        group=[]; size=0
        while i+len(group)<len(rows) and len(group)<75:
            row=rows[i+len(group)]
            size+=len(json.dumps(row,ensure_ascii=False).encode())
            if group and size>900000: break
            group.append(row)
        if request("page",{"id":transfer,"offset":i,"lines":group}).get("next")!=i+len(group): raise ValueError("Invalid page receipt")
        i+=len(group)
    if before!=stamp(): raise OSError("Roster changed; sync not complete")
    request("commit",{"id":transfer})
    return True

def sync_loop(credential):
    while True:
        try:
            sync_once(credential,campaign_file())
        except Exception as e:
            issue = "missing_file" if isinstance(e,FileNotFoundError) else "snapshot_too_large" if isinstance(e,OverflowError) else "read_failed" if isinstance(e,(TypeError, ValueError, AttributeError)) else "sync_failed"
            try: host("sean-state",credential,{"issue":issue})
            except Exception: pass
        time.sleep(30)


def loop(credential):
    threading.Thread(target=sync_loop,args=(credential,),daemon=True).start()
    backoff = 2
    while True:
        try:
            status, msg = host("poll", credential, {"apiReady": ready()})
            if status == 401:
                time.sleep(60)
                continue
            if status != 200:
                raise OSError("poll failed")
            backoff = 2
            identity, expiry = msg.get("id"), msg.get("expires", 0)
            if matches(identity, r"[0-9a-f-]{36}") and type(expiry) is int:
                if expiry <= int(time.time() * 1000):
                    code, result = 504, None
                else:
                    try:
                        code, result = execute(msg.get("command"))
                    except (ValueError, OSError, http.client.HTTPException):
                        code, result = 502, None
                # A lost acknowledgment never re-executes a command.
                host("result", credential, {"id": identity, "status": code, "data": result})
        except (ValueError, OSError, http.client.HTTPException):
            time.sleep(backoff)
            backoff = min(30, 2 * backoff)


def private_write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def install():
    if sys.platform != "darwin" or not sys.stdin.isatty():
        sys.exit("Run setup in Terminal on the iMac.")
    ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(ROOT, 0o700)
    script = ROOT / "connector.py"
    agent_dir = Path.home() / "Library/LaunchAgents"
    agent_dir.mkdir(parents=True, exist_ok=True)
    plist = agent_dir / (LABEL + ".plist")
    # Verify the existing credential without touching the running agent or re-pairing it.
    paired = False
    if KEY.exists():
        credential = KEY.read_text().strip()
        code, _ = host("sean-begin",credential,{})
        if code == 400: paired = True
        elif code != 401: sys.exit("Could not verify the existing pairing. Try setup again when Hostinger is reachable.")
    if not paired:
        pair = getpass.getpass("Paste the one-time code from your Chives operator console: ").strip()
        if not matches(pair, r"[a-zA-Z0-9_-]{43}"):
            sys.exit("Invalid code format. No device was paired.")
        credential = secrets.token_urlsafe(32)
        next_key = ROOT / "pending-device.key"
        private_write(next_key, credential.encode())
        status, _ = host("pair", pair, {"digest": hashlib.sha256(credential.encode()).hexdigest()})
        if status != 200:
            sys.exit("Pairing declined. Check the console for an existing device or generate a fresh code.")
        os.replace(next_key, KEY)
    private_write(script, Path(__file__).read_bytes())
    private_write(plist, plistlib.dumps({"Label": LABEL, "ProgramArguments": [sys.executable, str(script), "run"],
                  "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 15}))
    domain = "gui/" + str(os.getuid())
    subprocess.run(["/bin/launchctl","bootout",domain + "/" + LABEL], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["/bin/launchctl","enable",domain + "/" + LABEL],check=True)
    subprocess.run(["/bin/launchctl","bootstrap",domain,str(plist)],check=True)
    print("Paired. The connector will start at Mac login. Leave the Chives Python API running."
          if ready() else "Paired. Start the Chives Python API on 127.0.0.1:8000, then refresh the dashboard.")


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] == ["install"]:
        install()
    elif sys.argv[1:] == ["run"]:
        loop(KEY.read_text().strip())
    else:
        sys.exit("Usage: connector.py install | run")
