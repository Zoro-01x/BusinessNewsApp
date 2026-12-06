"""Screenshot the BusinessNewsApp tab via CDP and save as PNG."""
import base64
import json
import sys
import urllib.request

from cdp_lib import CDP


def main():
    targets = json.load(urllib.request.urlopen("http://127.0.0.1:9222/json"))
    target = None
    for t in targets:
        if "127.0.0.1:8000/app" in t.get("url", ""):
            target = t
            break
    if not target:
        print("app tab not found; targets:")
        for t in targets:
            print("  ", t.get("url", "")[:100])
        sys.exit(1)

    cdp = CDP(target["id"])
    try:
        res = cdp.call("Page.captureScreenshot", {"format": "png"}, timeout=20)
    finally:
        cdp.close()

    data = (res or {}).get("result", {}).get("data")
    if not data:
        print("no screenshot data:", json.dumps(res or {})[:300])
        sys.exit(1)
    out = r"D:\Aariv\Learning Python\BusinessNewsApp\app_screenshot.png"
    with open(out, "wb") as f:
        f.write(base64.b64decode(data))
    print("saved", out)


if __name__ == "__main__":
    main()
