"""Scoped LAN transfers. A connection alone never grants business access."""
import json, hashlib, tempfile, zipfile, uuid, threading
from io import BytesIO
from fastapi import Request, UploadFile, HTTPException
from starlette.concurrency import run_in_threadpool
import field_transfer as field
import storage as s
import pairing as p

slots=threading.BoundedSemaphore(2)
MAX=215*1024**2

def scope(auth):
    with p.lock:
        device=p.session(auth)
        space=p.grants.get(device['id'])
        if device['status']!='connected' or not space:
            s.fail('请电脑端为本设备开启同步',403)
        return space

def catalog(auth):
    with s.maintenance_lock:
        space=scope(auth)
        data=field.catalog(space)
        with s.connect(space) as (db,_):
            items=[dict(r) for r in db.execute("""SELECT i.*,v.project,v.checked,m.uid,m.revision AS version
             FROM issues i JOIN visits v ON v.id=i.visit JOIN record_metadata m
             ON m.kind='issues' AND m.local_id=i.id ORDER BY i.id DESC""")]
            lookup={i['id']:i for i in items}
            for i in items:i['history']=[]
            for r in db.execute("SELECT issue,action,note,time FROM events ORDER BY id"):
                if r['issue'] in lookup:lookup[r['issue']]['history'].append(dict(r))
            data['rectifications']=items
        return data

@p.api.get('/sync/v1/catalog')
def download(req:Request):
    return catalog(req.headers.get('authorization',''))

def feedback(space,file):
    import app
    with zipfile.ZipFile(file) as z:
        names=z.namelist()
        field.require(2<=len(names)<=5 and len(set(names))==len(names))
        field.require(z.getinfo('manifest.json').file_size<=65536)
        m=json.loads(z.read('manifest.json'))
        key='feedback:'+str(uuid.UUID(m['id']))
        attachments=m['photos']
        field.require(isinstance(attachments,list) and len(attachments)==len(names)-1)
        images=[]
        for a in attachments:
            path='attachments/'+str(uuid.UUID(a['id']))
            field.require(z.getinfo(path).file_size<=20*1024**2)
            buf=z.read(path)
            field.require(hashlib.sha256(buf).hexdigest()==a['sha256'],'整改照片校验失败')
            images.append(UploadFile(file=BytesIO(buf)))
        digest=hashlib.sha256(json.dumps(m,sort_keys=True).encode()).hexdigest()
        field.require(all(isinstance(m[k],str) for k in ('day','note','uid','workspace')))
        with s.connect(space,True) as (db,made):
            field.require(m['workspace']==db.execute('SELECT uid FROM workspace_info').fetchone()[0],'项目库不一致')
            row=db.execute("SELECT local_id,revision FROM record_metadata WHERE kind='issues' AND uid=?",(m['uid'],)).fetchone()
            field.require(row and db.execute('SELECT 1 FROM issues WHERE id=?',(row[0],)).fetchone(),'问题已删除，请核对回收站')
            old=db.execute('SELECT digest FROM field_ids WHERE uid=?',(key,)).fetchone()
            if old:
                field.require(old[0]==digest,'相同反馈编号内容不同，请核对')
                return dict(duplicate=True)
            if m['version']!=row[1]:s.fail('电脑已更新此问题，手机反馈已保留，请刷新核对',409)
            app.apply_feedback(space,row[0],m['note'],m['day'],False,images,db,made)
            db.execute('INSERT INTO field_ids VALUES(?,?,?,?,?,?)',(key,'feedback',row[0],m['uid'],digest,m['day']))
            return dict(added=1)

def commit(auth,expected,kind,file,size):
    import app
    with s.maintenance_lock:
        space=scope(auth)
        if space!=expected:s.fail('同步空间已切换',409)
        file.seek(0)
        try:
            if kind=='project':
                field.require(size<64000)
                with zipfile.ZipFile(file) as z:
                    field.require(z.getinfo('manifest.json').file_size<64000)
                    m=json.loads(z.read('manifest.json'))
                key=str(uuid.UUID(m['uid']))
                data=m['data']
                obj=app.Project(**{k:data[k] for k in ('name','type','address','contact','phone','year','target')},
                    extra={'现场编号':key,'备注':str(data['note'])})
                with s.connect(space,True) as (db,_):
                    field.require(m['workspace']==db.execute('select uid from workspace_info').fetchone()[0])
                    for pid,name,extra in db.execute('select id,name,extra from projects'):
                        if json.loads(extra or '{}').get('现场编号')==key:
                            return dict(pid=pid,uid=key,name=name)
                    if db.execute('select 1 from projects where name=?',(obj.name,)).fetchone():
                        return dict(conflict=True)
                    pid=db.execute("INSERT INTO projects(id,name,type,address,contact,phone,extra) VALUES((SELECT max(coalesce((SELECT max(id) FROM projects),0),coalesce((SELECT highest FROM reserved_ids WHERE kind='projects'),0))+1),?,?,?,?,?,?)",app.values(obj)).lastrowid
                    if obj.target is not None:
                        field.require(len(obj.year)==4 and obj.year.isdigit())
                        db.execute('update projects set annual=? where id=?',(json.dumps({obj.year:obj.target}),pid))
                    return dict(pid=pid,uid=key,name=obj.name)
            if kind=='feedback':return feedback(space,file)
            return field.transfer(space,UploadFile(file=file,size=size),True,'{}','[]',app.Check,app.validate_check)
        except (ValueError,KeyError,TypeError,AttributeError,zipfile.BadZipFile,RuntimeError,OverflowError,EOFError):
            s.fail('数据包不完整，未写入')

@p.api.post('/sync/v1/upload/{kind}')
async def upload(kind:str,req:Request):
    if kind not in ('checks','feedback','project'):s.fail('未知数据类型',404)
    auth=req.headers.get('authorization','')
    space=await run_in_threadpool(scope,auth)
    size=int(req.headers.get('content-length','0'))
    if not 0<size<=MAX:s.fail('文件过大或为空',413)
    if not slots.acquire(False):s.fail('正在处理其他上传，请稍后重试',429)
    try:
        with tempfile.TemporaryFile() as f:
            count=0
            async for part in req.stream():
                count+=len(part)
                if count>size:s.fail('上传长度异常',413)
                await run_in_threadpool(f.write,part)
            field.require(count==size)
            return await run_in_threadpool(commit,auth,space,kind,f,size)
    finally:slots.release()

