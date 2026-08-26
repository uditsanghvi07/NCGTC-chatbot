import sqlite3, json

conn = sqlite3.connect("data/knowledge_vectors.db")
rows = conn.execute(
    "SELECT collection, source_url, metadata_json FROM kb_chunks "
    "WHERE content LIKE ? OR content LIKE ? LIMIT 5",
    ("%GSCD%", "%Corporate Debt%"),
).fetchall()

for r in rows:
    meta = json.loads(r[2])
    print(r[0], "|", r[1], "|", meta.get("title"), "|", meta.get("filename"))

print("total matching rows:", len(rows))
