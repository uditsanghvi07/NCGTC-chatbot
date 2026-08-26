import sqlite3, json

conn = sqlite3.connect("data/knowledge_vectors.db")
rows = conn.execute(
    "SELECT source_url, metadata_json, substr(content,1,150) FROM kb_chunks "
    "WHERE content LIKE ?",
    ("%Guarantee Scheme for Corporate Debt%",),
).fetchall()

for r in rows:
    meta = json.loads(r[1])
    print("-----")
    print("url:", r[0])
    print("title:", meta.get("title"), "| filename:", meta.get("filename"), "| source_type:", meta.get("source_type"))
    print("preview:", r[2].replace(chr(10), " "))
