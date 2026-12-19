let draftSession;
function draftChanged() {
  if (draftSession?.ready) draftSession.queue();
}
function startDraft(v) {
  const form = $('#dialog'), hint = $('#draftInfo'), body = $('.body',form);
  const key = D.workspaceId + ':visit:' + v.id + ':' + v.project;
  let db, timer, dirty=false, revision=0;
  const fields = ['checked','inspector','training','duty','note'];
  const input = (name,parent=form) => $('[name='+name+']',parent);
  function warn() {
    hint.classList.add('warn');
    hint.textContent='草稿保存失败，请保持页面打开并尽快提交检查。';
  }
  function save() {
    clearTimeout(timer);
    if(!dirty || !db) return;
    try {
      const row = {batch:form.dataset.batch, raw:$('#batchText').value, clean:$('#clean').checked,items:$$('.finding').map(el=>({
        text:input('text',el).value,due:input('due',el).value,edited:input('due',el).dataset.edited,
        files:uploads[el.dataset.key].map(x=>x.file)
      }))};
      fields.forEach(k=>row[k]=input(k).value);
      const tx=db.transaction('drafts','readwrite'), rev=revision;
      tx.onabort=()=>{dirty=true;warn()};
      tx.oncomplete=()=>{if(rev===revision){
        hint.classList.remove('warn');
        hint.textContent='草稿已存到本浏览器，重新打开此项目可继续。完成后请点“保存检查”。';
      }};
      tx.objectStore('drafts').put(row,key);
      dirty=false;
    } catch {warn()}
  }
  const session=draftSession={
    ready:false, save,
    queue(){dirty=true;revision++;clearTimeout(timer);hint.textContent='正在保存本机草稿…';timer=setTimeout(save,300)},
    close(done=false){
      clearTimeout(timer);
      draftSession=null;
      if(done && db){
        try {db.transaction('drafts','readwrite').objectStore('drafts').delete(key)} catch {warn()}
      }else save();
      db?.close();
    }
  };
  body.inert=true;body.style.visibility="hidden";
  const submit=$('[type=submit]',form);
  submit.disabled=true;
  function unlock(){body.inert=false;body.style.visibility="";submit.disabled=false}
  function unavailable(){unlock();warn()}
  try {
    const req=indexedDB.open('inspection-local',1);
    req.onupgradeneeded=()=>req.result.createObjectStore('drafts');
    req.onerror=req.onblocked=unavailable;
    req.onsuccess=()=>{
      db=req.result;
      if(session!==draftSession){db.close();return}
      const read=db.transaction('drafts').objectStore('drafts').get(key);
      read.onerror=unavailable;
      read.onsuccess=()=>{
        if(session!==draftSession)return;
        const row=read.result;
        try {
          if(row){
            fields.forEach(k=>input(k).value=row[k]);
            $('#clean').checked=row.clean;
            $('#findings').innerHTML='';
            for(const item of row.items){
              finding();
              const el=$('#findings').lastElementChild, k=el.dataset.key;
              input('text',el).value=item.text;
              input('due',el).value=item.due;
              if(item.edited) input('due',el).dataset.edited='1';
              uploads[k]=item.files.map(file=>{
                const src=URL.createObjectURL(file);
                objectUrls.push(src);
                return {file,src};
              });
              previewPics(k);
            }
            toggleClean();
            $('#batchText').value=row.raw||'';
            if(row.raw) $('#batchText').closest('details').open=true;
            if(row.batch){
              form.dataset.batch='1';
              $('[type=submit]',form).textContent='确认批量导入';
              numberProblems();
            }
          }
          hint.textContent=row?'已找回上次草稿，请核对后保存检查。':'文字和照片将自动暂存到本浏览器。';
          session.ready=true;
          form.addEventListener('input',draftChanged);
          form.addEventListener('change',draftChanged);
        } catch {warn()} finally {unlock()}
      };
    };
  } catch {unavailable()}
}
window.addEventListener('pagehide',()=>draftSession?.save());
document.addEventListener('visibilitychange',()=>{if(document.hidden)draftSession?.save()});
function recycleDialog(){
  modal('回收站', '<div class="hint">按删除批次恢复。原图和备份会一直保留，占用磁盘空间。若项目和隐患分开删除，请先恢复项目。</div>'+
    (D.recycled.map(r=>'<hr><b>'+esc(r.title)+'</b><p>'+esc(r.deleted_at)+' · '+r.nphotos+' 张照片</p>'+btn('恢复这批记录','restore:'+r.id)).join('')||'<p>还没有删除记录</p>'));
}
function restoreDialog(id){
  const r=D.recycled.find(r=>r.id===Number(id));
  modal('确认恢复？','<p>'+esc(r.title)+'</p><p>将恢复同批记录及关联照片。若存在冲突，会取消整批恢复。</p>',submitBtn('确认恢复'),async()=>{
    await request('/recycle/'+id+'/restore',{});
    return async()=>{await refresh();recycleDialog();toast('已恢复这批记录')};
  },false,recycleDialog);
}

