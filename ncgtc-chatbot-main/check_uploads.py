import sqlite3, json

conn = sqlite3.connect("data/uploaded_vectors.db")
rows = conn.execute(
    "SELECT collection, doc_id, metadata_json FROM uploaded_chunks "
    "WHERE content LIKE ? OR content LIKE ? LIMIT 5",
    ("%GSCD%", "%Corporate Debt%"),
).fetchall()

for r in rows:
    meta = json.loads(r[2])
    print(r[0], "|", meta.get("scope"), "|", meta.get("filename"), "|", meta.get("title"))

print("total matching rows:", len(rows))
