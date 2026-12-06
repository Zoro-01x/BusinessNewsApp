import os, sqlite3
conn = sqlite3.connect(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'businessnews.db'))

# Check if any story has 'political' or 'news' in title/summary
print('--- Stories with POLITICAL in headline or summary ---')
rows = conn.execute("SELECT id, headline, summary_60 FROM stories WHERE lower(headline) LIKE '%political%' OR lower(summary_60) LIKE '%political%' LIMIT 5").fetchall()
print(f'Count: {len(rows)}')
for r in rows:
    print(f'  {r[0]}: {r[1][:60]} ... {(r[2] or "")[:60]}')

print()
print('--- Stories with NEWS in headline ---')
rows = conn.execute("SELECT id, headline FROM stories WHERE lower(headline) LIKE '%news%' LIMIT 5").fetchall()
print(f'Count: {len(rows)}')
for r in rows:
    print(f'  {r[0]}: {r[1]}')

# Check what stories contain 'oil'
print()
print('--- Stories with OIL in headline or summary ---')
rows = conn.execute("SELECT id, headline FROM stories WHERE lower(headline) LIKE '%oil%' OR lower(summary_60) LIKE '%oil%' LIMIT 5").fetchall()
print(f'Count: {len(rows)}')
for r in rows:
    print(f'  {r[0]}: {r[1][:80]}')

conn.close()
