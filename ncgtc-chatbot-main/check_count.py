import sqlite3
for db, table in [("data/knowledge_vectors.db","kb_chunks"), ("data/uploaded_vectors.db","uploaded_chunks")]:
    try:
        conn = sqlite3.connect(db)
        n = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE content LIKE ?", ("%Guarantee Scheme for Corporate Debt%",)).fetchone()[0]
        print(db, "->", n, "chunks mention full GSCD scheme name")
    except Exception as e:
        print(db, "ERROR:", e)
