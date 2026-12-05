import os
import getpass
import sys
import uvicorn
from .settings import Settings

settings = Settings.from_env()
if not settings.admin_password.strip():
    if not sys.stdin.isatty():
        sys.exit("Set CHIVES_ADMIN_PASSWORD in the server environment, or start Python in Terminal to enter your existing console password.")
    os.environ["CHIVES_ADMIN_PASSWORD"] = getpass.getpass("Python console password (hidden): ")
    settings = Settings.from_env()
settings.validate()

print('DEV: api says: "Starting the frontend connection. One server, one job worker."')
uvicorn.run("chives_api.main:app", host=os.environ.get("CHIVES_HOST", "127.0.0.1"),
            port=int(os.environ.get("PORT", "8000")), workers=1)
