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
