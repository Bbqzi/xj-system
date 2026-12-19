"""Offline field packages. Never extract uploaded paths onto disk."""
import hashlib
import json
import zipfile
import zlib
from collections import defaultdict
from datetime import datetime
from io import BytesIO
from uuid import UUID

from fastapi import HTTPException, UploadFile
from storage import connect, fail, load_image, log, record, snapshot, stamp, write_photo


def catalog(space):
    with connect(space) as (db, _):
        state = snapshot(db)
        counted = [row[0] for row in db.execute(
            "SELECT uid FROM field_ids JOIN visits ON local_id=visits.id WHERE kind='visits' AND checked IS NOT NULL")]
        receipts = {row[0]:row[1] for row in db.execute(
            "SELECT uid,submitted FROM field_ids JOIN visits ON local_id=visits.id WHERE kind='visits' AND checked IS NOT NULL "
            "AND NOT EXISTS (SELECT 1 FROM field_ids child WHERE child.owner=field_ids.uid AND "
            "((child.kind='issues' AND NOT EXISTS (SELECT 1 FROM issues WHERE id=child.local_id)) OR "
            "(child.kind='photos' AND NOT EXISTS (SELECT 1 FROM photos WHERE id=child.local_id))))")}
        projects = [{k:p[k] for k in ('id','name','type','address','contact','phone','annual','completed')}
                    for p in state['projects']]
        return dict(version=1, space=space, workspace=state['workspaceId'], updated=stamp(),
                    projects=projects, received=list(receipts), receipts=receipts, counted=counted)


def require(condition, message='压缩包数据或关联不完整'):
    if not condition:
        fail(message)


def parse_package(manifest, projects, visits, issues, workspace, read_image, filenames):
    m=manifest
    require(m['version']==1,'不支持的数据包版本')
    require(m.get('workspace')==workspace or (not m.get('workspace') and projects and all(p['id']<0 and p.get('mobile') for p in projects)),'项目库不同，请切换到原空间后导入，不能按名称合并')
    names={p['id']:p['name'] for p in projects}
    require(len(names)==len(projects) and all(type(k) is int and isinstance(v,str) for k,v in names.items()))
    photos=m['attachments']
    require(visits and (len(visits),len(issues),len(photos))==(m['visits'],m['issues'],m['photos']))
    seen=set()
    for item in visits+issues+photos:
        uid=item['id']
        require(str(UUID(uid))==uid and uid not in seen,'记录 ID 重复或无效')
        seen.add(uid)
    byvisit=defaultdict(list)
    attachments={a['id']:a for a in photos}
    require(set(filenames)=={'manifest.json','projects.json','issues.json','inspections.json'}|
            {'attachments/'+key for key in attachments})
    visit_ids={v['id'] for v in visits}
    for i in issues:
        require(i['visit'] in visit_ids and isinstance(i['photos'],list) and len(i['photos'])<=4)
        byvisit[i['visit']].append(i)
        for key in i['photos']:
            a=attachments.pop(key)
            require(a['issue']==i['id'])
            buf=read_image('attachments/'+key)
            require(hashlib.sha256(buf).hexdigest()==a['sha256'],'照片内容校验失败')
            load_image(UploadFile(file=BytesIO(buf)))
    require(not attachments)
    return visits,byvisit,names,{a['id']:a for a in photos}


def parse(z, workspace):
    entries = z.infolist()
    require(len(entries) <= 10004 and len(entries)==len(set(z.namelist())), '文件数量异常或重名')
    require(sum(i.file_size for i in entries)<=210*1024**2,'数据包过大，请分次导出')
    require(all(i.file_size<=(20 if i.filename.startswith('attachments/') else 10)*1024**2 for i in entries))
    def data(name):
        return json.loads(z.read(name+'.json'))
    m=data('manifest')
    return parse_package(m,data('projects'),data('inspections'),data('issues'),workspace,z.read,z.namelist())


def transfer(space,file,commit,mapping,skip,check_model,validate):
    try:
        require(not file.size or file.size<=215*1024**2,'文件过大，请分次导出')
        targets,excluded=json.loads(mapping),set(json.loads(skip))
        with zipfile.ZipFile(file.file) as z, connect(space,commit) as (db,made):
            workspace=db.execute('SELECT uid FROM workspace_info').fetchone()[0]
            visits,groups,names,photos=parse(z,workspace)
            import app
            mobile={p['id']:p for p in json.loads(z.read('projects.json')) if p['id']<0 and p.get('mobile')}
            new=set()
            conflicts=set()
            for temp,p in mobile.items():
                rows=[v for v in visits if v['project']==temp]
                if not rows:continue
                key=str(UUID(p['mobile']))
                existing=next((pid for pid,extra in db.execute('select id,extra from projects') if json.loads(extra or '{}').get('现场编号')==key),None)
                if existing is None:
                    obj=app.Project(**{k:p[k] for k in ('name','type','address','contact','phone','target','year')},extra={'现场编号':key,'备注':str(p['note'])})
                    vals=app.values(obj)
                    if db.execute('select 1 from projects where name=?',(obj.name,)).fetchone():
                        conflicts.update(v['id'] for v in rows)
                        require(not commit or all(v['id'] in excluded for v in rows),'同名项目未合并，请改名后重试')
                        continue
                    new.update(v['id'] for v in rows)
                    if not commit or all(v['id'] in excluded for v in rows):continue
                    existing=db.execute("INSERT INTO projects(id,name,type,address,contact,phone,extra) VALUES((SELECT max(coalesce((SELECT max(id) FROM projects),0),coalesce((SELECT highest FROM reserved_ids WHERE kind='projects'),0))+1),?,?,?,?,?,?)",vals).lastrowid
                    if obj.target is not None:
                        require(len(obj.year)==4 and obj.year.isdigit())
                        db.execute('update projects set annual=? where id=?',(json.dumps({obj.year:obj.target}),existing))
                names[existing]=p['name']
                for v in rows:v['project']=existing
            result=apply_package(space,db,made,commit,targets,excluded,check_model,validate,
                                 visits,groups,names,photos,z.read,new)
            for row in result['rows']:
                if row['id'] in conflicts:row['status']='同名项目，未合并'
                if row['id'] in new:row['name']='本次数据包含手机端新增项目。'+row['name']
            return result
    except (zlib.error,KeyError,ValueError,TypeError,AttributeError,zipfile.BadZipFile,RuntimeError,OverflowError,EOFError):
        fail('数据包损坏、格式不符合或引用缺失，整批未导入')