async function draftTools(){
 const db=await new Promise((ok,no)=>{
  const r=indexedDB.open('inspection-local',1);
  r.onupgradeneeded=()=>r.result.createObjectStore('drafts');
  r.onsuccess=()=>ok(r.result); r.onerror=()=>no(r.error);
 });
 const prefix=D.workspaceId+':visit:';
 const rows=await new Promise((ok,no)=>{
  const rows=[],r=db.transaction('drafts').objectStore('drafts').openCursor();
  r.onerror=()=>no(r.error);
  r.onsuccess=()=>{const c=r.result;if(!c)return ok(rows);
   if(c.key.startsWith(prefix))rows.push([c.key,c.value]);c.continue()};
 });
 db.close();
 modal('本机草稿迁移','<p>此浏览器当前空间有 '+rows.length+' 份草稿。导出含未提交的照片，请妥善保管。恢复只新增对应未完成任务的草稿，不覆盖现有草稿。</p>'+
 '<label>恢复文件 <input style="position:static;opacity:1;height:auto;width:100%" type="file" id="draftBackup" accept=".xjd"></label>',
 submitBtn('恢复草稿',rows.length?'<button type="button" class="btn" id="saveDrafts">导出全部草稿</button>':''),
 async()=>{
  const f=$('#draftBackup').files[0];
  if(!f)throw Error('请选择 .xjd 草稿文件');
  const buffer=await f.arrayBuffer(), bytes=new Uint8Array(buffer);
  const hash=async arr=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',arr))).join(',');
  if(bytes.length<36||await hash(bytes.subarray(32))!==bytes.subarray(0,32).join(','))throw Error('草稿文件损坏');
  const end=36+new DataView(buffer).getUint32(32);
  const data=JSON.parse(new TextDecoder().decode(bytes.subarray(36,end)));
  if(data.workspace!==D.workspaceId||data.version!==1)throw Error('请核对空间和文件版本');
  const pending=new Map(D.visits.filter(v=>!v.checked).map(v=>[prefix+v.id+':'+v.project,v]));
  const insert=[];let pos=end;
  for(const [key,row] of data.rows){
   for(const item of row.items){
    item.files=item.files.map(({size,name,type})=>{
     if(!Number.isSafeInteger(size)||size<1||size>20971520||pos+size>bytes.length)throw Error('草稿照片异常');
     const from=pos;pos+=size;return new File([bytes.subarray(from,pos)],name,{type});
    });
   }
   if(pending.has(key)&&!rows.some(r=>r[0]===key))insert.push([key,row]);
  }
  if(pos!==bytes.length)throw Error('文件长度异常');
  if(!insert.length)throw Error('没有可恢复的草稿，已有草稿及已完成任务已跳过');
  if(!confirm('将恢复 '+insert.length+' 份，跳过 '+(data.rows.length-insert.length)+' 份，确认继续？'))return;
  const conn=await new Promise((ok,no)=>{const r=indexedDB.open('inspection-local',1);r.onsuccess=()=>ok(r.result);r.onerror=()=>no(r.error)});
  try{await new Promise((ok,no)=>{
   const tx=conn.transaction('drafts','readwrite');
   tx.oncomplete=ok;tx.onabort=()=>no(Error('恢复失败，请核对剩余空间和已有草稿'));
   for(const [key,row] of insert)tx.objectStore('drafts').add(row,key);
  })}finally{conn.close()}
  return ()=>toast('已恢复 '+insert.length+' 份草稿');
 });
 if(rows.length)$('#saveDrafts').onclick=async()=>{
  try{
   if(!crypto.subtle)throw Error('请在电脑本机浏览器操作');
   const parts=[];
   const header=new TextEncoder().encode(JSON.stringify({workspace:D.workspaceId,version:1,rows},(key,v)=>{
    if(!(v instanceof Blob))return v;
    parts.push(v);return {size:v.size,name:v.name||'photo.jpg',type:v.type};
   }));
   const len=new DataView(new ArrayBuffer(4));len.setUint32(0,header.length);
   const body=new Blob([len,header,...parts]);
   const sha=await crypto.subtle.digest('SHA-256',await body.arrayBuffer());
   const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([sha,body]));
   a.download='检查草稿_'+space+'_'+D.today+'.xjd';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),60000);
  }catch(e){toast('导出失败：'+e.message,true)}
 };
}


