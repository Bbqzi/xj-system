'use strict';
function manageButton(text,key,cls='btn'){
 return '<button type="button" class="'+cls+'" data-manage="'+esc(key)+'">'+esc(text)+'</button>';
}
function managementView(title,html,handle){
 modal(title,'<div id="management">'+html+'</div>',btn('关闭','close'),null,true);
 const root=$('#management');
 root.onclick=async e=>{
  const b=e.target.closest('[data-manage]');
  if(!b||busy)return;
  busy=true;b.disabled=true;
  try{await handle(b.dataset.manage,root)}
  catch(err){toast(err.message,true)}
  finally{busy=false;b.disabled=false}
 };
 return root
}
async function vaultDialog(data){
 const d=data||await request('/manage/backups'), cfg=d.config;
 const range=(k,title,max)=>field(title,k,cfg[k],{type:'number',attrs:'min="1" max="'+max+'" required'});
 const html='<div class="hint">'+esc(spaceName())+' · 最近备份 '+esc(d.files[0]?.time||'暂无')+'<br><span style="overflow-wrap:anywhere">'+esc(d.path)+'</span></div>'+
 (d.error?'<p class="danger">'+esc(d.error)+'</p>':'')+
 '<p>'+manageButton('立即备份','backup','btn primary')+' '+manageButton('选择完整备份恢复','choose')+
 '<input type="file" accept=".zip" id="restoreFile" hidden></p>'+
 '<details><summary>自动备份 · '+(cfg.enabled?'已开启':'未开启')+'</summary>'+
 '<label class="pick"><input id="autoBackup" type="checkbox" '+(cfg.enabled?'checked':'')+'>服务运行时每天备份一次</label>'+
 '<div class="fields">'+range('days','每日保留周期（天）',365)+range('weeks','每周保留周期（周）',52)+range('months','每月保留周期（月）',36)+'</div>'+
 '<p>各周期保留最新一份，手动及恢复前备份不自动删除。服务启动约 30 秒后检查，之后每半小时检查。</p>'+manageButton('保存设置','policy')+'</details>'+
 '<h3>备份记录 · '+d.count+' 份</h3>'+d.files.map((f,i)=>'<div class="row" style="flex-wrap:wrap;margin:8px 0"><span>'+esc(f.time)+' · '+(f.name.startsWith('auto-')?'自动':f.name.startsWith('before-')?'恢复前':'手动')+' · '+(f.size/1048576).toFixed(2)+' MB</span><span><a class="btn" href="'+api()+'/manage/download?name='+encodeURIComponent(f.name)+'" download>另存</a> '+manageButton('恢复','restore:'+i)+'</span></div>').join('')+(d.count>100?'<p>显示最近 100 份，较早的可通过文件选择恢复。</p>':'');
 const root=managementView('备份与恢复',html,async(key,box)=>{
  if(key==='choose')return $('#restoreFile').click();
  if(key.startsWith('restore:'))return previewBackup(d.files[Number(key.split(':')[1])].name);
  const params={};
  if(key==='policy'){
   params.enabled=$('#autoBackup').checked;
   for(const k of ['days','weeks','months']){
    const input=$('[name='+k+']',box);
    if(!input.reportValidity())return;
    params[k]=Number(input.value)
   }
  }
  const result=await request('/manage/'+key,params);
  await vaultDialog(result);toast(key==='backup'?'完整备份已校验并保存':'自动备份设置已保存')
 });
 $('#restoreFile',root).onchange=async e=>{
  const file=e.target.files[0];if(!file||busy)return;
  busy=true;
  try{await previewBackup(file)}catch(err){toast(err.message,true)}finally{busy=false;e.target.value=''}
 }
}
async function previewBackup(source){
 const data=new FormData();data.append(typeof source==='string'?'name':'archive',source);
 const d=await request('/manage/restore',data);
 const names={projects:'项目',plans:'检查计划',visits:'检查记录',issues:'整改问题',photos:'照片'};
 modal('恢复前核对 · '+spaceName(),'<p>'+esc(source.name||source)+'</p><p class="hint">恢复会将当前空间整体回退，较新的记录不会自动合并。请停止其他窗口的编辑。系统将先备份当前数据。</p>'+
 table(['项目类别','当前','恢复后'],Object.keys(names).map(k=>'<tr><td>'+names[k]+'</td><td>'+d.before[k]+'</td><td>'+d.after[k]+'</td></tr>').join('')),
 submitBtn('恢复此备份'),async()=>{
  if(!confirm('再次确认恢复'+spaceName()+'？恢复后请刷新其他窗口。'))return;
  data.append('token',d.token);
  const result=await request('/manage/restore',data);
  return async()=>{await refresh();await vaultDialog();toast('恢复成功，恢复前备份 '+result.safety)}
 },true,()=>vaultDialog())
}
async function deviceDialog(){
 let state=await request('/manage/devices'),changing=false;
 const box=managementView('手机设备连接','',async key=>{
  const [op,id]=key.split(':');
  if(op==='start'&&!confirm('仅在可信专用局域网启用 HTTPS 配对。确认启动？'))return;
  if(op==='allow'&&!confirm('电脑和手机上的核对码完全相同，确认授权该设备？'))return;
  if(op==='grant'&&!confirm('向该设备下发'+spaceName()+'全部项目、联系人和整改记录，并允许上传检查及整改反馈？停止服务后需重新授权同步。'))return;
  if(op==='revoke'&&!confirm('撤销后此设备须重新配对，确认？'))return;
  changing=true;
  try{state=await request('/manage/devices',{op,key:op==='start'?$('#listenIP').value:id||''});render()}
  finally{changing=false}
 });
 function render(){
  const d=state;
  const selected=$('#listenIP',box)?.value;
  box.innerHTML='<div class="hint">'+esc(d.name)+' · '+(d.running?'配对服务运行中 · '+esc(d.ip)+':'+d.port:'配对服务已关闭')+
    '<br>安卓 1.2 支持无线同步。开启后在手机「我的」下载项目或上传检查，电脑刷新查看。</div>'+
    (d.running?'<p>'+manageButton('刷新配对码','issue','btn primary')+' '+manageButton('停止服务','stop')+'</p>':
      (d.addresses.length?'<p><select id="listenIP">'+d.addresses.map(ip=>'<option>'+esc(ip)+'</option>').join('')+'</select> '+manageButton('开启配对服务','start','btn primary')+'</p>':'<p>未发现本机局域网 IPv4 地址，请检查 WiFi 或网线。</p>'))+
   (d.qr?'<div style="text-align:center"><img style="width:245px;max-width:100%" alt="设备配对二维码" src="data:image/png;base64,'+d.qr+'"><h2>'+esc(d.code)+'</h2>一次有效 · 剩余 '+d.ttl+' 秒</div>':'')+
   (d.running?'<details><summary>电脑证书公钥指纹</summary><p style="overflow-wrap:anywhere">'+esc(d.pin)+'</p></details>':'')+
   d.pending.map(p=>'<section class="finding"><b>'+esc(p.name)+' · '+esc(p.ip)+'</b><h3>核对码 '+esc(p.compare)+'</h3>'+manageButton('允许连接','allow:'+p.id,'btn primary')+' '+manageButton('拒绝','deny:'+p.id)+'</section>').join('')+
   '<h3>已授权 '+d.devices.length+' 台 · 在线 '+d.devices.filter(p=>p.online).length+' 台</h3>'+
   d.devices.map(p=>'<p>'+esc(p.name)+' · '+(p.online?'在线':'离线')+' · 最近联系 '+esc(p.last)+' '+(p.sync?'同步中 · '+(p.sync==='work'?'正式空间':'示例空间')+manageButton('关闭同步','block:'+p.id):d.running?manageButton('开启同步 · '+spaceName(),'grant:'+p.id,'btn primary'):'')+manageButton('撤销授权','revoke:'+p.id)+'</p>').join('')+
   '<details><summary>连接诊断</summary>手机与电脑须处于可互访的网络。请检查 IP 是否变化、访客网络隔离、Windows 专用网络防火墙及端口 '+d.port+'。不要关闭防火墙或向公网映射。服务重启后需重新开启。</details>';
  if(selected&&d.addresses.includes(selected)&&$('#listenIP',box))$('#listenIP',box).value=selected;
 }
 render();
 async function poll(){
  if(!box.isConnected)return;
  if(!changing&&!busy&&state.running){
   try{const next=await request('/manage/devices');if(box.isConnected&&!changing&&!busy){state=next;render()}}catch(e){toast(e.message,true);return}
  }
  setTimeout(poll,3000)
 }
 setTimeout(poll,3000)
}

