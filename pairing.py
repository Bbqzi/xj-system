"""Independent HTTPS pairing listener. No routes to the management application."""
import base64,ctypes,hashlib,ipaddress,json,secrets,socket,ssl,threading,time,uuid
from datetime import datetime,timedelta,timezone
from io import BytesIO
import uvicorn,segno
from fastapi import FastAPI,Header,HTTPException,Request
from pydantic import BaseModel,Field
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization as ser
from cryptography.hazmat.primitives.asymmetric import ec
import vault
import storage as s

DIR=vault.ROOT/'pairing'
PORT=38443
NAME=socket.gethostname()
lock=threading.RLock()
api=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
server=worker=None
host=fingerprint=''
ticket={}
pending={}
online={}
grants={}
networks=[ipaddress.ip_network(x) for x in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')]

def allowed(ip):
    return any(ipaddress.ip_address(ip) in n for n in networks)

def addresses():
    import subprocess,re,os
    try:
        raw=subprocess.check_output([os.path.join(os.environ['SystemRoot'],'System32','ipconfig.exe')],creationflags=subprocess.CREATE_NO_WINDOW,timeout=4)
        return sorted({ip.decode() for ip in re.findall(rb'IPv4[^\r\n:]*:\s*([0-9.]+)',raw) if allowed(ip.decode())})
    except Exception:
        return sorted({a[4][0] for a in socket.getaddrinfo(NAME,None,socket.AF_INET) if allowed(a[4][0])})

class Blob(ctypes.Structure):
    _fields_=[('size',ctypes.c_uint32),('ptr',ctypes.c_void_p)]

def protect(data,encode):
    buf=ctypes.create_string_buffer(data)
    src=Blob(len(data),ctypes.addressof(buf))
    dst=Blob()
    func=ctypes.windll.crypt32.CryptProtectData if encode else ctypes.windll.crypt32.CryptUnprotectData
    if not func(ctypes.byref(src),None,None,None,None,1,ctypes.byref(dst)):
        raise RuntimeError('无法使用当前 Windows 账户保护或读取证书密钥')
    try:return ctypes.string_at(dst.ptr,dst.size)
    finally:ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(dst.ptr))

def certificate():
    DIR.mkdir(exist_ok=True,parents=True)
    file=DIR/'identity.json'
    if not file.exists():
        key=ec.generate_private_key(ec.SECP256R1())
        name=x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME,'EnergyDesk LAN')])
        now=datetime.now(timezone.utc)
        cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=10))
          .not_valid_after(now+timedelta(days=1825))
          .add_extension(x509.SubjectAlternativeName([x509.DNSName('energydesk.local')]),False)
          .sign(key,hashes.SHA256()))
        password=secrets.token_hex(32).encode()
        vault.atomic(file,dict(password=base64.b64encode(protect(password,True)).decode(),
          pem=(key.private_bytes(ser.Encoding.PEM,ser.PrivateFormat.PKCS8,ser.BestAvailableEncryption(password))+
          cert.public_bytes(ser.Encoding.PEM)).decode()))
    obj=json.loads(file.read_text('utf8'))
    pem=DIR/'server.pem'
    pem.write_bytes(obj['pem'].encode())
    cert=x509.load_pem_x509_certificate(pem.read_bytes())
    vault.check(cert.not_valid_after_utc>datetime.now(timezone.utc),'配对证书已过期')
    spki=cert.public_key().public_bytes(ser.Encoding.DER,ser.PublicFormat.SubjectPublicKeyInfo)
    return str(pem),protect(base64.b64decode(obj['password']),False).decode(),hashlib.sha256(spki).hexdigest()

def devices():
    path=DIR/'devices.json'
    return json.loads(path.read_text('utf8')) if path.exists() else {}

def running():return bool(worker and worker.is_alive() and server.started)

def start(ip):
    global server,worker,host,fingerprint
    with lock:
        vault.check(ip in addresses(),'请选择本机专用网络 IPv4 地址')
        vault.check(not running(),'服务已启动')
        pem,password,fingerprint=certificate()
        sock=socket.socket()
        try:
            sock.bind((ip,PORT))
            config=uvicorn.Config(api,host=ip,port=PORT,ssl_certfile=pem,ssl_keyfile=pem,
                ssl_keyfile_password=password,access_log=False,log_config=None,log_level='warning',
                proxy_headers=False,limit_concurrency=30,timeout_keep_alive=4)
            config.load()
            config.ssl.minimum_version=ssl.TLSVersion.TLSv1_2
            server=uvicorn.Server(config)
            host=ip
            worker=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True)
            worker.start()
            for _ in range(100):
                if running():return
                time.sleep(.03)
            server.should_exit=True
            raise RuntimeError('同步服务启动失败')
        except Exception:
            sock.close()
            raise

