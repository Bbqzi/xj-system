"""Start one loopback service or validate an existing workspace. No LAN listener."""
import json,os,sys,sqlite3,time,threading,traceback,msvcrt,socket,urllib.request
from pathlib import Path
from contextlib import closing

root=Path(os.environ['ENERGY_DESK_HOME'])
root.mkdir(parents=True,exist_ok=True)
data=root/'data'
port=int(os.environ.get('INSPECT_PORT','3000'))
url=f'http://127.0.0.1:{port}'
session=root/'sessions'/sys.argv[1]
session.mkdir(parents=True,exist_ok=True)
os.environ['INSPECT_DATA']=str(data)
os.environ.pop('INSPECT_HOST',None)
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
spaces=('work','demo')

def status(value):
    f=session/'state.tmp'
    f.write_text(value,encoding='utf8')
    f.replace(session/'state')

def ids():
    result={}
    for space in spaces:
        p=data/space/'records.db'
        with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)) as db:
            result[space]=db.execute('select uid from workspace_info').fetchone()[0]
    return result

def identity():
    guard=root/'workspace.json'
    files=[(data/k/'records.db').exists() for k in spaces]
    if not any(files) and not guard.exists() and (not data.exists() or not any(data.iterdir())):
        return None
    if not all(files):raise RuntimeError('工作空间缺失，请恢复完整数据目录，已阻止创建新库。')
    value=ids()
    if guard.exists() and json.loads(guard.read_text('utf8'))!=value:
        raise RuntimeError('工作空间标识不匹配，已阻止连接。')
    if not guard.exists():
        with guard.open('x',encoding='utf8') as f:json.dump(value,f)
    return value

def verify(expected):
    if not expected:return False
    try:
        for space in spaces:
            req=urllib.request.Request(url+'/api/'+space+'/field')
            if os.getenv('INSPECT_KEY'):req.add_header('Authorization','Bearer '+os.environ['INSPECT_KEY'])
            with opener.open(req,timeout=8) as resp:
                if resp.geturl()!=req.full_url or json.load(resp)['workspace']!=expected[space]:return False
        return True
    except Exception:return False

def run():
    expected=identity()
    try:
        with socket.create_connection(('127.0.0.1',port),timeout=.6):pass
    except OSError:pass
    else:
        if not verify(expected):raise RuntimeError('本机端口已占用，无法确认工作空间。请关闭冲突程序后重新打开。')
        status('shared')
        return
    with (root/'backend.lock').open('a+b') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        import start
        cfg=root/'备份目录.txt'
        if cfg.exists() and not os.getenv('INSPECT_BACKUP'):
            backup=cfg.read_text('utf-8-sig').strip().strip('"')
            if backup:
                if not Path(backup).is_absolute():raise ValueError('请指定绝对备份路径')
                os.environ['INSPECT_BACKUP']=backup
        import uvicorn,app,storage
        if expected:
            for space in spaces:
                with storage.connect(space) as (db,_):
                    storage.schema_versions.check_version(db)
                    if not db.execute("select 1 from sqlite_master where name='schema_migrations'").fetchone():
                        raise RuntimeError('该数据目录尚未完成第二阶段迁移。请先备份并迁移。')
        server=uvicorn.Server(uvicorn.Config(app.app,host='127.0.0.1',port=port,access_log=False,timeout_keep_alive=5))
        app.STATE['server']=server
        def watch():
            while not server.started:
                if (session/'stop').exists():server.should_exit=True;return
                time.sleep(.15)
            try:
                actual=identity()
                if not actual or (expected and expected!=actual):raise RuntimeError('数据库启动校验失败')
                status('owned')
                while not (session/'stop').exists():time.sleep(.3)
            except Exception as e:status('error:'+str(e))
            finally:server.should_exit=True
        threading.Thread(target=watch,daemon=True).start()
        server.run()

if __name__=='__main__':
    try:
        with (root/'desktop.log').open('a',encoding='utf8') as log:
            sys.stdout=sys.stderr=log
            try:run()
            except BaseException as exc:
                traceback.print_exc()
                status('error:'+str(exc))
    except BaseException as e:status('error:'+str(e))

