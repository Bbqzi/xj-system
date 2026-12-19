'use strict';
const $ = (s, root = document) => root.querySelector(s),
  $$ = (s, root = document) => [...root.querySelectorAll(s)];
const esc = (v) =>
  String(v ?? '').replace(
    /[&<>"']/g,
    (s) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[s],
  );
const icon = (id, size = 18) =>
  `<svg class="icon" width="${size}" height="${size}" aria-hidden="true"><use href="/static/icons.svg#${id}"/></svg>`;
const btn = (label, act, ico = '', cls = 'btn', attrs = '') =>
  `<button type="button" class="${cls}" data-act="${act}" ${attrs}>${ico ? icon(ico) : ''}${label}</button>`;
const link = (label, act, ico = '') => btn(label, act, ico, 'link');
const viewall = (target) => link('查看全部' + icon('chevron-right', 16), target);
const options = (vals, sel = '') =>
  vals.map((v) => `<option ${v === sel ? 'selected' : ''}>${esc(v)}</option>`).join('');
const empty = (title) => `<div class="empty">${icon('inbox', 35)}${title}</div>`;
const presets = ['光伏', '热泵'];
let kinds = [...presets];
function annualInfo(p, year = D.today.slice(0,4)) {
  const target = p.annual?.[year], done = p.completed?.[year] || 0;
  return year + ' 年 · 计划 ' + (target == null ? '未设置' : target+' 次') +
    ' · 已完成 ' + done + ' 次 · 剩余检查项目数量 ' + (target == null ? '—' : (target-done) + ' 项') +
    (target ? ' · 完成率 ' + Math.round(done / target * 100) + '%' : '');
}
const targetField = (year,value) => field('本年度计划次数','target',value,{
  type:'number', required:value != null, attrs:'min="0" step="1" max="2147483647"'
});
function batchAnnual(){
  const ids = [...selected], year = D.today.slice(0,4);
  modal('批量设置检查次数', '<p>已选 '+ids.length+' 个项目（含筛选外所选项目）</p>'+targetField(year,''),
    submitBtn('下一步'), async (_,data)=>{
      const target = Number(data.target);
      if(!confirm('确认将所选 '+ids.length+' 个项目的 '+year+' 年计划全部设为 '+target+' 次？')) return;
      const result = await request('/annual',{ids,year,target});
      return async ()=>{ selected.clear(); await refresh(); toast('已更新 '+result.count+' 个项目'); };
    });
}

const nav = [
  ['home', '工作台', 'layout-dashboard'],
  ['projects', '项目台账', 'folders'],
  ['plans', '检查计划', 'calendar-days'],
  ['issues', '整改跟踪', 'clipboard-check'],
  ['photos', '照片档案', 'images'],
  ['reports', '统计报表', 'chart-column'],
];
const colors = {
  已整改: 'green',
  待整改: 'orange',
  待复核: 'blue',
  已逾期: 'red',
  已完成: 'green',
  进行中: 'blue',
  待开始: 'gray',
  已检查: 'green',
  待检查: 'blue',
  无隐患: 'green',
  未检查: 'gray',
};
const badge = (s) => `<span class="badge ${colors[s] || 'gray'}">${esc(s)}</span>`;
const formValues = (form) => Object.fromEntries(new FormData(form));
const spaceName = () => (space === 'demo' ? '示例空间' : '正式空间');
const currentPage = () => nav.find((x) => x[0] === location.hash.slice(1))?.[0] || 'home';
let space = localStorage.inspectSpace === 'demo' ? 'demo' : 'work',
  D,
  P,
  V,
  L,
  I,
  modalBack = null,
  timer,
  busy = false,
  selected = new Set(),
  page = 1,
  pageSize = Math.max(10, +localStorage.inspectPageSize || 50),
  pageInfo = { n: 1 },
  filters = {},
  objectUrls = [],
  uploads = {},
  picked = new Set(),
  pickedOrder = [],
  requiredProjects = new Set(),
  requiredOrder = [],
  planChosen = new Set(),
  activeUploader = null,
  beforeEdit = null,
  imported = [],
  lastImport = null,
  filteredProjects = [];
const OFFLINE_MSG =
  '无法连接新能源检查工作台服务。请双击程序文件夹里的「启动新能源检查工作台.bat」重新启动服务，然后再试一次。';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const api = () => '/api/' + space;
const url = (fid, thumb = false) => api() + '/photos/' + fid + (thumb ? '?thumb=true' : '');
const currDate = () => new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date());
const plusDays = (d, n) => new Date(Date.parse(d) + n * 86400000).toISOString().slice(0, 10);
const isOpen = (i) => ['已逾期', '待整改'].includes(i.status);
const soon = (i) => i.status === '待整改' && i.due <= plusDays(D.today, 3);
const byID = (items) => Object.fromEntries(items.map((i) => [i.id, i]));
const rate = (n, d, prec = 1) => (d ? ((n / d) * 100).toFixed(prec) + '%' : '—');
const includes = (s, q) =>
  String(s ?? '')
    .toLowerCase()
    .includes((q || '').trim().toLowerCase());
