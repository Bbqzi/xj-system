import shutil,os,sys
from pathlib import Path
src=Path(sys.argv[1]);out=Path("payload")
out.mkdir(exist_ok=True)
for d in ('runtime','static'):
 shutil.copytree(src/d,out/d,dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__','*.pyc','*.pyo','*.db','*.log'))
for n in ['wireless.py','management.py','vault.py','pairing.py','无线同步说明.md','备份恢复与设备连接.md','storage.py','schema_versions.py','app.py','field_transfer.py','start.py','reports.py','layout.py','data_safety.py','项目导入模板.xlsx','接口说明.md','openapi.json','素材来源.txt','使用说明.txt']:
 shutil.copyfile(src/n,out/n)
for p in [Path('desktop_host.py'),Path('wv/lib/net462/Microsoft.Web.WebView2.WinForms.dll'),Path('wv/lib/net462/Microsoft.Web.WebView2.Core.dll'),Path('wv/build/native/x64/WebView2Loader.dll')]:
 shutil.copyfile(p,out/p.name)
for f in ['LICENSE','NOTICE']:shutil.copyfile('wv/'+f+'.txt',out/('WebView2-'+f+'.txt'))
from PIL import Image
Image.open(src/'static/mobile/512.png').save('energy.ico',sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
