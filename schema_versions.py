"""Additive migrations; callers hold the SQLite write transaction."""
import json
import uuid

VERSION = 1
KINDS = ('projects','plans','visits','issues','photos')


def check_version(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='schema_migrations'").fetchone():
        current = db.execute("SELECT coalesce(max(version),0) FROM schema_migrations").fetchone()[0]
        if current > VERSION:
            raise RuntimeError("数据库版本较新，请使用匹配的程序，禁止降级写入")


def migrate(db):
    check_version(db)
    db.execute("""CREATE TABLE IF NOT EXISTS schema_migrations(
        version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
    if db.execute("SELECT 1 FROM schema_migrations WHERE version=1").fetchone():
        return
    db.execute("""CREATE TABLE record_metadata(
        kind TEXT NOT NULL, local_id INTEGER NOT NULL, uid TEXT UNIQUE NOT NULL,
        source TEXT NOT NULL, created_at TEXT, modified_at TEXT,
        revision INTEGER NOT NULL DEFAULT 1, PRIMARY KEY(kind,local_id))""")
    for kind in KINDS:
        db.execute(f"""CREATE TRIGGER mark_{kind}_revision AFTER UPDATE ON {kind}
            BEGIN UPDATE record_metadata SET modified_at=CURRENT_TIMESTAMP,revision=revision+1
            WHERE kind='{kind}' AND local_id=NEW.id; END""")
    fill_ids(db, historical=True)
    db.execute("INSERT INTO schema_migrations(version) VALUES (1)")


def fill_ids(db, historical=False):
    workspace=db.execute("SELECT uid FROM workspace_info").fetchone()[0]
    namespace=uuid.UUID(workspace)
    def add(kind, rid, mobile):
        uid=mobile or str(uuid.uuid5(namespace,f'{kind}:{rid}'))
        source='mobile' if mobile else ('legacy' if historical else 'desktop')
        db.execute("""INSERT INTO record_metadata(kind,local_id,uid,source,created_at)
            VALUES(?,?,?,?,CASE WHEN ? THEN NULL ELSE CURRENT_TIMESTAMP END)
            ON CONFLICT(kind,local_id) DO NOTHING""",(kind,rid,uid,source,historical))
    for k in KINDS:
        for rid,mobile in db.execute(f"""SELECT r.id,f.uid FROM {k} r
          LEFT JOIN field_ids f ON f.kind=? AND f.local_id=r.id
          WHERE NOT EXISTS (SELECT 1 FROM record_metadata m WHERE m.kind=? AND m.local_id=r.id)""",(k,k)):
            add(k,rid,mobile)
    if historical:
        for (payload,) in db.execute("SELECT payload FROM recycle"):
            data=json.loads(payload)
            for k in KINDS:
                for row in data.get(k,[]):
                    rid=row['id']
                    field=db.execute('SELECT uid FROM field_ids WHERE kind=? AND local_id=?',(k,rid)).fetchone()
                    add(k,rid,field and field[0])

