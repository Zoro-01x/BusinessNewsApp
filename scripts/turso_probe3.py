"""Debug: print the raw Turso v2 pipeline result JSON shape for one SELECT."""

import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

for line in (ROOT / ".env").read_text().splitlines():
    if "=" in line and not line.strip().startswith("#"):
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())

import httpx  # noqa: E402

url = os.environ["TURSO_URL"]
token = os.environ["TURSO_TOKEN"]
host = url.split("://", 1)[-1].strip().strip("/")
resp = httpx.post(
    f"https://{host}/v2/pipeline",
    json={"requests": [
        {"type": "execute", "stmt": {"sql": "SELECT id FROM stories WHERE moderation_status='approved' ORDER BY id DESC LIMIT 2"}},
        {"type": "close"},
    ]},
    headers={"Authorization": f"Bearer {token}"},
    timeout=30,
)
print("STATUS:", resp.status_code)
body = resp.json()
r0 = body["results"][0]
print("RESULT_TYPE:", r0.get("type"))
res = (r0.get("response") or {}).get("result") or {}
print("RESULT_KEYS:", sorted(res.keys()) if isinstance(res, dict) else type(res).__name__)
print("COLS_SAMPLE:", json.dumps((res.get("cols") or [])[:1])[:200] if isinstance(res, dict) else "")
print("ROWS_SAMPLE:", json.dumps((res.get("rows") or [])[:1])[:300] if isinstance(res, dict) else "")