const sum = (a, f) => a.filter(f).length;
const fmt = (d) => d.replace(/-/g, '-');
function toast(s, bad = false) {
  const t = $('#toast');
  t.textContent = s;
  t.className = bad ? 'show error' : 'show';
  clearTimeout(timer);
  timer = setTimeout(() => (t.className = ''), bad ? 9000 : 3500);
}
let reconnectTimer, recovering = false, refreshSequence = 0;
function disconnected() {
  const bar = $('#connection');
  bar.hidden=false;
  bar.textContent = '连接中断，正在重连。请保留当前页面，确认电脑上的新能源检查工作台已启动。';
  if (!reconnectTimer) reconnectTimer=setInterval(recover, 4500);
}
async function recover() {
  if (recovering || busy || document.hidden || !reconnectTimer) return;
  recovering=true;
  try {
    if (!(await reachable())) return;
    await refresh();
    clearInterval(reconnectTimer);reconnectTimer=null;
    $('#connection').hidden=true;
    toast($('#dialog')?'连接已恢复，表单仍保留。请核对保存结果后再提交。':'连接已恢复，列表已更新');
  } catch {} finally {recovering=false}
}
window.addEventListener('online',recover);
document.addEventListener('visibilitychange',recover);
async function reachable() {
  try {
    const r = await fetch('/ping', { cache: 'no-store', signal:AbortSignal.timeout(4000) });
    return r.ok && (await r.json()).ok===true;
  } catch {
    return false;
  }
}
async function request(path, body, method, download = false) {
  const multipart = body instanceof FormData;
  const target = path === '/login' || path.startsWith('/api/') ? path : api() + path;
  const init = {
    method: method || (body ? 'POST' : 'GET'),
    headers: { 'X-Inspect': '1', ...(body && !multipart ? { 'Content-Type': 'application/json' } : {}) },
    body: multipart ? body : JSON.stringify(body),
  };
  const reads = init.method === 'GET';
  let r;
  for (let attempt = 0; ; attempt++) {
    try {
      r = await fetch(target, {...init,signal:AbortSignal.timeout(path.startsWith('/manage/') ? 1800000 : download || multipart ? 300000 : 30000)});
      if (reads && [502,503,504].includes(r.status) && attempt<2) {await sleep(600);continue}
      break;
    } catch {
      // 只读请求自动重试；写操作不盲目重发，避免重复登记，改为提示用户核对后再提交。
      if (reads && attempt < 2) {
        await sleep(400 * (attempt + 1));
        continue;
      }
      disconnected();
      throw Error(reads ? '暂时无法读取数据，正在重新连接。' : '未收到保存结果。请保留表单，恢复后先核对记录，避免重复提交。');
    }
  }
  if (!r.ok) {
    let detail = '';
    try {
      detail = (await r.json()).detail;
    } catch {
      /* 非 JSON 响应，例如代理或服务异常 */
    }
    if (r.status === 401 && path !== '/login') {
      if ($('#dialog')) {
        const existing=$('#reauth');
        if(!existing){
          const overlay=document.createElement('div');
          overlay.id='reauth'; overlay.className='veil'; overlay.style.zIndex=95;
          overlay.innerHTML='<form class="panel" style="padding:24px"><h2>连接已恢复，请重新登录</h2><p>输入当前访问密钥，已填写的内容会保留。</p><input name="key" type="password" required><button class="btn primary" style="margin-top:14px">继续</button></form>';
          document.body.append(overlay);
          $('form',overlay).onsubmit=async e=>{
            e.preventDefault();
            try{await request('/login',new FormData(e.target)); overlay.remove(); toast('已重新登录，请检查表单后再提交。')}
            catch(err){toast(err.message,true)}
          };
        }
      }else login();
    }
    throw Error(detail || '操作未成功（状态码 ' + r.status + '），请稍后重试');
  }
  if (download) {
    let blob;
    try {
      blob = await r.blob();
    } catch {
      throw Error('下载中断，请确认新能源检查工作台服务仍在运行（必要时双击「启动新能源检查工作台.bat」），然后重试');
    }
    const name = decodeURIComponent(r.headers.get('Content-Disposition')?.split("''")[1] || '巡检导出');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 30000);
    return;
  }
  try {
    return await r.json();
  } catch {
    throw Error('服务返回的内容不完整，请刷新页面后重试');
  }
}
async function saveFile(type, args = {}) {
  const params = new URLSearchParams(Object.entries(args).filter((e) => e[1]));
  if (type === 'zip' || type === 'backup') {
    if (!(await reachable())) throw Error(OFFLINE_MSG);
    const a = document.createElement('a');
    a.href = api() + '/export/' + type + '?' + params;
    a.download = '';
    a.click();
    toast('正在准备备份，请查看浏览器下载记录');
    return;
  }
  toast('正在生成文件…');
  await request('/export/' + type + '?' + params, undefined, 'GET', true);
  toast('文件已生成，请查看浏览器下载记录');
}
let lastLedger='',ledgerPending=false;
function ledgerVisible(){
 return D&&!document.hidden&&!busy&&!reconnectTimer&&!document.querySelector('#dialog')&&
 ['projects','home'].includes(currentPage())&&!document.activeElement?.matches('input,textarea,select,[contenteditable=true]');
}
async function pollLedger(){
 if(ledgerPending||!ledgerVisible())return;
 ledgerPending=true;
 try{await refresh(space,true)}catch(e){console.warn('台账更新暂时不可用')}finally{ledgerPending=false}
}
setInterval(pollLedger,5000);
window.addEventListener('focus',pollLedger);
document.addEventListener('visibilitychange',pollLedger);
async function refresh(targetSpace=space,background=false) {
  const seq=background?refreshSequence:++refreshSequence;
  const d = await request('/api/'+targetSpace+'/state');
  if(seq!==refreshSequence)return;
  if(!Array.isArray(d.projects))throw Error('服务返回异常，请检查启动版本');
  const fingerprint=JSON.stringify([targetSpace,d.today,d.projects,d.visits,d.issues,d.plans,d.photos,d.events]);
  if(background&&(!ledgerVisible()||space!==targetSpace||lastLedger===fingerprint))return;
  lastLedger=fingerprint;
  if(space!==targetSpace){
    space=targetSpace;
    localStorage.inspectSpace=space;
    filters={}; page=1;
    history.pushState({}, '', '#home');
    selected.clear(); planChosen.clear(); lastImport=null;
  }
  D = d;
  kinds = [...new Set([...presets,...D.projects.map(p=>p.type)])];
  P = byID(D.projects);
  selected=new Set([...selected].filter(id=>P[id]));
  V = byID(D.visits);
  L = byID(D.plans);
  I = byID(D.issues);
  planChosen = new Set([...planChosen].filter((id) => L[id]));
  for (let p of D.projects) {
    p.visits = [];
    p.issues = [];
    p.photos = [];
  }
  for (let l of D.plans) {
    l.visits = [];
    l.issues = [];
  }
  for (let v of D.visits) {
    v.issues = [];
    P[v.project].visits.push(v);
    L[v.plan].visits.push(v);
  }
  for (let i of D.issues) {
    const v = V[i.visit];
    i.project = v.project;
    i.plan = v.plan;
    i.photos = [];
    i.events = [];
    v.issues.push(i);
    P[v.project].issues.push(i);
    L[v.plan].issues.push(i);
  }
  for (let p of D.photos) {
    I[p.issue].photos.push(p);
    P[p.project].photos.push(p);
  }
  for (let e of D.events) I[e.issue].events.push(e);
  for (let l of D.plans) {
    l.done = sum(l.visits, (v) => v.checked);
    l.total = l.visits.length;
    l.status = l.total && l.done === l.total ? '已完成' : l.done || l.date <= D.today ? '进行中' : '待开始';
  }
  // 检查计划统一按计划检查日期升序排列：时间早的在上、晚的在下；同一天先建立的在前。
  D.plans.sort((a, b) => a.date.localeCompare(b.date) || a.id - b.id);
  const pending = ['已逾期', '待复核', '待整改', '已整改'];
  D.issues.sort(
    (a, b) => pending.indexOf(a.status) - pending.indexOf(b.status) || a.due.localeCompare(b.due),
  );
  D.photos.reverse();
  render();
}
function render() {
  const tab = currentPage();
  document.title = nav.find((n) => n[0] === tab)[1] + ' - 新能源检查工作台';
  $('#top').innerHTML =
    `<div class="bar"><a href="#home" class="brand"><img src="/static/logo.svg" alt="">新能源检查工作台</a>
 <nav>${nav.map(([k, name, ico]) => `<a href="#${k}" class="${tab === k ? 'active' : ''}">${icon(ico, 18)}${name}</a>`).join('')}</nav>
 <div class="tools">${btn(D.issues.some((i) => soon(i) || i.status === '已逾期' || i.status === '待复核') ? '<i></i>' : '', 'notifications', 'bell', 'iconBtn bell', 'aria-label="到期提醒"')}
 <span class="divider"></span>${btn(`<span class="avatar">${icon('user-round', 19)}</span><span>${spaceName()}</span>${icon('chevron-down', 15)}`, 'account', '', 'account')}</div></div>`;
  ({ home, projects, plans, issues, photos, reports })[tab]();
}
function go(tab, f = {}) {
  closeModal();
  filters = f;
  page = 1;
  selected.clear();
  planChosen.clear();
  history.pushState({}, '', '#' + tab);
  render();
  scrollTo(0, 0);
}
window.addEventListener('hashchange', () => {
  if (!D) return;
  planChosen.clear();
  filters = {};
  page = 1;
  selected.clear();
  closeModal();
  render();
  scrollTo(0, 0);
});
function heading(name, detail, actions) {
  return `<div class="heading"><div><h1>${name}</h1>${detail ? `<span class="headDetail">${detail}</span>` : ''}</div><div class="actions">${actions}</div></div>`;
}
const createPlan = () => btn('新建计划', 'newplan', 'plus', 'btn primary');
const exportBtn = () => btn('导出报表' + icon('chevron-down', 15), 'export', 'download');
function statsFor(items) {
  let count = {},
    groups = new Map();
  for (let s of ['已整改', '待整改', '待复核', '已逾期']) count[s] = 0;
  for (let i of items) {
    count[i.status]++;
    groups.set(i.project, (groups.get(i.project) ?? true) && i.status === '已整改');
  }
  return { ...count, total: items.length, done: [...groups.values()].filter(Boolean).length };
}
function workGuide() {
  const links=space==='demo'?btn('切换到正式空间','space:work','chevron-right','btn primary'):btn('查看示例','space:demo','','link');
  const next=D.plans.find(l=>l.done<l.total && l.date<=D.today);
  const pending=next?.visits.find(v=>!v.checked);
  const late=sum(D.issues,i=>i.status==='已逾期'), review=sum(D.issues,i=>i.status==='待复核');
  if(!D.projects.length)return `<section class="welcome panel">
  <div class="row"><h2>先把项目加进来</h2>${links}</div>
  <p>已有 Excel 台账？直接导入即可。项目名称相同的记录会自动跳过。</p>
  <div class="flowActions">${btn('导入项目台账','import','upload','btn primary')}${btn('手动添加一个项目','newproj','plus')}${link('下载空白模板','template')}</div>
  <div class="steps">${[['选项目','在台账里勾选要检查的项目'],['建计划','填写检查日期和检查人'],['现场检查','记问题、传照片、设期限'],['确认整改','收反馈、对比照片、完成复核']].map(([t,d],i)=>`<div><b>${i+1}　${t}</b><p>${d}</p></div>`).join('')}</div></section>`;
  return `<section class="flow panel"><div><h2>${space==='demo'?'正在体验示例数据':pending?'下一项检查':'今天要做什么？'}</h2><small>${space==='demo'?'真实项目请录入正式空间':pending?esc(P[pending.project].name):'从台账中勾选项目，一次安排多项检查'}</small></div><div class="flowActions">
   ${space==='demo'?links:''}
   ${pending?btn('继续检查','visit:'+pending.id,'clipboard-check',space==='demo'?'btn':'btn primary'):btn('选项目建计划','projects','folders')}
   ${late?btn('催办逾期 '+late+' 项','late','bell'):''}
   ${review?btn('复核 '+review+' 项','reviewNow','clipboard-check'):''}</div></section>`;
}
function home() {
  if(!D.projects.length){$('#main').innerHTML=heading('工作台',spaceName(),'')+workGuide();return}
  const recent=[...D.plans.filter(l=>l.status!=='已完成'),...D.plans.filter(l=>l.status==='已完成').reverse()];
  const s = statsFor(D.issues),
    vis = D.visits.filter((v) => !v.checked);
  const today = new Date(D.today + 'T00:00:00');
  const cards = [
    [
      '项目总数',
      D.projects.length,
      '个',
      'solar',
      'projects',
      `光伏 <b>${sum(D.projects, (p) => p.type === '光伏')}</b><em></em>热泵 <b>${sum(D.projects, (p) => p.type === '热泵')}</b>`,
    ],
    [
      '待检查项目',
      new Set(vis.map((v) => v.project)).size,
      '个',
      'check',
      'openplans',
      `涉及 <b>${new Set(vis.map((v) => v.plan)).size}</b> 个检查计划`,
    ],
    [
      '待整改隐患',
      s.待整改 + s.已逾期,
      '项',
      'alert',
      'pending',
      `已逾期 <b class="redText">${s.已逾期}</b> 项`,
    ],
    ['已完成整改', s.已整改, '项', 'done', 'finished', `完成整改项目 <b>${s.done}</b> 个`],
  ];
  $('#main').innerHTML =
    heading(
      '工作台',
      icon('calendar-days', 16) +
        today.toLocaleDateString('zh-CN', { year: 'numeric', month: 'long', day: 'numeric' }) +
        '　星期' +
        '日一二三四五六'[today.getDay()],
      exportBtn() + createPlan(),
    ) +
    workGuide()+`<section class="metrics">${cards.map(([label, n, unit, img, a, foot]) => `<button data-act="${a}" class="metric panel ${img}"><img alt="" src="/static/${img}.svg"><span>${label}</span><strong>${n}<small>${unit}</small></strong><div>${foot}</div></button>`).join('')}</section>
 <div class="overview">
 <section class="panel summary"><div class="panelHead"><h2>整改概况</h2>${drop('chart', ['全部项目', ...kinds])}</div><div id="chart"></div></section>
 <section class="panel schedule"><div class="panelHead"><h2>检查计划 · 未完成优先</h2>${viewall('plans')}</div>${planTable(recent.slice(0, 4), true)}</section>
 </div>
 <section class="panel todo"><div class="panelHead"><h2>整改待办</h2>${tabs('todo', ['全部', '已逾期', '即将到期', '待复核'])}${viewall('allpending')}</div><div id="todos"></div></section>
 ${D.projects.length ? '' : `<div class="starter">开始使用新能源检查工作台 ${btn('导入项目台账', 'import', 'upload', 'btn primary')}${btn('手动新建项目', 'newproj', 'plus')}</div>`}`;
  chart();
  todos();
}
function chart() {
  const kind = $('[data-filter=chart]').value;
  const s = statsFor(D.issues.filter((i) => kind === '全部项目' || P[i.project].type === kind));
  const seg = [
    ['已整改', '#13b49d'],
    ['待整改', '#ffae42'],
    ['待复核', '#548ff6'],
    ['已逾期', '#f36d69'],
  ];
  let offset = 0;
  const arcs = seg
    .map(([name, c]) => {
      let pct = s.total ? (100 * s[name]) / s.total : 0;
      let part = `<circle cx="100" cy="100" r="86" pathLength="100" stroke="${c}" stroke-width="20" fill="none" stroke-dasharray="${pct === 100 ? 100 : Math.max(0, pct - Math.min(0.62, pct * 0.23))} 100" stroke-dashoffset="${-offset}"/>`;
      offset += pct;
      return part;
    })
    .join('');
  $('#chart').innerHTML =
    `<div class="ring"><svg viewBox="0 0 200 200" style="transform:rotate(-90deg)"><circle cx="100" cy="100" r="86" fill="none" stroke="#f0f4f7" stroke-width="19"/>${arcs}</svg><div><strong>${rate(s.已整改, s.total, 2)}</strong>整改率</div></div>
 <div class="legend">${seg.map(([k, c]) => `<button class="legendRow" data-act="byStatus:${k}"><i style="background:${c}"></i><span>${esc(k)}</span><b>${s[k]}</b><span>${rate(s[k], s.total)}</span></button>`).join('')}<div class="legendRow total"><span>隐患总数</span><b>${s.total}</b><span>${s.total ? '100%' : '—'}</span></div></div>`;
}
function tabs(key, values) {
  return `<div class="tabs" data-tab="${key}">${values.map((v) => btn(v, 'tab:' + key + ':' + v, '', (filters[key] || values[0]) === v ? 'active' : '')).join('')}</div>`;
}
function drop(k, vals) {
  return `<label class="drop"><select aria-label="${vals[0]}" data-filter="${k}">${options(vals, filters[k])}</select>${icon('chevron-down', 15)}</label>`;
}
function search(k = 'search', placeholder = '搜索项目名称、地址或联系人') {
  return `<label class="search">${icon('search', 17)}<input data-filter="${k}" placeholder="${placeholder}" type="search" value="${esc(filters[k] || '')}"></label>`;
}
function table(headers, body, cls = '') {
  return `<div class="tableWrap"><table class="${cls}"><thead><tr>${headers.map((h) => `<th>${h}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table>${!body ? empty('暂无匹配的记录') : ''}</div>`;
}
function planTable(items, short = false) {
  return table(
    ['计划名称', '检查日期', ...(short ? [] : ['检查人']), '检查进度', '状态', short ? '' : '操作'],
    items
      .map(
        (l) =>
          `<tr data-act="plan:${l.id}"><td class="strong"><div class="planPick">${
            short
              ? ''
              : `<input type="checkbox" data-plan-pick="${l.id}" ${planChosen.has(l.id) ? 'checked' : ''} aria-label="选择${esc(l.title)}">`
          }<span class="ellipsis" title="${esc(l.title)}">${esc(l.title)}</span></div></td><td>${fmt(l.date)}</td>${short ? '' : `<td>${esc(l.inspector)}</td>`}
 <td><div class="progress"><div><i style="width:${l.total ? (100 * l.done) / l.total : 0}%"></i></div>${l.done}/${l.total}</div></td><td>${badge(l.status)}</td>
 <td>${short ? icon('chevron-right', 16) : link(l.status === '已完成' ? '查看详情' : '进入检查', 'plan:' + l.id) + '　' + link('删除', 'delplan:' + l.id)}</td></tr>`,
      )
      .join(''),
    'planTable',
  );
}
function todos() {
  const f = filters.todo || '全部';
  let items = D.issues.filter(
    (i) => i.status !== '已整改' && (f === '全部' || (f === '即将到期' ? soon(i) : i.status === f)),
  );
  if (f === '全部') {
    const top = ['已逾期', '待复核', '待整改'].map((s) => items.find((i) => i.status === s)).filter(Boolean);
    items = [...top, ...items.filter((i) => !top.includes(i))];
  }
  $('#todos').innerHTML = issueTable(items.slice(0, 5), true);
}
function typeTag(k) {
  return `<span class="kind k${kinds.indexOf(k)}">${icon(k === '光伏' ? 'sun' : k === '热泵' ? 'waves' : 'boxes', 16)}${esc(k)}</span>`;
}
function issueTable(items, short = false) {
  return table(
    ['隐患描述', '项目名称', '项目类型', ...(short ? [] : ['检查日期']), '整改期限', '状态', '操作'],
    items
      .map((i) => {
        const p = P[i.project],
          v = V[i.visit],
          f = i.photos[0];
        return `<tr data-act="issue:${i.id}"><td><div class="desc">${f ? `<button data-act="photo:${f.id}" class="thumb"><img loading="lazy" src="${url(f.id, true)}" alt="整改前"></button>` : ''}<span>${esc(i.text)}</span></div></td>
   <td>${esc(p.name)}</td><td>${typeTag(p.type)}</td>${short ? '' : '<td>' + v.checked + '</td>'}
   <td class="${i.status === '已逾期' ? 'redText' : ''}">${i.due}</td><td>${badge(i.status)}</td><td><div class="inline">${isOpen(i) ? link('催办', 'remind:' + i.id) + '<em></em>' + link('录入反馈', 'issue:' + i.id) : link(i.status === '已整改' ? '查看详情' : '去复核', 'issue:' + i.id)}</div></td></tr>`;
      })
      .join(''),
    'issueTable',
  );
}
function toolbar(...content) {
  return '<div class="toolbar">' + content.join('') + '</div>';
}
function paginate(items, renderTable) {
  const n = Math.max(1, Math.ceil(items.length / pageSize));
  page = Math.min(n, Math.max(page, 1));
  pageInfo = { n };
  const from = items.length ? (page - 1) * pageSize + 1 : 0;
  const to = Math.min(items.length, page * pageSize);
  const sizes = [...new Set([20, 50, 100, 200, 500, pageSize])].sort((a, b) => a - b);
  return (
    renderTable(items.slice((page - 1) * pageSize, page * pageSize)) +
    `<div class="pager"><span>共 ${items.length} 条${items.length ? `，当前显示第 ${from}–${to} 条` : ''}</span><label class="pagesize">每页 <select data-pagesize aria-label="每页显示条数">${sizes.map((v) => `<option value="${v}" ${v === pageSize ? 'selected' : ''}>${v}</option>`).join('')}</select> 条</label><span class="pagerNav">${btn('', 'prev', 'chevron-left', 'btn', page === 1 ? 'disabled' : 'aria-label="上一页"')}<span class="pageJump">第 <input type="number" min="1" max="${n}" value="${page}" data-pagejump aria-label="输入页码后回车跳转"> / ${n} 页</span>${btn('', 'next', 'chevron-right', 'btn', page === n ? 'disabled' : 'aria-label="下一页"')}</span></div>`
  );
}
function projectMatch(p, q) {
  return includes([p.name, p.type, p.address, p.contact, p.phone, ...Object.values(p.extra)].join(' '), q);
}
const kindOK = (p) => !kinds.includes(filters.kind) || filters.kind === p.type;
function projects() {
  const undoBar =
    lastImport && lastImport.space === space && lastImport.ids.length
      ? `<div class="importBar">${icon('check', 16)}<span>已导入 <b>${lastImport.ids.length}</b> 个项目${lastImport.name ? `（${esc(lastImport.name)}）` : ''}。如果发现导错、多导或表选错了，可以撤销这次导入。</span>${btn('撤销本次导入', 'undoimport', 'undo-2')}${btn('', 'dismissimport', 'x', 'iconBtn', 'aria-label="关闭提示"')}</div>`
      : '';
  $('#main').innerHTML =
    heading(
      '项目台账',
      '共 ' + D.projects.length + ' 个项目',
      btn('刷新台账','reloadledger','refresh-cw') + btn('下载模板', 'template', 'file-down') +
        btn('导入台账', 'import', 'upload') +
        btn('新建项目', 'newproj', 'plus', 'btn primary'),
    ) +
    undoBar +
    `<section class="panel">${toolbar(search(), drop('kind', ['全部类型', ...kinds]), drop('visited', ['全部检查状态', '未检查', '已检查']), '<span class="spacer"></span>', '<div id="selection"></div>')}<div id="list"></div></section>`;
  projectList();
}
function projectList() {
  let items = D.projects.filter(
    (p) =>
      kindOK(p) &&
      projectMatch(p, filters.search) &&
      (!['未检查', '已检查'].includes(filters.visited) ||
        p.visits.some((v) => v.checked) === (filters.visited === '已检查')),
  );
  filteredProjects = items.map((p) => p.id);
  $('#list').innerHTML = paginate(items, (ps) =>
    table(
      [
        `<input type="checkbox" aria-label="全选本页" data-select="all" ${ps.length && ps.every((p) => selected.has(p.id)) ? 'checked' : ''}>`,
        '项目名称',
        '项目类型',
        '项目地址',
        '联系人',
        '最近检查',
        '待处理隐患',
        '操作',
      ],
      ps
        .map(
          (p) =>
            `<tr data-act="project:${p.id}"><td><input type="checkbox" aria-label="选择${esc(p.name)}" data-select="${p.id}" ${selected.has(p.id) ? 'checked' : ''}></td><td class="strong">${esc(p.name)}<small style="display:block;white-space:normal;min-width:14em;font-weight:400">${annualInfo(p)}</small></td><td>${typeTag(p.type)}</td><td>${esc(p.address) || '—'}</td><td>${esc(p.contact) || '—'}</td><td>${
              p.visits
                .map((v) => v.checked)
                .filter(Boolean)
                .sort()
                .pop() || '—'
            }</td><td>${sum(p.issues, (i) => i.status !== '已整改')}</td><td><div class="inline">${link('详情', 'project:' + p.id)}${link('编辑', 'edit:' + p.id)}${link('删除', 'delproj:' + p.id)}</div></td></tr>`,
        )
        .join(''),
    ),
  );
  const pagination = $('#list .pager');
  if(pagination && items.length>0)$('#list').prepend(pagination.cloneNode(true));
  const matches=new Set(filteredProjects); const hidden=[...selected].filter(id=>!matches.has(id)).length;
  const all = !!items.length && items.every((p) => selected.has(p.id));
  $('#selection').innerHTML =
    (selected.size
      ? `<span class="picked">已选 <b>${selected.size}</b> 个${hidden?"（含筛选外 "+hidden+" 个）":""}</span>${link('清空', 'clear')}`
      : '') +
    (!all && items.length > 1 ? link(`全选筛选结果 (${items.length})`, 'selectall') : '') +
    (selected.size ? btn('批量设置检查次数','annual','check') : '') +
    (selected.size ? btn(
      '删除所选' + (selected.size ? ` (${selected.size})` : ''),
      'delselected',
      'trash-2',
      'btn danger',
      '',
    ) : '') +
    btn(
      selected.size ? '用所选项目建计划 (' + selected.size + ')' : '选项目建计划',
      'newplan',
      'calendar-plus',
      'btn primary',
    );
}
function deletePlanDialog(ids) {
  const list = ids.map((id) => L[id]).filter(Boolean);
  if (!list.length) return toast('这些检查计划已不存在，请刷新页面', true);
  const visits = list.flatMap((l) => l.visits),
    issues = list.flatMap((l) => l.issues),
    photos = issues.flatMap((i) => i.photos),
    checked = visits.filter((v) => v.checked),
    risky = checked.length > 0 || issues.length > 0 || photos.length > 0;
  const names =
    list
      .slice(0, 8)
      .map((l) => `<li>${esc(l.title)}（${fmt(l.date)}）</li>`)
      .join('') + (list.length > 8 ? `<li>… 等共 ${list.length} 个检查计划</li>` : '');
  modal(
    list.length > 1 ? `批量删除检查计划（${list.length} 个）` : '删除检查计划',
    `<div class="hint warn">${icon('alert', 16)}<span>删除后可在回收站按批次恢复${risky ? '，相关的已检查记录、隐患和照片也会一起移入回收站' : ''}。项目台账里的项目本身会保留，只删除这些检查计划及其计划项目。</span></div>
 <div class="delList"><b>将删除以下检查计划：</b><ul>${names}</ul></div>
 ${
   risky
     ? `<div class="hint warn"><span><b>这些计划已有检查记录：</b>将同时删除 ${visits.length} 条计划项目（其中已检查 ${checked.length} 条）、${issues.length} 条隐患、${photos.length} 张照片的关联记录（原图及备份保留），相关的跟踪、催办和到期推送记录也会删除。</span></div>
 <label class="pick"><input type="checkbox" id="forcePlanDel"><span>我已知晓，连同检查记录和照片一并删除</span></label>`
     : `<div class="hint">这些计划还没有已检查记录、隐患或照片，删除不会影响项目台账。</div>`
 }`,
    btn('取消', 'close') +
      `<button class="btn dangerSolid" type="submit" ${risky ? 'disabled' : ''}>确认删除</button>`,
    async () => {
      const r = await request('/plans/delete', { ids: list.map((l) => l.id), force: risky });
      return async () => {
        list.forEach((l) => planChosen.delete(l.id));
        await refresh();
        toast(
          `已删除 ${r.deleted} 个检查计划` +
            (r.removed?.photos
              ? `，一起移入回收站： ${r.removed.photos} 张照片和 ${r.removed.issues} 条隐患`
              : ''),
        );
      };
    },
  );
  if (risky) {
    const box = $('#forcePlanDel');
    box.onchange = () => ($('#dialog [type=submit]').disabled = !box.checked);
  }
}
function deleteDialog(ids, undo = false) {
  let list = ids.map((i) => P[i]).filter(Boolean);
  const protectedCount=list.filter(p=>p.visits.length||p.photos.length).length;
  if((undo || ids.length>1) && protectedCount){
    const free=list.filter(p=>!p.visits.length&&!p.photos.length);
    modal('保留已有检查记录的项目',`<p>已选 ${list.length} 个项目，${protectedCount} 个已关联计划或照片，将自动保留。</p><p>${free.length?'可以继续核对剩余 '+free.length+' 个未使用项目。':'没有可批量删除的项目。'}</p>`,btn('返回','close')+(free.length?btn('核对未使用项目','safeDelete','','btn primary'):''),
    null,false); return $('#dialog [data-act=safeDelete]')?.addEventListener('click',()=>deleteDialog(free.map(p=>p.id),undo));
  }
  if (!list.length) return toast('这些项目已不存在，请刷新页面', true);
  const visits = list.flatMap((p) => p.visits),
    issues = list.flatMap((p) => p.issues),
    photos = list.flatMap((p) => p.photos),
    risky = visits.length > 0 || issues.length > 0 || photos.length > 0,
    checked = visits.filter((v) => v.checked);
  const owners = new Set(visits.map((v) => v.project)).size;
  const names =
    list
      .slice(0, 8)
      .map((p) => `<li>${esc(p.name)}</li>`)
      .join('') + (list.length > 8 ? `<li>… 等共 ${list.length} 个项目</li>` : '');
  modal(
    undo ? `撤销本次导入（${list.length} 个）` : list.length > 1 ? `批量删除项目（${list.length} 个）` : '删除项目',
    `<div class="hint warn">${icon('alert', 16)}<span>删除后可在回收站按批次恢复${risky ? '，相关的检查记录和照片也会一起移入回收站' : ''}。</span></div>
 <div class="delList"><b>${undo ? '以下项目是上一次导入的：' : '将删除以下项目：'}</b><ul>${names}</ul></div>
 ${
   risky
     ? `<div class="hint warn"><span><b>其中 ${owners} 个项目已有检查计划或检查记录：</b>将同时删除 ${visits.length} 条计划项目（其中已检查 ${checked.length} 条）、${issues.length} 条隐患、${photos.length} 张照片的关联记录（原图及备份保留），相关的跟踪、催办和到期推送记录也会删除；因此变空的检查计划会一并删除。</span></div>
 <label class="pick"><input type="checkbox" id="forceDel"><span>我已知晓，连同检查记录和照片一并删除</span></label>`
     : `<div class="hint">这些项目还没有列入任何检查计划，没有关联的照片，可以直接删除。</div>`
 }`,
    btn('取消', 'close') +
      `<button class="btn dangerSolid" type="submit" ${risky ? 'disabled' : ''}>${undo ? '确认撤销导入' : '确认删除'}</button>`,
    async () => {
      const r = await request('/projects/delete', { ids: list.map((p) => p.id), force: risky });
      return async () => {
        list.forEach((p) => selected.delete(p.id));
        if (undo) lastImport = null;
        await refresh();
        toast(
          `已删除 ${r.deleted} 个项目` +
            (r.removed?.photos ? `，一起移入回收站： ${r.removed.photos} 张照片和 ${r.removed.issues} 条隐患记录` : ''),
        );
      };
    },
  );
  if (risky) {
    const box = $('#forceDel');
    box.onchange = () => ($('#dialog [type=submit]').disabled = !box.checked);
  }
}
function plans() {
  $('#main').innerHTML =
    heading('检查计划', '共 ' + D.plans.length + ' 个计划', btn('草稿迁移','draftTools','file-down')+btn('导出项目文件','exportField','file-down')+btn('手机数据导入','fieldImport','upload')+createPlan()) +
    `<section class="panel">${toolbar(tabs('status', ['全部', '进行中', '待开始', '已完成', '未完成']), '<span class="spacer"></span>', '<div id="planSelection"></div>', search('search', '搜索计划名称、项目或检查人'))}<div id="list"></div></section>`;
  planList();
  renderPlanSelection();
}
function renderPlanSelection() {
  const box = $('#planSelection');
  if (!box) return;
  const ids = D.plans.filter((l) => planChosen.has(l.id)).map((l) => l.id);
  box.innerHTML = ids.length
    ? `<span class="picked">已选 <b>${ids.length}</b> 个计划</span>${btn('导出所选计划 Word 照片表', 'plansexport', 'file-text', 'btn primary')}${btn('删除所选计划', 'delplansel', 'trash-2', 'btn danger')}${link('清空', 'planClear')}`
    : '<span class="picked">勾选多个计划可合并导出同一个 Word 或批量删除</span>';
}
function planList() {
  $('#list').innerHTML = paginate(
    D.plans.filter(
      (l) =>
        (!filters.status ||
          filters.status === '全部' ||
          filters.status === l.status ||
          (filters.status === '未完成' && l.done < l.total)) &&
        (includes(l.title + l.inspector, filters.search) ||
          l.visits.some((v) => includes(P[v.project].name, filters.search))),
    ),
    (ls) => planTable(ls),
  );
}
function issues() {
  $('#main').innerHTML =
    heading('整改跟踪', '共 ' + D.issues.length + ' 项隐患', exportBtn()) +
    `<section class="panel">${toolbar(drop('status', ['全部状态', '待处理', '未反馈', '已逾期', '即将到期', '待整改', '待复核', '已整改']), drop('kind', ['全部类型', ...kinds]), search('search', '搜索项目或隐患描述'), '<span class="spacer"></span>', btn('到期提醒', 'notifications', 'bell'))}<div id="list"></div></section>`;
  issueList();
}
function issueList() {
  const f = filters.status;
  $('#list').innerHTML = paginate(
    D.issues.filter(
      (i) =>
        kindOK(P[i.project]) &&
        includes(i.text + ' ' + P[i.project].name, filters.search) &&
        (!f ||
          f === '全部状态' ||
          i.status === f ||
          (f === '待处理' && i.status !== '已整改') ||
          (f === '未反馈' && isOpen(i)) ||
          (f === '即将到期' && soon(i))),
    ),
    (items) => issueTable(items),
  );
}
function dateFilter() {
  return `<div class="dates"><input aria-label="起始日期" type="date" data-filter="start" value="${filters.start || ''}">至<input aria-label="结束日期" type="date" data-filter="end" value="${filters.end || ''}"></div>`;
}
function inRange(d) {
  return (!filters.start || d >= filters.start) && (!filters.end || d <= filters.end);
}
function photos() {
  $('#main').innerHTML =
    heading(
      '照片档案',
      '按检查日期和反馈日期分别归档',
      btn('完整备份', 'backup', 'database-backup') + btn('下载照片', 'zip', 'download', 'btn primary'),
    ) +
    `<section class="panel">${toolbar(search('search', '搜索项目名称或地址'), drop('stage', ['全部照片', '整改前', '整改后']), dateFilter(), btn('重置', 'reset', 'rotate-ccw'))}<div id="list"></div></section>`;
  photoList();
}
const photoMatch = (f) =>
  inRange(f.day) && (!filters.stage || filters.stage === '全部照片' || filters.stage === f.stage);
function photoList() {
  const items = D.projects
    .filter((p) => projectMatch(p, filters.search) && p.photos.some(photoMatch))
    .sort((a, b) => b.photos[0].id - a.photos[0].id);
  $('#list').innerHTML = paginate(items, (ps) =>
    ps.length
      ? `<div class="albums">${ps
          .map((p) => {
            const arr = p.photos.filter(photoMatch);
            return `<article data-act="album:${p.id}"><div class="photoStrip">${arr
              .slice(0, 3)
              .map((f) => `<img src="${url(f.id, true)}" loading="lazy" alt="${f.stage}">`)
              .join('')}</div><h3>${esc(p.name)}</h3><div class="row"><span>共 ${arr.length} 张 · ${arr
              .map((f) => f.day)
              .sort()
              .pop()}</span>${link('下载', 'projectzip:' + p.id, 'download')}</div></article>`;
          })
          .join('')}</div>`
      : empty('暂无照片，提交检查后自动归档'),
  );
}
function reports() {
  $('#main').innerHTML =
    heading('统计报表', '按检查日期统计', exportBtn()) +
    `<section class="panel">${toolbar(dateFilter(), drop('kind', ['全部类型', ...kinds]), btn('重置', 'reset', 'rotate-ccw'))}<div id="list"></div></section>`;
  reportList();
}
function reportList() {
  const all = D.issues.filter((i) => inRange(V[i.visit].checked) && kindOK(P[i.project]));
  const cats = kinds.includes(filters.kind) ? [filters.kind] : kinds;
  const result = cats
    .concat('总计')
    .map((cat) => [cat, statsFor(all.filter((i) => cat === '总计' || P[i.project].type === cat))]);
  $('#list').innerHTML =
    table(
      ['项目类型', '隐患数量', '整改数量', '待整改', '已逾期', '待复核', '整改率', '完成整改项目数'],
      result
        .map(
          ([cat, s]) =>
            `<tr><td>${cat === '总计' ? cat : typeTag(cat)}</td><td>${s.total}</td><td>${s.已整改}</td><td>${s.待整改}</td><td>${s.已逾期}</td><td>${s.待复核}</td><td class="accent">${rate(s.已整改, s.total, 2)}</td><td>${s.done}</td></tr>`,
        )
        .join(''),
      'summaryTable',
    ) +
    `<div class="hint">整改率按复核通过的隐患数除以隐患总数计算。待整改不含已逾期。所选范围内至少有一条隐患且全部通过复核的项目计入完成整改项目数，每个项目只计一次。</div>
 <div class="panelHead"><h2>各项目整改情况</h2></div>` +
    paginate(
      D.projects.filter((p) => all.some((i) => i.project === p.id)),
      (ps) =>
        table(
          ['项目名称', '隐患数量', '已整改', '未完成', '整改率', '操作'],
          ps
            .map((p) => {
              let s = statsFor(all.filter((i) => i.project === p.id));
              return `<tr><td>${esc(p.name)}</td><td>${s.total}</td><td>${s.已整改}</td><td>${s.total - s.已整改}</td><td>${rate(s.已整改, s.total)}</td><td>${link('导出照片表', 'word:' + p.id)}</td></tr>`;
            })
            .join(''),
        ),
    );
}
function redraw() {
  ({
    home: todos,
    projects: projectList,
    plans: planList,
    issues: issueList,
    photos: photoList,
    reports: reportList,
  })[currentPage()]();
}
function closeModal() {
  if (busy) return;
  draftSession?.close();
  objectUrls.forEach((v) => URL.revokeObjectURL(v));
  objectUrls = [];
  uploads = {};
  activeUploader = null;
  beforeEdit = null;
  $('#overlay').innerHTML = '';
  document.body.classList.remove('locked');
  modalBack = null;
}
function modal(title, content, foot = '', submit = null, wide = false, back = null) {
  closeModal();
  modalBack = back;
  document.body.classList.add('locked');
  $('#overlay').innerHTML =
    `<div class="veil"><form id="dialog" role="dialog" aria-modal="true" aria-label="${esc(title)}" class="${wide ? 'wide' : ''}">
 <div class="dialogHead">${back ? btn('', 'back', 'arrow-left', 'iconBtn', 'aria-label="返回"') : ''}<h2>${esc(title)}</h2>${btn('', 'close', 'x', 'iconBtn', 'aria-label="关闭"')}</div><div class="body">${content}</div>
 ${foot ? `<div class="dialogFoot">${foot}</div>` : ''}</form></div>`;
  $('#dialog').onsubmit = async (e) => {
    e.preventDefault();
    if (!submit || busy) return;
    if (reconnectTimer && !(await reachable())) return toast('连接仍未恢复，未发送本次操作。表单已保留。',true);
    if(busy)return;
    busy = true;
    const form = e.currentTarget,
      b = $('[type=submit]', form);
    if (b) {
      b.disabled = true;
      b.dataset.text = b.innerHTML;
      b.textContent = '处理中…';
    }
    try {
      const next = await submit(form, formValues(form));
      busy = false;
      if (next) {
        closeModal();
        await next();
      }
    } catch (e) {
      toast(e.message, true);
    } finally {
      busy = false;
      if (b) {
        b.disabled = false;
        b.innerHTML = b.dataset.text;
      }
    }
  };
}
function submitBtn(text, extra = '') {
  return btn('取消', 'close') + extra + `<button class="btn primary" type="submit">${text}</button>`;
}
function field(label, name, value = '', opts = {}) {
  const { type = 'text', required = false, span = false, placeholder = '', attrs = '', list = [] } = opts;
  const attr = `name="${name}" ${required ? 'required' : ''} placeholder="${esc(placeholder)}" ${attrs}`;
  return `<label class="field ${span ? 'span' : ''}"><span>${label}${required ? '<b> *</b>' : ''}</span>${type === 'area' ? `<textarea ${attr} rows="3">${esc(value)}</textarea>` : type === 'select' ? `<select ${attr}>${options(list, value)}</select>` : `<input type="${type}" value="${esc(value)}" ${attr}>`}</label>`;
}
const kv = (name, val) => `<div class="kv"><span>${esc(name)}</span><div>${esc(val) || '—'}</div></div>`;
const intro = (p, detail) =>
  `<div class="intro"><h3>${esc(p.name)}</h3><div>${typeTag(p.type)}${detail ? ' · ' + esc(detail) : ''}</div></div>`;
function login() {
  modal(
    '登录新能源检查工作台',
    field('访问密钥', 'key', '', { type: 'password', required: true }),
    '<button class="btn primary" type="submit">登录</button>',
    async (form) => {
      await request('/login', new FormData(form));
      return refresh;
    },
  );
}
const extraNames = [
  '属地',
  '项目规模（kW）',
  '立项批复（备案）',
  '上网模式',
  '投运时间',
  '产权单位',
  '运营单位',
  '安全责任主体',
  '运维方式',
  '运行状态',
  '安全责任人及联系方式',
  '项目备案时间',
];
function projectForm(id) {
  let p = P[id] || { extra: {} };
  const custom = p.type && !presets.includes(p.type), year = D.today.slice(0,4);
  const names = [...new Set([...extraNames, ...Object.keys(p.extra)])];
  modal(
    id ? '编辑项目' : '新建项目',
    `<div class="fields">${field('项目名称', 'name', p.name, { required: true, span: true, attrs: 'maxlength="300"' })}${field('项目类型', 'type', custom?'自定义':p.type, { type: 'select', list: [...presets,'自定义'] })}${field('自定义项目类型','custom',custom?p.type:p.last_custom||'',{attrs:'maxlength="300"'})}${targetField(year,p.annual?.[year])}${field('项目地址', 'address', p.address)}${field('联系人', 'contact', p.contact)}${field('联系电话', 'phone', p.phone, { type: 'tel' })}</div>
 <details><summary>更多台账字段</summary><div class="fields">${names.map((n, j) => field(esc(n), 'x' + j, p.extra[n])).join('')}</div></details>`,
    submitBtn('保存项目'),
    async (form, data) => {
      const extra = Object.fromEntries(names.map((n, j) => [n, data['x' + j]]).filter((x) => x[1]));
      const { name, type, address, phone, contact } = data,
        proj = { name, type:type==='自定义'?data.custom.trim():type, address, phone, contact, extra };
      if(!proj.type) throw Error('请填写项目类型');
      if(data.target !== '' && Number(data.target)!==p.annual?.[year]) Object.assign(proj,{year,target:Number(data.target)});
      if (id) await request('/projects/' + id, proj, 'PUT');
      else if (!(await request('/projects', [proj])).added) throw Error('该项目已存在，请勿重复添加');
      return async () => {
        await refresh();
        toast('项目已保存');
        if (!id) go('projects', { search: name });
      };
    },
  );
  const select = $('[name=type]'), input = $('[name=custom]');
  select.onchange = ()=>{
    input.parentElement.style.display = select.value==='自定义'?'':'none';
    input.disabled = select.value!=='自定义';
    input.required = !input.disabled;
  };
  select.onchange();
}
function showProject(id) {
  const p = P[id];
  modal(
    '项目详情',
    intro(p, p.address) +
      [...new Set([D.today.slice(0,4),...Object.keys(p.annual||{}),...Object.keys(p.completed||{})])].sort().reverse()
        .map(y=>'<p class="hint">'+annualInfo(p,y)+'</p>').join('') +
      `<div class="fields">${kv('联系人', p.contact)}${kv('联系电话', p.phone)}${Object.entries(p.extra)
        .map(([k, v]) => kv(k, v))
        .join('')}</div>
 <h3>检查记录</h3>${
   p.visits
     .slice()
     .reverse()
     .map((v) =>
       line(
         L[v.plan].title,
         (v.checked || L[v.plan].date) + '　' + (v.checked ? v.issues.length + ' 项隐患' : '待检查'),
         'visit:' + v.id,
       ),
     )
     .join('') || empty('暂未列入检查计划')
 }`,
    (p.photos.length ? btn('照片档案', 'album:' + id, 'images') : '') +
      btn('编辑项目', 'edit:' + id, 'pencil') +
      btn('列入计划', 'single:' + id, 'plus', 'btn primary'),
  );
}
function importDialog() {
  imported = [];
  let fileName = '';
  modal(
    '批量导入项目',
    `<div class="hint">导入到${spaceName()}。支持 .xlsx、.xls 和 .csv，自动识别含“项目名称”表头的工作表。同名项目会跳过，保留已有资料。</div>
 <div class="row">${link('下载 Excel 模板', 'template', 'file-down')}</div>
 <label class="filebox">${icon('file-spreadsheet', 32)}选择 WPS / Excel 表格<input type="file" id="sheet" accept=".xlsx,.xls,.csv"></label><div id="preview"></div>`,
    submitBtn('确认导入'),
    async () => {
      if (!imported.length) throw Error('请先选择含新项目的表格');
      const r = await request('/projects', imported);
      return async () => {
        if (r.added > 0) lastImport = { ids: r.added_ids || [], name: fileName, space };
        await refresh();
        go('projects');
        toast(
          '已导入 ' + r.added + ' 个项目' +
            (r.added > 0 ? '；如导入有误，可点台账页顶部的“撤销本次导入”' : ''),
        );
      };
    },
    true,
  );
  $('#sheet').onchange = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    let fd = new FormData();
    fd.append('file', file);
    imported = [];
    fileName = file.name;
    const view = $('#preview');
    view.textContent = '正在读取表格…';
    e.target.disabled = true;
    try {
      const r = await request('/preview', fd);
      if (view !== $('#preview')) return;
      imported = r.items;
      view.innerHTML = `<h3>${esc(file.name)} · 将导入 ${imported.length} 个，已存在 ${r.skipped} 个</h3>
     ${r.warnings.length ? `<details><summary>查看 ${r.warnings.length} 条导入提示</summary>${esc(r.warnings.join('；'))}</details>` : ''}
     ${table(
       ['项目名称', '类型', '地址', '联系人'],
       imported
         .slice(0, 12)
         .map(
           (p) =>
             `<tr><td>${esc(p.name)}</td><td>${esc(p.type)}</td><td>${esc(p.address)}</td><td>${esc(p.contact)}</td></tr>`,
         )
         .join(''),
     )}
     ${imported.length > 12 ? '仅预览前 12 条' : ''}`;
    } catch (err) {
      imported = [];
      view.textContent = err.message;
    } finally {
      e.target.disabled = false;
    }
  };
}
function newPlan(ids = selected, id = 0) {
  const l = L[id];
  requiredOrder = l ? l.visits.filter((v) => v.checked).map((v) => v.project) : [];
  requiredProjects = new Set(requiredOrder);
  if (!D.projects.length)
    return modal(
      '添加检查项目',
      empty('请先导入台账或新建第一个项目'),
      btn('导入台账', 'import', 'upload') + btn('新建项目', 'newproj', 'plus', 'btn primary'),
    );
  pickedOrder = [...new Set(ids)].filter((pid) => !!P[pid]);
  for (const pid of requiredOrder) if (!pickedOrder.includes(pid)) pickedOrder.push(pid);
  picked = new Set(pickedOrder);
  modal(
    l ? '编辑检查计划' : '新建检查计划',
    `<div class="fields">${field('计划名称', 'title', l?.title || '', { required: true, span: true, placeholder: '如：园区光伏项目安全专项检查', attrs: 'maxlength="150"' })}${field('计划检查日期', 'date', l?.date || D.today, { type: 'date', required: true })}${field('检查人', 'inspector', l?.inspector || localStorage.inspector || '', { required: true, placeholder: '请输入检查人姓名' })}${field('检查要求（选填）', 'note', l?.note || '', { span: true })}</div>
 <div class="row"><h3>已选项目与检查顺序 <span id="chosen" class="accent"></span></h3>${link('清空', 'clearPick')}</div>
 <div id="pickedList" class="pickedList"></div>
 <div class="hint">计划详情按下方顺序从上到下排列；可用 ↑、↓ 调整顺序，“移除”可去掉未检查的项目。</div>
 <h3>选择项目</h3>
 <div class="pickerTools">${search('pickSearch')}${drop('pickType', ['全部类型', ...kinds])}</div>
 <div id="picker"></div>`,
    submitBtn(l ? '保存计划' : '创建计划'),
    async (form, data) => {
      if (!pickedOrder.length) throw Error('请至少选择一个项目');
      const r = await request(
        l ? '/plans/' + id : '/plans',
        { ...data, projects: pickedOrder },
        l ? 'PUT' : 'POST',
      );
      localStorage.inspector = data.inspector;
      return async () => {
        await refresh();
        go('plans');
        showPlan(r.id);
        toast(l ? '检查计划已更新' : '检查计划已创建');
      };
    },
    true,
  );
  pickList();
}
function pickList() {
  const k = $('[data-filter=pickType]').value;
  const arr = D.projects.filter(
    (p) => (!kinds.includes(k) || k === p.type) && projectMatch(p, $('[data-filter=pickSearch]').value),
  );
  $('#chosen').textContent = '已选 ' + pickedOrder.length + ' 个';
  $('#pickedList').innerHTML = pickedOrder.length
    ? pickedOrder
        .map((pid, idx) => {
          const p = P[pid],
            locked = requiredProjects.has(pid);
          return `<div class="pickedRow" data-pid="${pid}"><span class="num">${idx + 1}</span><span class="pickedName" title="${esc(p.name)}">${esc(p.name)}</span>${
            locked
              ? '<span class="reqTag">已检查·必保留</span>'
              : btn('', 'pickremove:' + pid, 'x', 'iconBtn', 'aria-label="移除"')
          }${btn('↑', 'pickup:' + idx, '', 'iconBtn pickMove', idx === 0 ? 'disabled aria-label="上移"' : 'aria-label="上移"')}${btn('↓', 'pickdown:' + idx, '', 'iconBtn pickMove', idx === pickedOrder.length - 1 ? 'disabled aria-label="下移"' : 'aria-label="下移"')}</div>`;
        })
        .join('')
    : '<p class="muted pickedEmpty">尚未选择项目</p>';
  $('#picker').innerHTML =
    `<label class="pick top"><input type="checkbox" data-pick="all" ${arr.length && arr.every((p) => picked.has(p.id)) ? 'checked' : ''}>全选筛选结果（${arr.length}）</label>` +
    arr
      .map(
        (p) =>
          `<label class="pick"><input type="checkbox" data-pick="${p.id}" ${requiredProjects.has(p.id) ? 'disabled' : ''} ${picked.has(p.id) ? 'checked' : ''}><span>${esc(p.name)}<small>${esc(p.address)}</small></span>${typeTag(p.type)}</label>`,
      )
      .join('');
}
function line(title, sub, action, status = '') {
  return `<button type="button" class="line" data-act="${action}"><div>${esc(title)}<small>${esc(sub)}</small></div>${status ? badge(status) : ''}${icon('chevron-right', 17)}</button>`;
}
function showPlan(id) {
  const l = L[id];
  const next=l.visits.find(v=>!v.checked);
  modal(
    '检查计划详情',
    `<div class="intro"><h3>${esc(l.title)} ${badge(l.status)}</h3>${l.date}　·　${esc(l.inspector)}　·　已检查 ${l.done} / ${l.total} 个项目${l.note ? '<p>' + esc(l.note) + '</p>' : ''}</div>
 <div class="row"><h3>计划项目（按检查顺序）</h3>${search('planSearch', '搜索项目名称')}</div><div id="visits">${l.visits
   .map((v, idx) => {
     const p = P[v.project];
     return line(
       `${idx + 1}. ${p.name}`,
       (v.checked ? v.checked + ' · ' + v.issues.length + ' 项隐患' : '开始检查') +
         (p.address ? ' · ' + p.address : ''),
       'visit:' + v.id,
       v.checked ? '已检查' : '待检查',
     );
   })
   .join('')}</div>`,
    (next?btn('检查下一项','visit:'+next.id,'clipboard-check','btn primary'):'')+btn('编辑计划', 'editplan:' + id, 'pencil') +
      btn('导出检查台账', 'planxlsx:' + id, 'file-spreadsheet') +
      (l.issues.length ? btn('导出照片表', 'plandocx:' + id, 'file-text', next?'btn':'btn primary') : '') +
      btn('删除计划', 'delplan:' + id, 'trash-2', 'btn danger'),
    null,
    true,
  );
}
function visit(id) {
  const v = V[id],
    p = P[v.project];
  if (!v.checked) return inspect(v, p);
  modal(
    '检查记录',
    intro(p, v.checked + ' · ' + v.inspector) +
      `<div class="fields">${kv('安全生产教育培训', v.training)}${kv('现场制度与执行情况', v.duty)}${kv('备注', v.note)}</div>
 <h3>现场隐患（${v.issues.length}）</h3>${v.issues.map((i) => line(i.text, '期限 ' + i.due, 'issue:' + i.id, i.status)).join('') || empty('本次检查未发现隐患')}`,
    '',
    null,
    false,
    () => showPlan(v.plan),
  );
}
function uploader(key, hint = '最多 4 张，每张 ≤ 20 MB；可复制图片后按 Ctrl+V 粘贴') {
  uploads[key] = [];
  activeUploader = key;
  return `<div class="uploader" data-upload="${key}"><div class="previews"></div><div class="inline">
 <label class="btn">${icon('camera')}拍照<input type="file" accept="image/*" capture="environment"></label>
 <label class="btn">${icon('image-plus')}选择照片<input type="file" accept="image/jpeg,image/png,image/webp" multiple></label>
 <button type="button" class="btn" data-act="paste:${key}">${icon('clipboard-check')}粘贴图片</button><small>${hint}</small></div></div>`;
}
function previewPics(key) {
  draftChanged();
  const arr = uploads[key] || [];
  const box = $(`[data-upload="${key}"] .previews`);
  if (!box) return;
  box.innerHTML = arr
    .map(
      ({ src }, j) =>
        `<div><img src="${src}" alt="待上传照片">${btn('', 'remove:' + key + ':' + j, 'x', 'iconBtn', 'aria-label="移除"')}</div>`,
    )
    .join('');
  if (key === 'edit' && beforeEdit) renderBeforeEdit();
}
function uploaderLimit(key) {
  if (key === 'edit' && beforeEdit) return Math.max(0, 4 - beforeEdit.keep.size);
  return 4;
}
function activeUploaderKey() {
  if (activeUploader && $(`[data-upload="${activeUploader}"]`)) return activeUploader;
  const ups = $$('.uploader');
  return ups.length === 1 ? ups[0].dataset.upload : ups.length ? ups[ups.length - 1].dataset.upload : null;
}
function convertToJpeg(blob) {
  return new Promise((resolve, reject) => {
    const src = URL.createObjectURL(blob),
      img = new Image();
    img.onload = () => {
      try {
        const scale = Math.min(1, 2400 / Math.max(img.naturalWidth || 1, img.naturalHeight || 1)),
          canvas = document.createElement('canvas');
        canvas.width = Math.max(1, Math.round((img.naturalWidth || 1) * scale));
        canvas.height = Math.max(1, Math.round((img.naturalHeight || 1) * scale));
        canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
        URL.revokeObjectURL(src);
        canvas.toBlob(
          (b) =>
            b
              ? resolve(new File([b], `paste_${Date.now()}.jpg`, { type: 'image/jpeg' }))
              : reject(Error()),
          'image/jpeg',
          0.92,
        );
      } catch (e) {
        URL.revokeObjectURL(src);
        reject(e);
      }
    };
    img.onerror = () => {
      URL.revokeObjectURL(src);
      reject(Error());
    };
    img.src = src;
  });
}
async function addPhotoFiles(key, items) {
  if (!uploads[key]) return 0;
  const limit = uploaderLimit(key);
  const exts = { 'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp' };
  let added = 0;
  for (const original of items) {
    if (uploads[key].length >= limit) {
      toast(
        limit === 0
          ? '该处最多 4 张且当前保留数量已占满上限，不能再新增；如需更换请先移除已有照片或减少保留数量'
          : '每格最多上传 4 张照片',
        true,
      );
      break;
    }
    let file = original;
    if (!(original instanceof File) || !exts[original.type]) {
      if (exts[original.type]) {
        file = new File([original], `paste_${Date.now()}.${exts[original.type]}`, {
          type: original.type,
        });
      } else {
        try {
          file = await convertToJpeg(original);
        } catch {
          toast('粘贴的内容不是常见图片格式（如 EMF/WMF），请改用截图或另存为 JPG/PNG 后选择照片', true);
          continue;
        }
      }
    }
    if (file.size > 20 * 1024 * 1024) {
      toast('照片超过 20 MB，请重新选择', true);
      continue;
    }
    const src = URL.createObjectURL(file);
    objectUrls.push(src);
    uploads[key].push({ file, src });
    added++;
  }
  previewPics(key);
  return added;
}
async function blobsFromHtml(html) {
  const out = [],
    seen = new Set(),
    found = String(html || '').match(/data:image\/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=\s]+/g) || [];
  for (const m of found) {
    const key = m.replace(/\s+/g, '').slice(0, 120) + m.length;
    if (seen.has(key)) continue;
    seen.add(key);
    try {
      out.push(await (await fetch(m)).blob());
    } catch {
      /* 忽略无法解析的内嵌图片 */
    }
  }
  return out;
}
async function pasteFromClipboard(key) {
  if (!uploads[key]) return;
  if (!navigator.clipboard?.read) {
    throw Error('当前浏览器环境不支持点击读取剪贴板。请在弹窗内直接按 Ctrl+V 粘贴，或改用“选择照片”。');
  }
  let blobs = [];
  try {
    const items = await navigator.clipboard.read();
    for (const item of items) {
      const type =
        item.types.find((t) => /^image\/(png|jpeg|jpg|webp|bmp|gif)$/.test(t)) ||
        item.types.find((t) => t.startsWith('image/'));
      if (type) blobs.push(await item.getType(type));
    }
    if (!blobs.length) {
      for (const item of items) {
        if (item.types.includes('text/html')) {
          blobs = blobs.concat(await blobsFromHtml(await (await item.getType('text/html')).text()));
        }
      }
    }
  } catch {
    throw Error('浏览器没有允许读取剪贴板。请在弹窗内直接按 Ctrl+V 粘贴，或改用“选择照片”。');
  }
  if (!blobs.length) {
    throw Error('剪贴板里没有图片。请先复制图片、截图，或在 Word/Excel 中复制后重试。');
  }
  const added = await addPhotoFiles(key, blobs);
  if (added) toast('已从剪贴板添加照片，可继续 Ctrl+V 或保存');
}
let sequence = 0;
function finding() {
  const key = 'f' + ++sequence,
    d = $('[name=checked]').value || D.today;
  $('#findings').insertAdjacentHTML(
    'beforeend',
    `<div class="finding" data-key="${key}"><div class="row"><h3>现场隐患</h3>${link('移除', 'removeFind:' + key, 'trash-2')}</div>
 ${field('问题描述与整改要求', 'text', '', { type: 'area', required: true, placeholder: '描述发现的问题、具体位置及整改要求（最多 6 行）', attrs: 'maxlength="2000"' })}
 ${field('整改期限', 'due', plusDays(d, 7), { type: 'date', required: true })}
 <div class="label">整改前照片（0–4 张，可不传）</div>${uploader(key)}</div>`,
  );
}
function parseProblems(raw) {
  return raw.split(/\r\n?|\n/).map(s=>s.trim()).filter(Boolean);
}
function numberProblems(){
  const cards = $$('.finding');
  cards.forEach((el,i)=>$('h3',el).textContent='现场隐患 '+(i+1));
  $('#problemCount').textContent='预览共 '+cards.length+' 条，可逐条修改或移除';
}
function parseBatch(){
  const raw = $('#batchText'), lines = parseProblems(raw.value);
  if(!lines.length) return toast('请先粘贴问题',true);
  const clean = $('#clean');
  clean.checked=false;
  toggleClean();
  const first = $('.finding');
  for(const line of lines){
    let card = first;
    if($('[name=text]',first).value.trim() || uploads[first.dataset.key].length){
      finding();
      card = $('#findings').lastElementChild;
    }
    const input = $('[name=text]',card);
    input.value=line;

  }
  const inputs = $$('#findings [name=text]');
  const heights = inputs.map(el=>el.scrollHeight);
  inputs.forEach((el,i)=>el.style.height=(heights[i]+6)+'px');
  raw.value='';
  $('#dialog').dataset.batch='1';
  $('#dialog [type=submit]').textContent='确认批量导入';
  numberProblems();
  draftChanged();
  toast('识别 '+lines.length+' 条，请核对后提交');
}
function inspect(v, p) {
  // 检查日期默认取检查计划里设置的日期；计划日期晚于今天时不加 max，由服务端提示不能晚于今天。
  const planDate = L[v.plan]?.date <= D.today ? L[v.plan].date : D.today;
  modal(
    '现场检查',
    intro(p, p.address) +
      `<div class="hint" id="draftInfo" role="status">正在读取本机草稿…</div><div class="fields">${field('检查日期', 'checked', planDate, { type: 'date', required: true, attrs: planDate <= D.today ? 'max="' + D.today + '"' : '' })}${field('检查人', 'inspector', v.inspector, { required: true })}
 ${['安全生产教育培训', '现场制度与执行情况'].map((t, j) => field(t, j ? 'duty' : 'training', '', { type: 'select', list: ['未评估', '符合要求', '不符合要求', '不适用'] })).join('')}${field('备注', 'note', '', { span: true })}</div>
 <details><summary>批量导入</summary><p>每行一条，忽略空行。解析后追加到下方，确认批量导入将同时提交本次检查及全部隐患。</p>
 <label class="field"><textarea id="batchText" rows="6" placeholder="在此粘贴多行问题"></textarea></label>
 ${btn('解析问题','parseBatch','check')}</details><p id="problemCount" role="status"></p>
 <label class="pick"><input type="checkbox" id="clean">本次检查未发现隐患</label><div id="findings"></div>${btn('添加另一条隐患', 'addFinding', 'plus', 'btn dashed')}`,
    submitBtn('保存检查'),
    async (form, data) => {
      const details = {
        checked: data.checked,
        inspector: data.inspector,
        training: data.training,
        duty: data.duty,
        note: data.note,
        no_issues: $('#clean').checked,
        issues: [],
      };
      const fd = new FormData();
      if (!details.no_issues)
        for (let el of $$('.finding')) {
          let arr = uploads[el.dataset.key];
          details.issues.push({
            text: $('[name=text]', el).value,
            due: $('[name=due]', el).value,
            count: arr.length,
          });
          arr.forEach((x) => fd.append('files', x.file));
        }
      fd.append('details', JSON.stringify(details));
      if($('#batchText').value.trim()) throw Error('请先解析问题或清空粘贴框');
      const count = details.issues.length, batch = form.dataset.batch;
      if(batch){
        if(!count && $('.finding')) throw Error('请取消“未发现隐患”后再提交');
        const bad = details.issues.findIndex(i=>!i.text.trim() || i.text.length>2000 || /[\r\n]/.test(i.text));
        if(bad>=0) throw Error('第 '+(bad+1)+' 条须为非空单行、最多 2000 字，本次未导入 '+count+' 条');
        if(!confirm('确认提交本次检查并登记 '+count+' 条隐患？提交后不能重复登记。')) return;
      }
      try {
        await request('/visits/' + v.id + '/inspect', fd);
      } catch(e){
        throw Error((batch?'本批 '+count+' 条未确认成功，请核对检查记录。':'')+e.message);
      }
      draftSession?.close(true);
      return async () => {
        await refresh();
        showPlan(v.plan);
        toast((batch?'成功导入 '+count+' 条，':'')+'检查记录已保存' + (fd.getAll('files').length ? '，照片已备份' : ''));
      };
    },
    true,
    () => showPlan(v.plan),
  );
  finding();
  startDraft(v);
}
function tiles(arr) {
  return `<div class="tiles">${arr.map((f) => `<button type="button" data-act="photo:${f.id}"><img loading="lazy" src="${url(f.id, true)}" alt="${f.stage}"><small>${f.stage} · ${f.day}</small></button>`).join('')}</div>`;
}
function album(id) {
  const p = P[id],
    arr = p.photos.filter((f) => currentPage() !== 'photos' || photoMatch(f));
  modal(
    '项目照片档案',
    intro(p, '共 ' + arr.length + ' 张') +
      [...new Set(arr.map((f) => f.day))]
        .sort()
        .reverse()
        .map(
          (day) =>
            `<h3>${day}</h3>${[...new Set(arr.filter((f) => f.day === day).map((f) => f.issue))].map((iid) => `<div class="row">${link(esc(I[iid].text), 'issue:' + iid)}</div>${tiles(arr.filter((f) => f.day === day && f.issue === iid))}`).join('')}`,
        )
        .join(''),
    btn('下载项目照片', 'projectzip:' + p.id, 'download', 'btn primary'),
    null,
    true,
  );
}
function showPhoto(fid) {
  const f = D.photos.find((p) => p.id === fid);
  $('#light')?.remove();
  document.body.insertAdjacentHTML(
    'beforeend',
    `<div id="light"><div class="viewer"><div>${esc(P[f.project].name)} · ${f.stage} ${f.day}</div><img src="${url(fid)}" alt="照片原图"><div class="row">${btn('关闭', 'hidePhoto', 'x')}<a class="btn" href="${url(fid)}?download=true">${icon('download')}下载原图</a></div></div></div>`,
  );
}
function timeline(i) {
  return `<details><summary>跟踪记录（${i.events.length}）</summary>${i.events
    .slice()
    .reverse()
    .map((e) => `<div class="event"><b>${e.action}</b><small>${e.time}</small><p>${esc(e.note)}</p></div>`)
    .join('')}</details>`;
}
function showIssue(id) {
  const i = I[id],
    p = P[i.project],
    v = V[i.visit],
    waiting = isOpen(i),
    review = i.status === '待复核';
  const before = tiles(i.photos.filter((f) => !f.revision));
  const after = i.revision
    ? `<div><h3>${waiting ? '上次反馈（已退回）' : '整改后'}</h3><p>${esc(i.feedback)}</p>${tiles(i.photos.filter((f) => f.revision === i.revision))}</div>`
    : '';
  modal(
    waiting ? '录入整改反馈' : review ? '整改复核' : '整改详情',
    `
 ${intro(p, '检查日期 ' + v.checked + ' · 整改期限 ' + i.due)}
 <div class="row">${badge(i.status)}<span class="spacer"></span>${waiting ? link('修改问题或期限', 'change:' + id, 'pencil') : ''}${link('修改整改前照片', 'beforephotos:' + id, 'images')}${link('导出照片表', 'issuedocx:' + id, 'file-text')}</div>
 <div class="${after ? 'fields' : ''}"><div><h3>整改前</h3><p>${esc(i.text)}</p>${before}</div>${after}</div>
 ${waiting && i.revision ? '<div class="hint">退回原因：' + esc(i.events.findLast((e) => e.action === '复核退回')?.note) + '</div>' : ''}
 ${timeline(i)}
 ${waiting ? `<div class="fields">${field('反馈日期', 'day', D.today, { required: true, type: 'date', attrs: 'min="' + v.checked + '" max="' + D.today + '"' })}${field('整改说明', 'note', '', { type: 'area', span: true, required: true, placeholder: '填写收到的整改措施和完成情况（最多 6 行）' })}</div><div class="label">整改后照片 <b>*</b>（1–4 张）</div><div id="feedbackUpload"></div><label class="pick finishPick"><input type="checkbox" id="finishNow"><span>已核对说明和照片，直接完成整改</span></label>` : review ? field('复核意见', 'note', '', { type: 'area', placeholder: '退回时请填写原因，复核通过时选填' }) : '<div class="hint">已于 ' + i.closed + ' 复核通过</div>'}`,
    waiting
      ? btn('催办', 'remind:' + id, 'bell') +
          '<button class="btn primary" type="submit">提交反馈，等待复核</button>' +
          btn('删除隐患', 'delissue:' + id, 'trash-2', 'btn danger')
      : review
        ? btn('退回补充', 'reject:' + id, 'undo-2') +
          '<button class="btn primary" type="submit">确认整改完成</button>' +
          btn('删除隐患', 'delissue:' + id, 'trash-2', 'btn danger')
        : btn('查看照片档案', 'album:' + p.id, 'images') +
          btn('删除隐患', 'delissue:' + id, 'trash-2', 'btn danger'),
    async (form, data) => {
      if (waiting) {
        if (!uploads.after.length) throw Error('请添加 1 至 4 张整改后照片');
        const fd = new FormData(form);
        uploads.after.forEach((x) => fd.append('files', x.file));
        const finish = !!$('#finishNow')?.checked;
        if (finish) fd.append('finish', '1');
        const r = await request('/issues/' + id + '/feedback', fd);
        return async () => {
          await refresh();
          if (r.state === '已整改') return toast('已保存整改说明和照片，并列为「已整改」');
          showIssue(id);
          toast('已备份反馈照片，请复核');
        };
      }
      if (review) {
        await issueAction(i, '通过', data.note);
        return async () => {
          await refresh();
          toast('已完成整改，统计已更新');
        };
      }
    },
    true,
  );
  if (waiting) $('#feedbackUpload').innerHTML = uploader('after');
}
function issueAction(i, action, note, due = '') {
  return request('/issues/' + i.id + '/action', { action, note, due, revision: i.revision });
}
function changeIssue(id) {
  const i = I[id];
  modal(
    '修改隐患',
    field('问题描述', 'note', i.text, { type: 'area', required: true }) +
      field('整改期限', 'due', i.due, {
        type: 'date',
        required: true,
        attrs: 'min="' + V[i.visit].checked + '"',
      }),
    submitBtn('保存修改'),
    async (form, data) => {
      await issueAction(i, '修改', data.note, data.due);
      return async () => {
        await refresh();
        showIssue(id);
        toast('隐患已更新');
      };
    },
    false,
    () => showIssue(id),
  );
}
function editBeforePhotos(id) {
  const i = I[id],
    p = P[i.project],
    photos = i.photos.filter((f) => !f.revision);
  modal(
    '修改整改前照片',
    intro(p, i.text) +
      `<div class="hint">可移除已有照片或补充新照片，每条隐患整改前照片最多 4 张（可以为 0 张）。保存后立即生效并写入跟踪记录；移除的照片可从回收站恢复。</div>
 <div class="photoEditGrid" id="beforeEditList"></div>
 <div class="label">补充照片（还可添加 <b id="beforeEditMore">0</b> 张）</div>
 <div id="beforeEditUpload"></div>
 <div class="hint" id="beforeEditHint"></div>`,
    submitBtn('保存照片修改'),
    async () => {
      if (!beforeEdit) return;
      const keep = photos.filter((f) => beforeEdit.keep.has(f.id)).map((f) => f.id),
        added = uploads.edit || [];
      if (keep.length + added.length > 4) throw Error('每条隐患的整改前照片最多 4 张，请移除部分照片后再保存');
      if (keep.length === photos.length && !added.length) throw Error('照片没有变化，无需保存');
      const fd = new FormData();
      fd.append('keep', keep.join(','));
      added.forEach((x) => fd.append('files', x.file));
      await request('/issues/' + id + '/before-photos', fd, 'PUT');
      return async () => {
        await refresh();
        showIssue(id);
        toast('整改前照片已更新');
      };
    },
    true,
    () => showIssue(id),
  );
  beforeEdit = { id, keep: new Set(photos.map((f) => f.id)) };
  $('#beforeEditUpload').innerHTML = uploader('edit');
  renderBeforeEdit();
}
function renderBeforeEdit() {
  if (!beforeEdit) return;
  const i = I[beforeEdit.id],
    photos = i.photos.filter((f) => !f.revision);
  if (!$('#beforeEditList')) return;
  $('#beforeEditList').innerHTML = photos.length
    ? photos
        .map(
          (f) => `<div class="${beforeEdit.keep.has(f.id) ? '' : 'removed'}"><img src="${url(f.id, true)}" alt="整改前照片">
 <button type="button" class="btn ${beforeEdit.keep.has(f.id) ? 'danger' : ''}" data-act="toggleBefore:${f.id}">${beforeEdit.keep.has(f.id) ? '移除' : '恢复保留'}</button></div>`,
        )
        .join('')
    : '<p class="muted">当前没有整改前照片，可在下方补充。</p>';
  const kept = beforeEdit.keep.size,
    pending = (uploads.edit || []).length,
    more = Math.max(0, 4 - kept - pending);
  if ($('#beforeEditMore')) $('#beforeEditMore').textContent = more;
  if ($('#beforeEditHint'))
    $('#beforeEditHint').textContent = `原有 ${photos.length} 张，保留 ${kept} 张，本次新增 ${pending} 张；合计 ${kept + pending} 张（上限 4 张）。`;
}
function deleteIssue(id) {
  const i = I[id],
    p = P[i.project],
    n = i.photos.length;
  modal(
    '删除隐患',
    `<div class="hint warn">${icon('alert', 18)}<span>将移至回收站：项目「${esc(p.name)}」下的这条隐患及其 ${n} 张照片（原图和备份副本）、催办与跟踪记录。检查记录本身保留；若这是本次检查的唯一隐患，检查结果将变为“未发现隐患”。可从回收站恢复。</span></div>
 <div class="kv"><span>隐患内容</span><div>${esc(i.text)}</div></div>
 <div class="kv"><span>当前状态</span><div>${esc(i.status)} · 整改期限 ${esc(i.due)}</div></div>`,
    submitBtn('确认删除'),
    async () => {
      const r = await request('/issues/' + id, undefined, 'DELETE');
      return async () => {
        await refresh();
        toast('已删除隐患' + (r.photos ? `及 ${r.photos} 张照片` : ''));
      };
    },
  );
}
function remind(id,grouped=false) {
  const i=I[id], p=P[i.project], all=D.issues.filter(j=>j.project===i.project && isOpen(j));
  const list=grouped?all:[i];
  const msg=`${p.contact || '负责人'}您好！${p.name} 有以下 ${list.length} 项待整改：\n`+
    list.map((j,k)=>`${k+1}. ${V[j.visit].checked} 检查：${j.text}（期限 ${j.due}${j.status==='已逾期'?'，已逾期':''}）`).join('\n')+
    '\n请逐项反馈整改说明和整改后照片，谢谢。';
  modal(
    '催办整改',
    intro(p, [p.contact || '未填写联系人', p.phone || '未填写电话'].join(' · ')) +
      (all.length>1?btn(grouped?'只催办原来这一项':'合并催办本项目全部 '+all.length+' 项',(grouped?'remind:':'groupRemind:')+id):'')+
      field('催办内容', 'note', msg, { type: 'area', required: true, attrs: 'style="min-height:145px"' }) +
      `<div class="row">${link('复制催办内容', 'copy', 'copy')}${p.phone ? `<a class="link" href="tel:${esc(p.phone.replace(/[^+\d]/g, ''))}">${icon('phone')}拨打电话</a>` : ''}</div>
 <div class="hint">请复制内容发送给联系人，或电话沟通后登记。本操作只记录催办时间和内容，不会自动发送消息。</div>` +
      (grouped?'':timeline(i)),
    submitBtn('已联系，登记 '+list.length+' 项催办'),
    async (form, data) => {
      await request('/projects/'+p.id+'/remind',{ids:list.map(j=>j.id),note:data.note});
      return async () => {
        await refresh();
        toast('已登记 '+list.length+' 项催办记录');
      };
    },
  );
}
function notifications() {
  const content = [
    ['已逾期', D.issues.filter((i) => i.status === '已逾期')],
    ['今天起 3 天内到期', D.issues.filter(soon)],
    ['待复核', D.issues.filter((i) => i.status === '待复核')],
  ];
  modal(
    '到期与复核提醒',
    content
      .map(
        ([title, arr]) =>
          `<h3>${title}（${arr.length}）</h3>${arr.map((i) => line(P[i.project].name, i.due + ' · ' + i.text, (isOpen(i) ? 'remind:' : 'issue:') + i.id, i.status)).join('') || '<p class="muted">暂无待办</p>'}`,
      )
      .join(''),
    btn('查看全部待办', 'allpending', 'clipboard-check', 'btn primary'),
  );
}
function exportDialog() {
  const apply = currentPage() === 'reports';
  let initial = apply ? filters : {};
  modal(
    '导出报表',
    `<div class="fields">
 ${field('文件类型', 'format', 'Excel 巡检整改台账', { type: 'select', span: true, list: ['Excel 巡检整改台账', 'Word 整改照片表'] })}
 ${field('每页行数（仅 Word）', 'rows_per_page', '3', { type: 'number', placeholder: '默认 3', attrs: 'min="1" max="9" step="1"' })}
 ${field('起始检查日期', 'start', initial.start || '', { type: 'date' })}${field('截止检查日期', 'end', initial.end || '', { type: 'date' })}
 ${field('项目类型', 'kind', initial.kind, { type: 'select', list: ['全部类型', ...kinds] })}
 <div class="field span"><span>检查计划（不勾选=全部计划，可多选合并导出）</span><div class="checkList">${
   D.plans.map(
     (l) =>
       `<label><input type="checkbox" name="planPick" value="${l.id}"><span>${esc(l.title)}</span><small>${fmt(l.date)} · ${esc(l.inspector)}</small></label>`,
   ).join('') || '<span class="muted">暂无检查计划</span>'
 }</div></div>
 <label class="field span"><span>项目</span><input name="projectName" list="projects" placeholder="全部项目，输入名称筛选"><datalist id="projects">${D.projects.map((p) => `<option value="${esc(p.name)}"></option>`).join('')}</datalist></label></div>
 <div class="hint">日期留空表示不限。检查计划可勾选多个，按列表顺序合并导出到同一个文件。Excel 含统计汇总、项目台账、检查记录、整改明细和跟踪记录。Word 按 A4 固定三列排版：项目名称、整改前照片（问题描述+照片）、整改后照片（整改说明+照片）；默认每页 3 行，每格最多 4 张照片，题注最多 6 行，未反馈的整改后栏只显示“未反馈”。列宽、行高等高级版式参数可在调用接口时传入，详见“接口与使用说明”。</div>`,
    submitBtn('生成并下载'),
    async (form, data) => {
      const { format, projectName, kind, rows_per_page, ...args } = data;
      if (projectName) {
        const p = D.projects.find((p) => p.name === projectName.trim());
        if (!p) throw Error('请选择完整的项目名称');
        args.project = p.id;
      }
      if (kinds.includes(kind)) args.kind = kind;
      const chosenPlans = $$('#dialog [name=planPick]:checked').map((x) => x.value);
      if (chosenPlans.length) args.plans = chosenPlans.join(',');
      if (format.startsWith('Word') && rows_per_page.trim()) args.rows_per_page = rows_per_page.trim();
      await saveFile(format.startsWith('Word') ? 'docx' : 'xlsx', args);
      return () => {};
    },
  );
}
function backupDialog() {
  modal(
    '数据与照片备份',
    `<div class="hint">${spaceName()} · ${D.projects.length} 个项目 · ${D.photos.length} 张原图</div><h3>自动备份</h3>
 <p>完整备份包含回收站。上传时按项目、检查或反馈日期、隐患编号和整改阶段保存原图及副本。文件名包含上传时间和唯一编号。重复反馈会保留历史照片。</p>
 <p>${D.external ? '已配置自定义备份目录。' : '默认副本与原图位于同一台设备。请定期下载完整备份到其他设备或网盘。'}</p>
 <h3>完整备份</h3><p>包含当前空间的台账数据库和全部原图。请妥善保管，恢复方法见随程序提供的使用说明。</p>`,
    btn('下载完整备份 ZIP', 'fullzip', 'download', 'btn primary'),
  );
}
function settings() {
  modal(
    '接口与使用说明',
    `<h3>工作空间</h3><p>示例空间使用虚构项目和演示照片。正式空间独立保存实际业务记录。请在右上角切换。</p>
 <h3>外部系统接入</h3><p>REST API · ${D.secure ? '已启用访问密钥' : '未配置访问密钥，限本机或受保护环境使用'}</p><code>GET ${api()}/state</code>
 <p>读取台账、检查计划、整改状态、照片和催办记录。写入接口支持导入项目、下达计划、上传照片与复核。配置 INSPECT_KEY 后，接口使用 Bearer 密钥。</p>
 <a class="link" target="_blank" href="/openapi.json">查看 OpenAPI 定义 ${icon('external-link', 15)}</a>
 <h3>到期推送</h3><p>${D.webhook ? '已启用，每日 9 点后推送到期和逾期未反馈的隐患。' : '未开启。当前可在提醒中心查看并手动催办。正式空间可在服务端设置 INSPECT_WEBHOOK，向指定 HTTPS 接口推送到期清单。'}</p>
 <h3>照片备份</h3><p>在服务端通过 INSPECT_BACKUP 指定独立磁盘或同步盘目录。详细步骤见程序包内的使用说明。</p>`,
    btn('数据备份', 'backup', 'database-backup'),
  );
}
function account() {
  const m = $('#menu');
  m.innerHTML = `<div class="menu"><div class="menuTitle">切换工作空间</div>
 ${['demo', 'work'].map((k) => btn((k === 'demo' ? '示例空间' : '正式空间') + (k === space ? icon('check', 15) : ''), 'space:' + k, k === 'demo' ? 'flask-conical' : 'briefcase-business', 'menuBtn ' + (k === space ? 'accent' : ''))).join('')}
 <hr>${btn('备份与恢复','vault','database-backup','menuBtn')}${btn('手机设备连接','devices','settings','menuBtn')}${btn('回收站（'+D.recycled.length+'）','trash','trash-2','menuBtn')}${btn('数据与照片备份', 'backup', 'database-backup', 'menuBtn')}${btn('接口与使用说明', 'settings', 'settings', 'menuBtn')}</div>`;
}
function queryDates() {
  return { start: filters.start || '', end: filters.end || '' };
}
function photoQuery(id = '') {
  return {
    project: id,
    ...(currentPage() === 'photos'
      ? {
          ...queryDates(),
          stage: filters.stage === '全部照片' ? '' : filters.stage || '',
          search: id ? '' : filters.search || '',
        }
      : {}),
  };
}
async function act(a) {
  const [type, k, z] = a.split(':'),
    id = Number(k);
  if (nav.some((n) => n[0] === type)) return go(type);
  switch (type) {
    case 'tab':
      filters[k] = z;
      page = 1;
      $$('[data-tab="' + k + '"] button').forEach((b) => b.classList.toggle('active', b.textContent === z));
      return redraw();
    case 'late':return go('issues',{status:'已逾期'});
    case 'reviewNow':return go('issues',{status:'待复核'});
    case 'vault':return vaultDialog(); case 'devices':return deviceDialog(); case 'account':
      return account();
    case 'space':
      if (space === k) return;
      busy=true;
      try {await refresh(k)} finally {busy=false}
      scrollTo(0, 0);
      return toast('已切换到' + spaceName());
    case 'settings':
      return settings();
    case 'notifications':
      return notifications();
    case 'backup':
      return backupDialog();
    case 'fullzip':
      return saveFile('backup');
    case 'close':
      return closeModal();
    case 'back':
      return modalBack?.();
    case 'newproj':
      return projectForm();
    case 'project':
      return showProject(id);
    case 'edit':
      return projectForm(id);
    case 'clear':
      selected.clear();
      return projectList();
    case 'selectall':
      selected = new Set([...selected,...filteredProjects]);
      return projectList();
    case 'delselected':
      if (!selected.size) return;
      const visible=new Set(filteredProjects);
      const subset=[...selected].filter(pid=>visible.has(pid));
      if(subset.length!==selected.size) return toast('所选项目中有些已被筛选隐藏。请先清空选择，再勾选要删除的项目。',true);
      return deleteDialog(subset);
    case 'delproj':
      return deleteDialog([id]);
    case 'undoimport':
      if (lastImport) return deleteDialog(lastImport.ids, true);
      return;
    case 'dismissimport':
      lastImport = null;
      return render();
    case 'newplan':
      return newPlan();
    case 'single':
      return newPlan([id]);
    case 'clearPick':
      pickedOrder = [...requiredOrder];
      picked = new Set(pickedOrder);
      return pickList();
    case 'pickup':
      if (id > 0 && id < pickedOrder.length) {
        [pickedOrder[id - 1], pickedOrder[id]] = [pickedOrder[id], pickedOrder[id - 1]];
        pickList();
      }
      return;
    case 'pickdown':
      if (id >= 0 && id < pickedOrder.length - 1) {
        [pickedOrder[id], pickedOrder[id + 1]] = [pickedOrder[id + 1], pickedOrder[id]];
        pickList();
      }
      return;
    case 'pickremove':
      picked.delete(id);
      pickedOrder = pickedOrder.filter((x) => x !== id);
      return pickList();
    case 'editplan':
      return newPlan(
        L[id].visits.map((v) => v.project),
        id,
      );
    case 'plan':
      return showPlan(id);
    case 'delplan':
      return deletePlanDialog([id]);
    case 'delplansel':
      if (!planChosen.size) throw Error('请先勾选要删除的检查计划');
      return deletePlanDialog([...planChosen]);
    case 'visit':
      return visit(id);
    case 'draftTools': return draftTools(); case 'fieldImport': return fieldDialog(); case 'exportField': return exportField(); case 'annual': return batchAnnual();
    case 'parseBatch': return parseBatch();
    case 'addFinding':
      draftChanged();
      finding();
      if($('#dialog').dataset.batch) numberProblems();
      return $('.body').scrollTo({ top: $('.body').scrollHeight, behavior: 'smooth' });
    case 'removeFind':
      if(!confirm('确认移除此条隐患及其待上传照片？')) return;
      draftChanged();
      $('[data-key="' + k + '"]').remove();
      if($('#dialog').dataset.batch) numberProblems();
      if (!$('.finding')) {
        $('#clean').checked = true;
        toggleClean();
      }
      return;
    case 'remove':
      uploads[k].splice(+z, 1);
      return previewPics(k);
    case 'photo':
      return showPhoto(id);
    case 'hidePhoto':
      return $('#light').remove();
    case 'issue':
      return showIssue(id);
    case 'beforephotos':
      return editBeforePhotos(id);
    case 'delissue':
      return deleteIssue(id);
    case 'toggleBefore': {
      if (!beforeEdit) return;
      const adding = !beforeEdit.keep.has(id);
      if (adding && beforeEdit.keep.size + (uploads.edit?.length || 0) >= 4) {
        throw Error('再加上这张会超过 4 张上限，请先移除待上传的新照片');
      }
      if (adding) beforeEdit.keep.add(id);
      else beforeEdit.keep.delete(id);
      return renderBeforeEdit();
    }
    case 'paste':
      return pasteFromClipboard(k);
    case 'change':
      return changeIssue(id);
    case 'trash': return recycleDialog();
    case 'restore': return restoreDialog(id);
    case 'groupRemind': return remind(id,true);
    case 'remind':
      return remind(id);
    case 'copy': {
      const msg = $('[name=note]');
      msg.select();
      try {
        await navigator.clipboard.writeText(msg.value);
      } catch {
        if (!document.execCommand('copy')) throw Error('内容已选中，请手动复制');
      }
      return toast('已复制催办内容');
    }
    case 'reject': {
      const note = $('[name=note]').value.trim();
      if (!note) throw Error('请先填写退回原因');
      await issueAction(I[id], '退回', note);
      closeModal();
      await refresh();
      return toast('已退回，等待重新反馈');
    }
    case 'allpending':
      return go('issues', { status: '待处理' });
    case 'pending':
      return go('issues', { status: '未反馈' });
    case 'finished':
      return go('issues', { status: '已整改' });
    case 'byStatus':
      return go('issues', {
        status: k,
        kind: $('[data-filter=chart]').value === '全部项目' ? '全部类型' : $('[data-filter=chart]').value,
      });
    case 'openplans':
      return go('plans', { status: '未完成' });
    case 'prev':
    case 'next':
      page += type === 'prev' ? -1 : 1;
      redraw();
      return scrollTo(0, 0);
    case 'reset':
      return go(currentPage());
    case 'export':
      return exportDialog();
    case 'word':
      return saveFile('docx', { project: id, ...queryDates() });
    case 'issuedocx':
      return saveFile('docx', { issue: id });
    case 'planxlsx':
    case 'plandocx':
      return saveFile(type.slice(4), { plan: id });
    case 'plansexport': {
      const ids = D.plans.filter((l) => planChosen.has(l.id)).map((l) => l.id);
      if (!ids.length) throw Error('请先勾选要合并导出的检查计划');
      return saveFile('docx', { plans: ids.join(',') });
    }
    case 'planClear':
      planChosen.clear();
      planList();
      renderPlanSelection();
      return;
    case 'import':
      return importDialog();
    case 'reloadledger': await refresh();toast('台账已刷新，共 '+D.projects.length+' 个项目');return;
    case 'template':
      return saveFile('template');
    case 'album':
      return album(id);
    case 'projectzip':
      return saveFile('zip', photoQuery(id));
    case 'zip':
      if (!$('.albums')) throw Error('当前没有可下载的照片');
      return saveFile('zip', photoQuery());
  }
}
document.addEventListener('click', async (e) => {
  const t = e.target;
  if (busy) {
    if (t.closest('button')) e.preventDefault();
    return;
  }
  if (t.id === 'light') return t.remove();
  const btn = t.closest('[data-act]');
  const hadMenu = !!$('.menu');
  $('#menu').innerHTML = '';
  if (!btn || t.closest('input,select,textarea,label,a')) return;
  if (btn.dataset.act === 'account' && hadMenu) return;
  try {
    await act(btn.dataset.act);
  } catch (e) {
    toast(e.message, true);
  }
});
function toggleClean() {
  const clean = $('#clean').checked;
  $('#findings').hidden = clean;
  $('[data-act=addFinding]').hidden = clean;
  $$('#findings input,#findings textarea').forEach((el) => (el.disabled = clean));
  if (!clean && !$('.finding')) finding();
}
document.addEventListener('change', async (e) => {
  const t = e.target;
  if(t.id==='finishNow') $('#dialog [type=submit]').textContent=t.checked?'确认已核对，直接完成整改':'提交反馈，等待复核';
  if(t.name==='checked' && t.value) $$('.finding [name=due]').forEach(el=>{el.min=t.value;if(!el.dataset.edited)el.value=plusDays(t.value,7)});
  if(t.name==='due')t.dataset.edited='1';
  if(t.id==='clean'){
    if(t.checked && $$('.finding').some(f=>$('[name=text]',f).value.trim() || uploads[f.dataset.key]?.length) && !confirm('已填写隐患或选择照片。勾选无隐患后，这些内容将不会提交。确认勾选吗？'))t.checked=false;
    return toggleClean();
  }
  if ('pagesize' in t.dataset) {
    pageSize = Math.max(10, +t.value || 50);
    localStorage.inspectPageSize = pageSize;
    page = 1;
    return redraw();
  }
  if ('pagejump' in t.dataset) {
    const n = Math.max(1, Math.min(pageInfo.n, Math.round(+t.value) || 1));
    if (n !== page) {
      page = n;
      redraw();
      scrollTo(0, 0);
    } else t.value = page;
    return;
  }
  if ('planPick' in t.dataset) {
    const id = +t.dataset.planPick;
    if (t.checked) planChosen.add(id);
    else planChosen.delete(id);
    return renderPlanSelection();
  }
  if (t.dataset.pick) {
    const all = t.dataset.pick === 'all';
    const boxes = all ? $$('[data-pick]:not([data-pick=all])') : [t];
    for (const b of boxes) {
      if (b.disabled) continue;
      const id = +b.dataset.pick;
      if (t.checked) {
        picked.add(id);
        if (!pickedOrder.includes(id)) pickedOrder.push(id);
      } else {
        picked.delete(id);
        pickedOrder = pickedOrder.filter((x) => x !== id);
      }
    }
    return pickList();
  }
  if (t.dataset.select) {
    const boxes = t.dataset.select === 'all' ? $$('[data-select]:not([data-select=all])') : [t];
    for (let b of boxes) if (!b.disabled) t.checked ? selected.add(+b.dataset.select) : selected.delete(+b.dataset.select);
    return projectList();
  }
  if (t.type === 'file' && t.closest('.uploader')) {
    const key = t.closest('.uploader').dataset.upload,
      files = [...t.files];
    t.value = '';
    if (files.length) await addPhotoFiles(key, files);
  }
});
document.addEventListener('input', (e) => {
  const t = e.target,
    k = t.dataset.filter;
  if (!k) return;
  if (k.startsWith('pick')) return pickList();
  if (k === 'planSearch')
    return $$('#visits .line').forEach((b) => (b.hidden = !includes(b.textContent, t.value)));
  if (k === 'chart') return chart();
  filters[k] = t.value;
  page = 1;
  redraw();
});
function clipboardImageFiles(cd) {
  if (!cd) return [];
  const out = [];
  const ok = (f) => f && (f.type.startsWith('image/') || /\.(jpe?g|png|webp|bmp|gif)$/i.test(f.name || ''));
  for (const f of cd.files || []) if (ok(f)) out.push(f);
  if (!out.length && cd.items)
    for (const it of cd.items) {
      if (it.kind === 'file' && (it.type.startsWith('image/') || !it.type)) {
        const f = it.getAsFile();
        if (ok(f)) out.push(f);
      }
    }
  return out.filter((f, idx, arr) => arr.indexOf(f) === idx);
}
document.addEventListener('paste', async (e) => {
  if (!$('#dialog')) return;
  const key = activeUploaderKey();
  if (!key || !uploads[key]) return;
  const files = clipboardImageFiles(e.clipboardData);
  let blobs = null;
  if (!files.length) {
    const html = e.clipboardData?.getData('text/html') || '';
    if (!/data:image\//i.test(html)) return;
    blobs = await blobsFromHtml(html);
    if (!blobs.length) return;
  }
  e.preventDefault();
  try {
    const n = await addPhotoFiles(key, files.length ? files : blobs);
    if (n) toast(`已从剪贴板粘贴 ${n} 张照片，可继续粘贴或保存`);
  } catch (err) {
    toast(err.message || '粘贴照片失败', true);
  }
});
document.addEventListener('click', (e) => {
  const f = e.target.closest?.('.finding');
  if (f) activeUploader = f.dataset.key;
  const u = e.target.closest?.('.uploader');
  if (u) activeUploader = u.dataset.upload;
}, true);
document.addEventListener('focusin', (e) => {
  const f = e.target.closest?.('.finding');
  if (f) activeUploader = f.dataset.key;
  const u = e.target.closest?.('.uploader');
  if (u) activeUploader = u.dataset.upload;
});
document.addEventListener('keydown', (e) => {
  if(e.key==='Enter' && e.target.matches('[data-pagejump]')){e.preventDefault(); e.target.blur(); return}
  if (e.key === 'Escape' && !$('#reauth')) {
    if ($('#light')) $('#light').remove();
    else {
      closeModal();
      $('#menu').innerHTML = '';
    }
  }
});
setInterval(() => {
  if (!document.hidden && !busy && !reconnectTimer && D && !$('#dialog') && (currentPage() === 'home' || D.today !== currDate())) refresh().catch(() => {});
}, 60000);
refresh().catch((e) => {
  $('#main').innerHTML = empty(esc(e.message)) + btn('重新加载', 'retry', 'refresh-cw');
  $('[data-act=retry]').onclick = () => location.reload();
});

async function exportField(){
 const data=await request('/field');
 const a=document.createElement('a');
 a.href=URL.createObjectURL(new Blob([JSON.stringify(data)],{type:'application/json'}));
 a.download='项目台账_'+D.today+'.json';a.click();
 setTimeout(()=>URL.revokeObjectURL(a.href),30000)
}
function fieldDialog(){
 let packet,preview;
 modal('手机数据导入',
 '<p>在手机「我的」导入项目文件，完成检查后把 ZIP 传回本机。每次现场检查将单独建立计划。</p>'+
 '<label class="field" id="fieldDrop" style="position:relative;cursor:pointer;padding:20px;border:2px dashed #94baca;border-radius:14px">选择或拖入 ZIP 文件<input id="packet" style="position:static;opacity:1;display:block;width:100%;height:auto" type="file" accept=".zip"></label><div id="summary"></div>',
 submitBtn('预览数据'),async form=>{
 if(!packet)throw Error('请选择手机导出的 ZIP');
 const fd=new FormData();fd.append('file',packet);
 if(!preview){
 preview=await request('/field',fd);
 $('#summary').innerHTML=preview.rows.map((r,i)=>{
 const missing=r.status==='项目缺失',blocked=r.status!=='可导入'&&r.status!=='重复';
 return '<section class="finding"><b>'+esc(r.name)+' · '+esc(r.status)+'</b><p>'+esc(r.day)+' · '+esc(r.inspector)+' · 问题 '+r.issues+' 条 · 照片 '+r.photos+' 张</p><small>'+esc(r.id)+'</small>'+
 (r.target&&r.target!==r.name?'<p>当前项目名称：'+esc(r.target)+'</p>':'')+
 (missing?'<label class="field">手动匹配<select id="match'+i+'"><option value="">请选择项目</option>'+D.projects.map(p=>'<option value="'+p.id+'">'+esc(p.name)+' (#'+p.id+')</option>').join('')+'</select></label>':'')+
 (blocked?'<label class="pick"><input type="checkbox" id="skip'+i+'">跳过此条，保留原始记录</label>':'')+'</section>'
 }).join('');
 $('[type=submit]',form).dataset.text='确认导入';return
 }
 const skip=[],mapping={};
 preview.rows.forEach((r,i)=>{
 if($('#skip'+i)?.checked)skip.push(r.id);
 else if($('#match'+i)?.value)mapping[r.id]=+$('#match'+i).value;
 else if($('#skip'+i))throw Error('请手动匹配缺失项目，或明确勾选跳过冲突记录');
 });
 if(!confirm('确认导入到'+spaceName()+'？手动匹配 '+Object.keys(mapping).length+' 条，跳过 '+skip.length+' 条。'))return;
 fd.append('mapping',JSON.stringify(mapping));fd.append('skip',JSON.stringify(skip));fd.append('commit','true');
 const result=await request('/field',fd);
 return async()=>{await refresh();modal('手机数据导入结果','<p>成功导入检查记录 '+result.added+' 条，整改问题 '+result.issues+' 条，照片 '+result.photos+' 张。</p><p>重复 '+result.duplicates+' 条 · 手动跳过 '+result.skipped+' 条 · 失败 0 条</p><p>请核对照片并备份，再将更新后的台账传回手机。</p>',btn('完成','close'))}
 },true);
 const drop=$('#fieldDrop');
 function choose(f){
 if(busy||!f)return;
 packet=f;preview=null;$('#summary').textContent=f.name;
 $('#dialog [type=submit]').textContent='预览数据'
 }
 $('#packet').onchange=e=>choose(e.target.files[0]);
 drop.ondragover=e=>e.preventDefault();
 drop.ondrop=e=>{e.preventDefault();choose(e.dataTransfer.files[0])}
}


