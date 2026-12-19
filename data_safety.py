"""Offline, non-destructive data copy. Stop all application writers before use."""
from pathlib import Path
from contextlib import closing
import hashlib,json,sqlite3,shutil,sys,uuid
import schema_versions as schema

SPACES=('work','demo')

def require(ok,reason):
    if not ok:
        raise RuntimeError(reason)

def digest(f):
    with f.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()

def readonly(p):
    return closing(sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True))

def dbfile(root,space):
    return root/space/'records.db'

def verify(root, reference=None):
    result={'directory':str(root.resolve())}
    for space in SPACES:
        with readonly(dbfile(root,space)) as db:
            require(db.execute('PRAGMA integrity_check').fetchall()==[('ok',)],'数据库完整性异常')
            require(not db.execute('PRAGMA foreign_key_check').fetchall(),'数据关联异常')
            schema.check_version(db)
            result[space]=db.execute('select uid from workspace_info').fetchone()[0]
            photos=db.execute('select path,digest from photos').fetchall()
            for (payload,) in db.execute('select payload from recycle'):
                photos.extend((p['path'],p['digest']) for p in json.loads(payload).get('photos',[]))
            for path,sha in photos:
                for base in (root/space/'photos',root/'照片备份'/space if space=='work' else root/'demo'/'示例备份'/space):
                    f=(base/path).resolve()
                    require(f.is_relative_to(base.resolve()) and f.is_file() and digest(f)==sha,'照片或副本缺失或损坏：'+path)
            if reference:
                with readonly(dbfile(reference,space)) as old:
                    for (name,) in old.execute("select name from sqlite_master where type='table'"):
                        sql='SELECT * FROM "' + name.replace('"','""') + '" ORDER BY rowid'
                        require(db.execute(sql).fetchall()==old.execute(sql).fetchall(),'表内容不一致 '+name)
            print(space,{t:db.execute('select count(*) from '+t).fetchone()[0] for t in schema.KINDS},'含回收站照片',len(photos))
    require(result['work']!=result['demo'],'正式库与示例库身份重复')
    return result

def copy_tree(src,dest,upgrade=False,external=None):
    src,dest=src.resolve(),dest.resolve()
    require(not dest.exists() and not dest.is_relative_to(src),'目标必须不存在且位于源目录外')
    if external:
        require(not dest.is_relative_to(external.resolve()),'目标不能位于照片副本目录')
    temp=dest.with_name(dest.name+'.partial-'+uuid.uuid4().hex)
    temp.mkdir(parents=True)
    for space in SPACES:
        target=dbfile(temp,space)
        target.parent.mkdir(exist_ok=True)
        with readonly(dbfile(src,space)) as old,closing(sqlite3.connect(target)) as db:
            old.backup(db)
            if upgrade:
                with db:
                    db.execute('BEGIN IMMEDIATE')
                    schema.migrate(db)
                    schema.migrate(db)
                    for t in schema.KINDS:
                        require(not db.execute(f"SELECT 1 FROM {t} r LEFT JOIN record_metadata m ON m.local_id=r.id AND m.kind=? WHERE m.uid IS NULL",(t,)).fetchone(),'业务标识缺失')
                    require(not db.execute("select 1 from field_ids f join record_metadata m on m.kind=f.kind and m.local_id=f.local_id where m.uid!=f.uid").fetchone(),'移动标识不一致')
    for base,out in [(src,temp)]+([(external/'work',temp/'照片备份'/'work')] if external else []):
        for f in base.rglob('*'):
            if not f.is_file() or f.name.startswith('records.db') or f.relative_to(base).parts[0]=='logs':continue
            require(f.resolve().is_relative_to(base.resolve()),'不支持链接到外部文件')
            d=out/f.relative_to(base)
            d.parent.mkdir(parents=True,exist_ok=True)
            if d.exists():require(digest(d)==digest(f),'备份目录文件冲突')
            else:shutil.copy2(f,d)
            require(digest(f)==digest(d),'复制文件校验失败')
    verify(temp,src)
    temp.rename(dest)

def switch(root,program):
    # Only after the user has stopped the old service. Never modify the old directory.
    config=verify(root)
    with readonly(dbfile(root,'work')) as db:
        require(db.execute('select max(version) from schema_migrations').fetchone()[0]==schema.VERSION,'目标尚未升级')
    p=program/'data-location.json'
    if p.exists():
        old=json.loads(p.read_text('utf8'))
        require(all(config[s]==old[s] for s in SPACES),'禁止切换到其他工作空间')
    else:
        for s in SPACES:
            with readonly(dbfile(program/'data',s)) as db:
                require(config[s]==db.execute('select uid from workspace_info').fetchone()[0],'目标数据库与原库不匹配')
    tmp=p.with_suffix('.tmp-'+uuid.uuid4().hex)
    tmp.write_text(json.dumps(config,ensure_ascii=False),encoding='utf8')
    tmp.replace(p)

if __name__=='__main__':
    args=[Path(x).resolve() for x in sys.argv[2:]]
    mode=sys.argv[1]
    if mode=='verify':verify(*args)
    elif mode in ('backup','migrate'):copy_tree(*args[:2],upgrade=mode=='migrate',external=args[2] if len(args)>2 else None)
    elif mode=='activate':switch(*args)
    else:raise SystemExit('backup|migrate 源 目标 [照片副本根目录] / verify 目录 / activate 目标 程序目录')

