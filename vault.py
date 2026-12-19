"""Validated snapshots and same-workspace restores. The live DB is never unzipped over."""
import hashlib,json,os,shutil,sqlite3,tempfile,threading,uuid,zipfile,re
from contextlib import closing,contextmanager
from pathlib import Path
from datetime import timedelta
import storage as s
import schema_versions

ROOT=s.DATA/'maintenance'
lock=s.maintenance_lock
errors={}
def check(ok,msg):
    if not ok:s.fail(msg)

def atomic(file,obj):
    file.parent.mkdir(parents=True,exist_ok=True)
    tmp=file.with_suffix('.new')
    tmp.write_text(json.dumps(obj,ensure_ascii=False),encoding='utf8')
    tmp.replace(file)

def policy(space):
    f=ROOT/(space+'.json')
    return json.loads(f.read_text('utf8')) if f.exists() else {'enabled':space=='work','days':14,'weeks':8,'months':6}

def folder(space):
    return ROOT/'backups'/space

def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def valid_path(path):
    check(isinstance(path,str) and all(x and x not in ('.','..') and not x.endswith((' ','.'))
          and not re.search(r'[\\:\x00-\x1f]',x) and not Path(x).is_reserved() for x in path.split('/')),'照片路径无效')

def pictures(db):
    photos=dict(db.execute('select path,digest from photos'))
    for (payload,) in db.execute('select payload from recycle'):
        row=json.loads(payload)
        for ph in row.get('photos',[]):photos[ph['path']]=ph['digest']
    for path in photos:valid_path(path)
    return photos

def stat(db):
    return {table:db.execute('select count(*) from '+table).fetchone()[0] for table in schema_versions.KINDS}

def schema(db):
    return {(kind,name):sql for kind,name,sql in db.execute("select type,name,sql from sqlite_master where name not like 'sqlite_%'")}

def integrity(db):
    check(db.execute('pragma integrity_check').fetchall()==[('ok',)] and not db.execute('pragma foreign_key_check').fetchall(),'数据库完整性或关联校验失败')
    schema_versions.check_version(db)

def dbpath(space):
    return s.DATA/space/'records.db'

def backup(space,kind='manual'):
    with lock:
        d=folder(space);d.mkdir(exist_ok=True,parents=True)
        dest=d/(kind+'-'+s.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6]+'.zip')
        with tempfile.TemporaryDirectory(dir=d) as tmp:
            f=Path(tmp)/'records.db'
            with closing(sqlite3.connect(dbpath(space))) as src, closing(sqlite3.connect(f)) as db:
                src.backup(db)
                integrity(db)
                counts=stat(db)
                photos=pictures(db)
                uid=version(db)
            archive=Path(tmp)/'snapshot.zip'
            with zipfile.ZipFile(archive,'w',allowZip64=True) as z:
                z.write(f,'records.db')
                for path,h in photos.items():
                    photo=s.read_photo(space,{'path':path})
                    check(sha(photo)==h,'照片校验失败，未生成备份')
                    z.write(photo,'photos/'+path)
                z.writestr('snapshot.json',json.dumps(dict(version=1,space=space,workspace=uid,sha256=sha(f),counts=counts)))
            with zipfile.ZipFile(archive) as z:check(z.testzip() is None,'写入后校验失败')
            archive.replace(dest)
        errors.pop(space,None)
        return dest.name

def history(space):
    return sorted(folder(space).glob('*.zip'),key=lambda p:p.stat().st_mtime,reverse=True)

def info(space):
    with lock:
        files=history(space)
        return dict(path=str(folder(space)),config=policy(space),error=errors.get(space,''),count=len(files),
            files=[dict(name=f.name,size=f.stat().st_size,time=s.datetime.fromtimestamp(f.stat().st_mtime,s.CST).strftime('%Y-%m-%d %H:%M:%S')) for f in files[:100]])

