"""Read-only HighLevel connection checks. No enrollment, writes or sending."""
import json
import os
import re
import socket
from http.client import HTTPSConnection, HTTPException
from urllib.parse import urlencode

CAMPAIGN = "Write_your_book_config"
HOST = "services.leadconnectorhq.com"


def _request(token, path, search=None, *, version="2021-07-28"):
    # The only POST is a contact search. Never follow redirects with a token.
    headers = {"Authorization": "Bearer " + token, "Version": version, "Accept": "application/json"}
    conn = HTTPSConnection(HOST, timeout=8)
    try:
        if search is None:
            conn.request("GET", path, headers=headers)
        else:
            headers["Content-Type"] = "application/json"
            conn.request("POST", path, json.dumps(search), headers)
        response = conn.getresponse()
        if response.status != 200:
            return f"http_{response.status}", {}
        data = json.loads(response.read(2_097_153))
        if not isinstance(data, dict):
            return "invalid_response", {}
        return "ok", data
    except socket.gaierror:
        return "dns_failure", {}
    except (OSError, HTTPException):
        return "connection_failed", {}
    except (ValueError, RecursionError):
        return "invalid_response", {}
    finally:
        conn.close()


def check():
    token = os.getenv("GHL_API_TOKEN", "").strip()
    loc = os.getenv("GHL_LOCATION_ID", "").strip()
    workflow = os.getenv("GHL_WORKFLOW_ID", "").strip()
    if not re.fullmatch(r"[!-~]+", token) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", loc):
        return {"ok": False, "configuration": "missing_or_invalid"}
    if workflow and not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", workflow):
        return {"ok": False, "configuration": "invalid_workflow_id"}
    result = {"ok": False, "workflows": "not_checked", "contacts": "not_checked",
              "statistics": "not_checked" if workflow else "workflow_id_required"}
    query = urlencode({"locationId": loc})
    state, data = _request(token, "/workflows?" + query)
    if state == "http_404":
        state, data = _request(token, "/workflows/?" + query)
    result["workflows"] = state
    if state != "ok":
        return result
    flows = data.get("workflows")
    if not isinstance(flows, list) or any(
        not isinstance(x, dict) or x.get("locationId", loc) != loc for x in flows
    ):
        result["workflows"] = "invalid_response"
        return result
    result["workflow_count"] = len(flows)
    state, data = _request(token, "/contacts/search", {"locationId": loc, "page": 1, "pageLimit": 1})
    result["contacts"] = state
    if state == "ok" and not isinstance(data.get("contacts"), list):
        result["contacts"] = "invalid_response"
    if workflow:
        if not any(x.get("id") == workflow for x in flows):
            result["statistics"] = "workflow_not_found"
        else:
            # The dated stats route requires a different permission (emails/schedule.readonly).
            state, data = _request(
                token, f"/emails/locations/{loc}/campaigns/stats/workflow-campaigns/{workflow}",
                version="v3",
            )
            result["statistics"] = state
            if state == "ok" and (data.get("sourceId") != workflow or data.get("locationId") != loc
                                  or data.get("source") != "workflow-campaigns"
                                  or not isinstance(data.get("stats"), dict)
                                  or type(data["stats"].get("sent")) not in (int, float)):
                result["statistics"] = "invalid_response"
    result["ok"] = all(result[k] == "ok" for k in ("workflows", "contacts", "statistics"))
    return result


if __name__ == "__main__":
    from dotenv import load_dotenv
    from .settings import PROJECT_DIR
    load_dotenv(PROJECT_DIR / ".env")
    report = check()
    print(json.dumps(report))
    raise SystemExit(0 if report["ok"] else 1)
