import json
import urllib.request

data = json.load(urllib.request.urlopen("http://127.0.0.1:8000/stories?limit=5"))
for s in data:
    img = s.get("image_url") or ""
    tag = ("YES " + img[:70]) if img else "NONE"
    print(f"{s['id']}: {s['headline'][:45]} | img={tag}")

all_stories = json.load(urllib.request.urlopen("http://127.0.0.1:8000/stories?limit=500"))
withimg = sum(1 for s in all_stories if s.get("image_url"))
print(f"total via API: {len(all_stories)}, with image: {withimg}")