def scheduled(space):
    with lock:
        cfg=policy(space)
        if not cfg['enabled']:return
        autos=[f for f in history(space) if re.fullmatch('auto-[0-9]{8}-[0-9]{6}-[0-9a-f]{6}.zip',f.name)]
        if any(p.name.startswith('auto-'+s.now().strftime('%Y%m%d')) for p in autos):return
        latest=backup(space,'auto')
        keep={latest}
        for interval,fmt in [('days','%Y%m%d'),('weeks','%G%V'),('months','%Y%m')]:
            seen={s.now().strftime(fmt)}
            for f in autos:
                date=s.datetime.strptime(f.name[5:13],'%Y%m%d').strftime(fmt)
                if date not in seen and len(seen)<cfg[interval]:
                    keep.add(f.name);seen.add(date)
        for f in autos:
            if f.name not in keep:f.unlink()

def safe_schedule():
    for space in ('work','demo'):
        try:scheduled(space)
        except Exception as e:errors[space]=str(e)[:200]

def version(db):
    return db.execute('select uid from workspace_info').fetchone()[0]

def restore(space,stream,commit,expected):
    with lock,tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        stream.seek(0)
        fingerprint=hashlib.file_digest(stream,'sha256').hexdigest()
        stream.seek(0)
        with zipfile.ZipFile(stream) as z:
            names=z.namelist()
            check('records.db' in names and len(set(names))==len(names),'请选择完整备份，不能使用手机检查包')
            check(sum(i.file_size for i in z.infolist())<shutil.disk_usage(ROOT).free,'暂存空间不足')
            f=Path(tmp)/'records.db'
            with z.open('records.db') as src,f.open('xb') as dest:shutil.copyfileobj(src,dest)
            if 'snapshot.json' in names:
                meta=json.loads(z.read('snapshot.json'))
                check(meta['sha256']==sha(f) and meta['space']==space,'备份内容或空间不符')
            with closing(sqlite3.connect(f)) as db,closing(sqlite3.connect(dbpath(space))) as live:
                db.execute('PRAGMA trusted_schema=OFF')
                source=schema(db);current=schema(live)
                check(all(current.get(k)==v for k,v in source.items()),'数据库结构不兼容，请使用同版本完整备份')
                check(version(db)==version(live),'备份不是当前工作空间，已拒绝恢复')
                integrity(db)
                with db:
                    db.execute('BEGIN IMMEDIATE')
                    schema_versions.migrate(db)
                check(schema(db)==current,'备份缺少必要结构')
                photos=pictures(db)
                result=dict(before=stat(live),after=stat(db),photos=len(photos))
                state=hashlib.sha256()
                for row in live.execute("SELECT kind,local_id,uid,revision FROM record_metadata ORDER BY kind,local_id"):
                    state.update(repr(row).encode())
                for row in live.execute("SELECT * FROM events ORDER BY id"):
                    state.update(repr(row).encode())
                result['token']=hashlib.sha256((fingerprint+str(result)+version(live)+state.hexdigest()).encode()).hexdigest()
                pending=[]
                for idx,(path,h) in enumerate(photos.items()):
                    temp=Path(tmp)/str(idx)
                    with z.open('photos/'+path) as src,temp.open('xb') as dest:shutil.copyfileobj(src,dest)
                    check(sha(temp)==h,'备份照片校验失败')
                    for dst in s.paths(space,path):
                        check(any(dst.resolve().is_relative_to(root.resolve()) for root in [s.DATA/space/'photos',s.backup_root(space)/space]),'非法照片位置')
                        if dst.exists():check(sha(dst)==h,'同名照片内容不同，已停止恢复')
                        else:pending.append((temp,dst,h))
                if not commit:return result
                check(expected==result['token'],'文件或当前记录数已变化，请重新预览')
                result['safety']=backup(space,'before-restore')
                for temp,dst,h in pending:
                    dst.parent.mkdir(exist_ok=True,parents=True)
                    staging=dst.with_name(dst.name+'.'+uuid.uuid4().hex+'.part')
                    try:
                        shutil.copyfile(temp,staging)
                        check(sha(staging)==h,'恢复照片写入失败')
                        staging.rename(dst)
                    finally:staging.unlink(missing_ok=True)
                db.backup(live)
                integrity(live)
                return result

