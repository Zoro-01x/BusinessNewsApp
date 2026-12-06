import urllib.request, json

# Search "political news"
req = urllib.request.Request('http://127.0.0.1:8000/stories?q=political%20news', headers={'Content-Type': 'application/json'})
resp = urllib.request.urlopen(req)
results = json.loads(resp.read().decode())
print(f'SEARCH: "political news"')
print(f'Total results: {len(results)}')
for r in results[:5]:
    print(f'  ID {r["id"]}: {r["headline"][:90]}')
    print(f'    summary: {r.get("summary_60","")[:90]}')
    print(f'    source: {r["source_name"]}')
    print()