def stop():
    global host
    with lock:
        if server:server.should_exit=True
        ticket.clear();pending.clear();online.clear();grants.clear();host=''
    if worker and worker.is_alive():worker.join(4)

def expire():
    if ticket.get('until',0)<=time.time():ticket.clear()
    for k in list(pending):
        if pending[k]['until']<=time.time():pending.pop(k)

def issue():
    with lock:
        vault.check(running(),'请先开启服务')
        ticket.clear()
        ticket.update(secret=secrets.token_urlsafe(32),code=f'{secrets.randbelow(1000000):06d}',tries=5,until=int(time.time())+120)

def manage(op,key):
    with lock:
        expire()
        ds=devices()
        if op in ('allow','deny'):
            vault.check(key in pending,'申请已过期')
            item=pending.pop(key)
            if op=='allow':
                ds[key]={k:item[k] for k in ('name','digest','ip')}
                ds[key].update(paired=s.stamp(),id=key)
        elif op=='revoke':
            grants.pop(key,None);ds.pop(key,None);online.pop(key,None)
        else:s.fail('操作无效')
        vault.atomic(DIR/'devices.json',ds)

def state():
    with lock:
        expire()
        result=dict(name=NAME,addresses=addresses(),port=PORT,ip=host,running=running(),pin=fingerprint,
          pending=[{a:v[a] for a in ('id','name','ip','compare')} for v in pending.values()],
          devices=[dict(sync=grants.get(k),id=k,name=v['name'],paired=v['paired'],last=v.get('last','尚未连接'),
                    online=time.time()-online.get(k,0)<60) for k,v in devices().items()])
        if ticket and running():
            doc=dict(protocol=1,endpoint=f'https://{host}:{PORT}',name=NAME,pin=fingerprint,
                secret=ticket['secret'],expires=ticket['until'])
            buf=BytesIO()
            segno.make(json.dumps(doc,separators=(',',':')),micro=False).save(buf,kind='png',scale=5)
            result.update(qr=base64.b64encode(buf.getvalue()).decode(),code=ticket['code'],ttl=int(ticket['until']-time.time()))
        return result

@api.middleware('http')
async def guard(req:Request,call_next):
    from fastapi.responses import Response
    if not host or not allowed(req.client.host):return Response(status_code=403)
    if req.method=='POST' and (not req.headers.get('content-length','').isdigit() or int(req.headers['content-length'])>(215*1024**2 if req.url.path.startswith("/sync/v1/upload/") else 2048)):return Response(status_code=413)
    resp=await call_next(req)
    resp.headers['Cache-Control']='no-store'
    return resp

@api.get('/sync/v1/health')
def health():return {'version':1,'name':NAME,'pin':fingerprint}

class Pair(BaseModel):
    name:str=Field(min_length=1,max_length=64)
    proof:str=Field(min_length=1,max_length=100,pattern='^[a-zA-Z0-9_-]+$')

@api.post('/sync/v1/pair')
def pair(req:Request,body:Pair):
    with lock:
        expire()
        if not ticket:raise HTTPException(410,'请电脑端刷新二维码')
        if not any(secrets.compare_digest(body.proof,ticket[k]) for k in ('code','secret')):
            ticket['tries']-=1
            if not ticket['tries']:ticket.clear()
            raise HTTPException(403,'配对信息无效')
        ticket.clear()
        uid=uuid.uuid4().hex
        token=secrets.token_urlsafe(32)
        compare=secrets.token_hex(4).upper()
        pending[uid]=dict(id=uid,name=body.name,ip=req.client.host,compare=compare,
            digest=hashlib.sha256(token.encode()).hexdigest(),until=time.time()+120)
        return dict(id=uid,token=token,compare=compare,status='pending')

@api.get('/sync/v1/session')
def session(authorization:str=Header(default='')):
    with lock:
        expire()
        if not authorization.startswith('Bearer '):raise HTTPException(401)
        digest=hashlib.sha256(authorization[7:].encode()).hexdigest()
        ds=devices()
        for table,status in ((ds,'connected'),(pending,'pending')):
            for key,v in table.items():
                if secrets.compare_digest(v['digest'],digest):
                    if status=='connected':
                        if time.time()-online.get(key,0)>30:
                            v['last']=s.stamp()
                            vault.atomic(DIR/'devices.json',ds)
                        online[key]=time.time()
                    return dict(status=status,id=key,name=NAME)
        raise HTTPException(401,'未授权或已撤销')