def apply_package(space,db,made,commit,targets,excluded,check_model,validate,
                  visits,groups,names,photos,read_image,new=()):
    """Shared transactional importer for validated v1 packages."""
    result=dict(rows=[],added=0,issues=0,photos=0,duplicates=0,skipped=0)
    for v in visits:
        uid=v['id']
        require(type(v['project']) is int and v['project'] in names)
        datetime.fromisoformat(v['submitted'])
        items=groups[uid]
        images=[photos[k] for i in items for k in i['photos']]
        digest=hashlib.sha256(json.dumps([v,items,images],sort_keys=True).encode()).hexdigest()
        old=db.execute('SELECT * FROM field_ids WHERE uid=?',(uid,)).fetchone()
        pid=v['project']
        project=db.execute('SELECT * FROM projects WHERE id=?',(pid,)).fetchone()
        if not commit and uid in new:project={'name':names[pid]}
        if not project and uid in targets:
            pid=int(targets[uid])
            project=record(db,'projects',pid)
        status='可导入'
        if old:
            if old['digest']!=digest:
                status='冲突：同一 ID 内容不同，保留电脑原件'
            elif not db.execute('SELECT id FROM visits WHERE id=?',(old['local_id'],)).fetchone():
                status='冲突：已移入回收站，请在电脑恢复'
            else:
                status='重复'
                result['duplicates']+=1
        elif not project:
            status='项目缺失'
        elif any(db.execute('SELECT 1 FROM field_ids WHERE uid=?',(i['id'],)).fetchone() for i in items+images):
            status='冲突：问题或照片 ID 已使用'
        if status=='可导入':
            try:
                c=check_model(checked=v['checked'],inspector=v['inspector'],training=v['training'],
                    duty=v['duty'],note=v['note'],no_issues=not items,
                    issues=[dict(text=i['text'],due=i['due'],count=len(i['photos'])) for i in items])
                validate(c,len(images))
            except HTTPException as e:
                status='校验失败：'+str(e.detail)
            except ValueError:
                status='校验失败：请核对检查人及问题长度'
        result['rows'].append(dict(id=uid,name=names[v['project']],target=project['name'] if project else '',
            day=v['checked'],inspector=v['inspector'],issues=len(items),photos=len(images),status=status))
        if not commit or status=='重复':
            continue
        if uid in excluded:
            result['skipped']+=1
            continue
        require(status=='可导入',status+'，请重新预览')
        def remember(key,kind,local):
            db.execute('INSERT INTO field_ids VALUES(?,?,?,?,?,?)',
                       (key,kind,local,uid,digest,v['submitted']))
        plan=db.execute("""INSERT INTO plans(id,title,date,inspector,note)
            VALUES((SELECT max(coalesce((SELECT max(id) FROM plans),0),
            coalesce((SELECT highest FROM reserved_ids WHERE kind='plans'),0))+1),?,?,?,?)""",
            ('手机检查 · '+project['name'][:120],c.checked,c.inspector,'现场独立检查')).lastrowid
        vid=db.execute("""INSERT INTO visits(plan,project,checked,inspector,training,duty,note,position)
            VALUES(?,?,?,?,?,?,?,1)""",(plan,pid,c.checked,c.inspector,c.training,c.duty,c.note)).lastrowid
        remember(uid,'visits',vid)
        for i,f in zip(items,c.issues):
            iid=db.execute("""INSERT INTO issues(id,visit,text,due)
                VALUES((SELECT max(coalesce((SELECT max(id) FROM issues),0),
                coalesce((SELECT highest FROM reserved_ids WHERE kind='issues'),0))+1),?,?,?)""",
                (vid,f.text,f.due)).lastrowid
            remember(i['id'],'issues',iid)
            log(db,iid,'登记隐患',f.text)
            for key in i['photos']:
                buf,suffix=load_image(UploadFile(file=BytesIO(read_image('attachments/'+key))))
                photo_id=write_photo(db,space,made,project,iid,'整改前',c.checked,0,buf,suffix)
                remember(key,'photos',photo_id)
        result['added']+=1
        result['issues']+=len(items)
        result['photos']+=len(images)
    return result
