import os
import uvicorn

print('DEV: api says: "Starting the frontend connection. One server, one job worker."')
uvicorn.run("chives_api.main:app", host=os.environ.get("CHIVES_HOST", "127.0.0.1"),
            port=int(os.environ.get("PORT", "8000")), workers=1)
