import asyncio,os,threading,zipfile
from typing import Literal
from fastapi import APIRouter,Request,Depends,File,UploadFile,Form,HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel,Field
import vault,pairing
from storage import fail

Space=Literal['demo','work']

def local(request:Request):
    if request.client.host not in ('127.0.0.1','::1') or request.url.hostname not in ('127.0.0.1','localhost','::1'):
        fail('请在电脑本机打开管理功能',403)
    if request.headers.get('origin') not in (None,str(request.base_url).rstrip('/')):
        fail('仅允许同源管理请求',403)

router=APIRouter(prefix='/api/{space}/manage',dependencies=[Depends(local)])

async def schedule():
    while True:
        await asyncio.sleep(30)
        await asyncio.to_thread(vault.safe_schedule)
        await asyncio.sleep(1770)

class Options(BaseModel):
    enabled:bool
    days:int=Field(ge=1,le=365)
    weeks:int=Field(ge=1,le=52)
    months:int=Field(ge=1,le=36)

@router.get('/backups')
def backups(space:Space):return vault.info(space)

@router.post('/policy')
def policy(space:Space,body:Options):
    with vault.lock:vault.atomic(vault.ROOT/(space+'.json'),body.model_dump())
    return vault.info(space)

@router.post('/backup')
def backup(space:Space):
    vault.backup(space)
    return vault.info(space)

def existing(space,name):
    f=vault.folder(space)/name
    vault.check(f in vault.history(space) and not f.is_symlink() and f.resolve().parent==vault.folder(space).resolve(),'找不到指定备份')
    return f

@router.get('/download')
def download(space:Space,name:str):
    return FileResponse(existing(space,name),filename=name)

@router.post('/restore')
def restore(space:Space,archive:UploadFile|None=File(None),name:str=Form(''),token:str=Form('')):
    try:
        vault.ROOT.mkdir(parents=True,exist_ok=True)
        if archive:return vault.restore(space,archive.file,bool(token),token)
        with existing(space,name).open('rb') as f:return vault.restore(space,f,bool(token),token)
    except HTTPException:raise
    except Exception as e:fail('无法恢复，请核对完整备份、版本及磁盘空间：'+str(e)[:120])

class Device(BaseModel):
    op:Literal['start','stop','issue','allow','deny','revoke','grant','block']
    key:str=''

@router.get('/devices')
def devices(space:Space):return pairing.state()

@router.post('/devices')
def device(space:Space,body:Device):
    try:
        if body.op=='start':pairing.start(body.key)
        elif body.op=='stop':pairing.stop()
        elif body.op=='issue':pairing.issue()
        elif body.op in ('grant','block'):
            with pairing.lock:
                vault.check(pairing.running() and body.key in pairing.devices(),'请先连接设备')
                if body.op=='grant':pairing.grants[body.key]=space
                else:pairing.grants.pop(body.key,None)
        else:pairing.manage(body.op,body.key)
        return pairing.state()
    except HTTPException:raise
    except Exception as e:fail('操作失败，请检查专用网络、证书及端口占用。'+str(e)[:130])

