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
const kinds = ['光伏', '热泵', '其他'];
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
let space = localStorage.inspectSpace === 'work' ? 'work' : 'demo',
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
  pageSize = 12,
  filters = {},
  objectUrls = [],
  uploads = {},
  picked = new Set(),
  imported = [];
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
  timer = setTimeout(() => (t.className = ''), 3500);
}
async function request(path, body, method, download = false) {
  const multipart = body instanceof FormData;
  const r = await fetch(path === '/login' ? path : api() + path, {
    method: method || (body ? 'POST' : 'GET'),
    headers: { 'X-Inspect': '1', ...(body && !multipart ? { 'Content-Type': 'application/json' } : {}) },
    body: multipart ? body : JSON.stringify(body),
  });
  if (!r.ok) {
    if (r.status === 401 && path !== '/login') login();
    throw Error((await r.json().catch(() => ({}))).detail || '操作未成功，请检查网络或重试');
  }
  if (download) {
    const name = decodeURIComponent(r.headers.get('Content-Disposition')?.split("''")[1] || '巡检导出');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(await r.blob());
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 30000);
    return;
  }
  return r.json();
}
async function saveFile(type, args = {}) {
  const params = new URLSearchParams(Object.entries(args).filter((e) => e[1]));
  if (type === 'zip' || type === 'backup') {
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
async function refresh() {
  const d = await request('/state');
  D = d;
  P = byID(D.projects);
  V = byID(D.visits);
  L = byID(D.plans);
  I = byID(D.issues);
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
    l.status = l.done === l.total ? '已完成' : l.done || l.date <= D.today ? '进行中' : '待开始';
  }
  const order = ['进行中', '待开始', '已完成'];
  D.plans.sort(
    (a, b) =>
      order.indexOf(a.status) - order.indexOf(b.status) ||
      (a.status === '待开始' ? 1 : -1) * a.date.localeCompare(b.date) ||
      b.id - a.id,
  );
  const pending = ['已逾期', '待复核', '待整改', '已整改'];
  D.issues.sort(
    (a, b) => pending.indexOf(a.status) - pending.indexOf(b.status) || a.due.localeCompare(b.due),
  );
  D.photos.reverse();
  render();
}
function render() {
  const tab = currentPage();
  document.title = nav.find((n) => n[0] === tab)[1] + ' - 巡检通';
  $('#top').innerHTML =
    `<div class="bar"><a href="#home" class="brand"><img src="/static/logo.svg" alt="">巡检通</a>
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
  history.pushState({}, '', '#' + tab);
  render();
  scrollTo(0, 0);
}
window.addEventListener('hashchange', () => {
  if (!D) return;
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
function home() {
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
    `<section class="metrics">${cards.map(([label, n, unit, img, a, foot]) => `<button data-act="${a}" class="metric panel ${img}"><img alt="" src="/static/${img}.svg"><span>${label}</span><strong>${n}<small>${unit}</small></strong><div>${foot}</div></button>`).join('')}</section>
 <div class="overview">
 <section class="panel summary"><div class="panelHead"><h2>整改概况</h2>${drop('chart', ['全部项目', ...kinds])}</div><div id="chart"></div></section>
 <section class="panel schedule"><div class="panelHead"><h2>近期检查计划</h2>${viewall('plans')}</div>${planTable(D.plans.slice(0, 4), true)}</section>
 </div>
 <section class="panel todo"><div class="panelHead"><h2>整改待办</h2>${tabs('todo', ['全部', '已逾期', '即将到期', '待复核'])}${viewall('allpending')}</div><div id="todos"></div></section>
 ${D.projects.length ? '' : `<div class="starter">开始使用巡检通 ${btn('导入项目台账', 'import', 'upload', 'btn primary')}${btn('手动新建项目', 'newproj', 'plus')}</div>`}`;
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
 <div class="legend">${seg.map(([k, c]) => `<button class="legendRow" data-act="byStatus:${k}"><i style="background:${c}"></i><span>${k}</span><b>${s[k]}</b><span>${rate(s[k], s.total)}</span></button>`).join('')}<div class="legendRow total"><span>隐患总数</span><b>${s.total}</b><span>${s.total ? '100%' : '—'}</span></div></div>`;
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
          `<tr data-act="plan:${l.id}"><td class="strong"><div class="ellipsis" title="${esc(l.title)}">${esc(l.title)}</div></td><td>${fmt(l.date)}</td>${short ? '' : `<td>${esc(l.inspector)}</td>`}
 <td><div class="progress"><div><i style="width:${(100 * l.done) / l.total}%"></i></div>${l.done}/${l.total}</div></td><td>${badge(l.status)}</td>
 <td>${short ? icon('chevron-right', 16) : link(l.status === '已完成' ? '查看详情' : '进入检查', 'plan:' + l.id)}</td></tr>`,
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
  return `<span class="kind k${kinds.indexOf(k)}">${icon(k === '光伏' ? 'sun' : k === '热泵' ? 'waves' : 'boxes', 16)}${k}</span>`;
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
  return (
    renderTable(items.slice((page - 1) * pageSize, page * pageSize)) +
    `<div class="pager">共 ${items.length} 条 ${btn('', 'prev', 'chevron-left', 'btn', page === 1 ? 'disabled' : 'aria-label="上一页"')}<span>${page} / ${n}</span>${btn('', 'next', 'chevron-right', 'btn', page === n ? 'disabled' : 'aria-label="下一页"')}</div>`
  );
}
function projectMatch(p, q) {
  return includes([p.name, p.address, p.contact, p.phone, ...Object.values(p.extra)].join(' '), q);
}
const kindOK = (p) => !kinds.includes(filters.kind) || filters.kind === p.type;
function projects() {
  $('#main').innerHTML =
    heading(
      '项目台账',
      '共 ' + D.projects.length + ' 个项目',
      btn('下载模板', 'template', 'file-down') +
        btn('导入台账', 'import', 'upload') +
        btn('新建项目', 'newproj', 'plus', 'btn primary'),
    ) +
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
            `<tr data-act="project:${p.id}"><td><input type="checkbox" aria-label="选择${esc(p.name)}" data-select="${p.id}" ${selected.has(p.id) ? 'checked' : ''}></td><td class="strong">${esc(p.name)}</td><td>${typeTag(p.type)}</td><td>${esc(p.address) || '—'}</td><td>${esc(p.contact) || '—'}</td><td>${
              p.visits
                .map((v) => v.checked)
                .filter(Boolean)
                .sort()
                .pop() || '—'
            }</td><td>${sum(p.issues, (i) => i.status !== '已整改')}</td><td>${link('详情', 'project:' + p.id)}　${link('编辑', 'edit:' + p.id)}</td></tr>`,
        )
        .join(''),
    ),
  );
  $('#selection').innerHTML =
    (selected.size ? link('清空选择', 'clear') + '　' : '') +
    btn(
      '列入计划' + (selected.size ? ' (' + selected.size + ')' : ''),
      'newplan',
      'calendar-plus',
      'btn primary',
    );
}
function plans() {
  $('#main').innerHTML =
    heading('检查计划', '共 ' + D.plans.length + ' 个计划', createPlan()) +
    `<section class="panel">${toolbar(tabs('status', ['全部', '进行中', '待开始', '已完成', '未完成']), '<span class="spacer"></span>', search('search', '搜索计划名称、项目或检查人'))}<div id="list"></div></section>`;
  planList();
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
              return `<tr><td>${esc(p.name)}</td><td>${s.total}</td><td>${s.已整改}</td><td>${s.total - s.已整改}</td><td>${rate(s.已整改, s.total)}</td><td>${link('导出对照表', 'word:' + p.id)}</td></tr>`;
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
  objectUrls.forEach((v) => URL.revokeObjectURL(v));
  objectUrls = [];
  uploads = {};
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
    '登录巡检通',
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
  const names = [...new Set([...extraNames, ...Object.keys(p.extra)])];
  modal(
    id ? '编辑项目' : '新建项目',
    `<div class="fields">${field('项目名称', 'name', p.name, { required: true, span: true, attrs: 'maxlength="300"' })}${field('项目类型', 'type', p.type, { type: 'select', list: kinds })}${field('项目地址', 'address', p.address)}${field('联系人', 'contact', p.contact)}${field('联系电话', 'phone', p.phone, { type: 'tel' })}</div>
 <details><summary>更多台账字段</summary><div class="fields">${names.map((n, j) => field(esc(n), 'x' + j, p.extra[n])).join('')}</div></details>`,
    submitBtn('保存项目'),
    async (form, data) => {
      const extra = Object.fromEntries(names.map((n, j) => [n, data['x' + j]]).filter((x) => x[1]));
      const { name, type, address, phone, contact } = data,
        proj = { name, type, address, phone, contact, extra };
      if (id) await request('/projects/' + id, proj, 'PUT');
      else if (!(await request('/projects', [proj])).added) throw Error('该项目已存在，请勿重复添加');
      return async () => {
        await refresh();
        toast('项目已保存');
        if (!id) go('projects', { search: name });
      };
    },
  );
}
function showProject(id) {
  const p = P[id];
  modal(
    '项目详情',
    intro(p, p.address) +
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
        await refresh();
        go('projects');
        toast('已导入 ' + r.added + ' 个项目');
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
             `<tr><td>${esc(p.name)}</td><td>${p.type}</td><td>${esc(p.address)}</td><td>${esc(p.contact)}</td></tr>`,
         )
         .join(''),
     )}
     ${imported.length > 12 ? '仅预览前 12 条' : ''}`;
    } catch (err) {
      view.textContent = err.message;
    } finally {
      e.target.disabled = false;
    }
  };
}
let requiredProjects = new Set();
function newPlan(ids = selected, id = 0) {
  const l = L[id];
  requiredProjects = new Set(l ? l.visits.filter((v) => v.checked).map((v) => v.project) : []);
  if (!D.projects.length)
    return modal(
      '添加检查项目',
      empty('请先导入台账或新建第一个项目'),
      btn('导入台账', 'import', 'upload') + btn('新建项目', 'newproj', 'plus', 'btn primary'),
    );
  picked = new Set(ids);
  modal(
    l ? '编辑检查计划' : '新建检查计划',
    `<div class="fields">${field('计划名称', 'title', l?.title || '', { required: true, span: true, placeholder: '如：园区光伏项目安全专项检查', attrs: 'maxlength="150"' })}${field('计划检查日期', 'date', l?.date || D.today, { type: 'date', required: true })}${field('检查人', 'inspector', l?.inspector || localStorage.inspector || '', { required: true, placeholder: '请输入检查人姓名' })}${field('检查要求（选填）', 'note', l?.note || '', { span: true })}</div>
 <div class="row"><h3>选择项目 <span id="chosen" class="accent"></span></h3>${link('清空', 'clearPick')}</div>
 <div class="pickerTools">${search('pickSearch')}${drop('pickType', ['全部类型', ...kinds])}</div>
 <div id="picker"></div>`,
    submitBtn(l ? '保存计划' : '创建计划'),
    async (form, data) => {
      if (!picked.size) throw Error('请至少选择一个项目');
      const r = await request(
        l ? '/plans/' + id : '/plans',
        { ...data, projects: [...picked] },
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
  $('#chosen').textContent = '已选 ' + picked.size + ' 个';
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
  modal(
    '检查计划详情',
    `<div class="intro"><h3>${esc(l.title)} ${badge(l.status)}</h3>${l.date}　·　${esc(l.inspector)}　·　已检查 ${l.done} / ${l.total} 个项目${l.note ? '<p>' + esc(l.note) + '</p>' : ''}</div>
 <div class="row"><h3>计划项目</h3>${search('planSearch', '搜索项目名称')}</div><div id="visits">${[
   ...l.visits,
 ]
   .sort((a, b) => !!a.checked - !!b.checked)
   .map((v) => {
     const p = P[v.project];
     return line(
       p.name,
       (v.checked ? v.checked + ' · ' + v.issues.length + ' 项隐患' : '开始检查') +
         (p.address ? ' · ' + p.address : ''),
       'visit:' + v.id,
       v.checked ? '已检查' : '待检查',
     );
   })
   .join('')}</div>`,
    btn('编辑计划', 'editplan:' + id, 'pencil') +
      btn('导出检查台账', 'planxlsx:' + id, 'file-spreadsheet') +
      (l.issues.length ? btn('导出对照表', 'plandocx:' + id, 'file-text', 'btn primary') : ''),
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
function uploader(key) {
  uploads[key] = [];
  return `<div class="uploader" data-upload="${key}"><div class="previews"></div><div class="inline">
 <label class="btn">${icon('camera')}拍照<input type="file" accept="image/*" capture="environment"></label>
 <label class="btn">${icon('image-plus')}选择照片<input type="file" accept="image/jpeg,image/png,image/webp" multiple></label><small>最多 12 张，每张 ≤ 20 MB</small></div></div>`;
}
function previewPics(key) {
  const arr = uploads[key];
  $(`[data-upload="${key}"] .previews`).innerHTML = arr
    .map(
      ({ src }, j) =>
        `<div><img src="${src}" alt="待上传照片">${btn('', 'remove:' + key + ':' + j, 'x', 'iconBtn', 'aria-label="移除"')}</div>`,
    )
    .join('');
}
let sequence = 0;
function finding() {
  const key = 'f' + ++sequence,
    d = $('[name=checked]').value || D.today;
  $('#findings').insertAdjacentHTML(
    'beforeend',
    `<div class="finding" data-key="${key}"><div class="row"><h3>现场隐患</h3>${link('移除', 'removeFind:' + key, 'trash-2')}</div>
 ${field('问题描述与整改要求', 'text', '', { type: 'area', required: true, placeholder: '描述发现的问题、具体位置及整改要求', attrs: 'maxlength="2000"' })}
 ${field('整改期限', 'due', plusDays(d, 7), { type: 'date', required: true })}
 <div class="label">整改前照片 <b>*</b></div>${uploader(key)}</div>`,
  );
}
function inspect(v, p) {
  modal(
    '现场检查',
    intro(p, p.address) +
      `<div class="fields">${field('检查日期', 'checked', D.today, { type: 'date', required: true, attrs: 'max="' + D.today + '"' })}${field('检查人', 'inspector', v.inspector, { required: true })}
 ${['安全生产教育培训', '现场制度与执行情况'].map((t, j) => field(t, j ? 'duty' : 'training', '', { type: 'select', list: ['未评估', '符合要求', '不符合要求', '不适用'] })).join('')}${field('备注', 'note', '', { span: true })}</div>
 <label class="pick"><input type="checkbox" id="clean">本次检查未发现隐患</label><div id="findings"></div>${btn('添加另一条隐患', 'addFinding', 'plus', 'btn dashed')}`,
    submitBtn('提交检查'),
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
          if (!arr.length) throw Error('请为每条隐患添加整改前照片');
          details.issues.push({
            text: $('[name=text]', el).value,
            due: $('[name=due]', el).value,
            count: arr.length,
          });
          arr.forEach((x) => fd.append('files', x.file));
        }
      fd.append('details', JSON.stringify(details));
      await request('/visits/' + v.id + '/inspect', fd);
      return async () => {
        await refresh();
        showPlan(v.plan);
        toast('检查记录已保存' + (details.issues.length ? '，照片已备份' : ''));
      };
    },
    true,
    () => showPlan(v.plan),
  );
  finding();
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
 <div class="row">${badge(i.status)}<span class="spacer"></span>${waiting ? link('修改问题或期限', 'change:' + id, 'pencil') : ''}${link('导出对照表', 'issuedocx:' + id, 'file-text')}</div>
 <div class="${after ? 'fields' : ''}"><div><h3>整改前</h3><p>${esc(i.text)}</p>${before}</div>${after}</div>
 ${waiting && i.revision ? '<div class="hint">退回原因：' + esc(i.events.findLast((e) => e.action === '复核退回')?.note) + '</div>' : ''}
 ${timeline(i)}
 ${waiting ? `<div class="fields">${field('反馈日期', 'day', D.today, { required: true, type: 'date', attrs: 'min="' + v.checked + '" max="' + D.today + '"' })}${field('整改说明', 'note', '', { type: 'area', span: true, required: true, placeholder: '填写收到的整改措施和完成情况' })}</div><div class="label">整改后照片 <b>*</b></div><div id="feedbackUpload"></div>` : review ? field('复核意见', 'note', '', { type: 'area', placeholder: '退回时请填写原因，复核通过时选填' }) : '<div class="hint">已于 ' + i.closed + ' 复核通过</div>'}`,
    waiting
      ? btn('催办', 'remind:' + id, 'bell') +
          '<button class="btn primary" type="submit">提交反馈，等待复核</button>'
      : review
        ? btn('退回补充', 'reject:' + id, 'undo-2') +
          '<button class="btn primary" type="submit">确认整改完成</button>'
        : btn('查看照片档案', 'album:' + p.id, 'images'),
    async (form, data) => {
      if (waiting) {
        if (!uploads.after.length) throw Error('请添加整改后照片');
        const fd = new FormData(form);
        uploads.after.forEach((x) => fd.append('files', x.file));
        await request('/issues/' + id + '/feedback', fd);
        return async () => {
          await refresh();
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
function remind(id) {
  const i = I[id],
    p = P[i.project],
    v = V[i.visit];
  const msg = `${p.contact || '负责人'}您好！${p.name} 于 ${v.checked} 检查发现：${i.text}。整改期限为 ${i.due}${i.status === '已逾期' ? '，目前已逾期' : ''}。请尽快反馈整改说明和整改后照片，谢谢。`;
  modal(
    '催办整改',
    intro(p, [p.contact || '未填写联系人', p.phone || '未填写电话'].join(' · ')) +
      field('催办内容', 'note', msg, { type: 'area', required: true, attrs: 'style="min-height:145px"' }) +
      `<div class="row">${link('复制催办内容', 'copy', 'copy')}${p.phone ? `<a class="link" href="tel:${esc(p.phone.replace(/[^+\d]/g, ''))}">${icon('phone')}拨打电话</a>` : ''}</div>
 <div class="hint">请复制内容发送给联系人，或电话沟通后登记。本操作只记录催办时间和内容，不会自动发送消息。</div>` +
      timeline(i),
    submitBtn('已联系，登记催办'),
    async (form, data) => {
      await issueAction(i, '催办', data.note);
      return async () => {
        await refresh();
        toast('已登记催办记录');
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
 ${field('文件类型', 'format', 'Excel 巡检整改台账', { type: 'select', span: true, list: ['Excel 巡检整改台账', 'Word 整改照片对照表'] })}
 ${field('起始检查日期', 'start', initial.start || '', { type: 'date' })}${field('截止检查日期', 'end', initial.end || '', { type: 'date' })}
 ${field('项目类型', 'kind', initial.kind, { type: 'select', list: ['全部类型', ...kinds] })}
 <label class="field"><span>检查计划</span><select name="plan"><option value="">全部计划</option>${D.plans.map((l) => `<option value="${l.id}">${esc(l.title)}</option>`).join('')}</select></label>
 <label class="field span"><span>项目</span><input name="projectName" list="projects" placeholder="全部项目，输入名称筛选"><datalist id="projects">${D.projects.map((p) => `<option value="${esc(p.name)}"></option>`).join('')}</datalist></label></div>
 <div class="hint">日期留空表示不限。Excel 含统计汇总、项目台账、检查记录、整改明细和跟踪记录。Word 按项目名称、整改前照片、整改后照片三列排版，未反馈的右栏留空。</div>`,
    submitBtn('生成并下载'),
    async (form, data) => {
      const { format, projectName, kind, ...args } = data;
      if (projectName) {
        const p = D.projects.find((p) => p.name === projectName.trim());
        if (!p) throw Error('请选择完整的项目名称');
        args.project = p.id;
      }
      if (kinds.includes(kind)) args.kind = kind;
      await saveFile(format.startsWith('Word') ? 'docx' : 'xlsx', args);
      return () => {};
    },
  );
}
function backupDialog() {
  modal(
    '数据与照片备份',
    `<div class="hint">${spaceName()} · ${D.projects.length} 个项目 · ${D.photos.length} 张原图</div><h3>自动备份</h3>
 <p>上传时按项目、检查或反馈日期、隐患编号和整改阶段保存原图及副本。文件名包含上传时间和唯一编号。重复反馈会保留历史照片。</p>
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
 <hr>${btn('数据与照片备份', 'backup', 'database-backup', 'menuBtn')}${btn('接口与使用说明', 'settings', 'settings', 'menuBtn')}</div>`;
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
    case 'account':
      return account();
    case 'space':
      if (space === k) return;
      space = k;
      localStorage.inspectSpace = k;
      filters = {};
      history.pushState({}, '', '#home');
      selected.clear();
      await refresh();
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
    case 'newplan':
      return newPlan();
    case 'single':
      return newPlan([id]);
    case 'clearPick':
      picked = new Set(requiredProjects);
      return pickList();
    case 'editplan':
      return newPlan(
        L[id].visits.map((v) => v.project),
        id,
      );
    case 'plan':
      return showPlan(id);
    case 'visit':
      return visit(id);
    case 'addFinding':
      finding();
      return $('.body').scrollTo({ top: $('.body').scrollHeight, behavior: 'smooth' });
    case 'removeFind':
      $('[data-key="' + k + '"]').remove();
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
    case 'change':
      return changeIssue(id);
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
    case 'import':
      return importDialog();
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
document.addEventListener('change', (e) => {
  const t = e.target;
  if (t.id === 'clean') return toggleClean();
  for (const k of ['pick', 'select']) {
    if (!t.dataset[k]) continue;
    const set = k === 'pick' ? picked : selected;
    const boxes = t.dataset[k] === 'all' ? $$('[data-' + k + ']:not([data-' + k + '=all])') : [t];
    for (let b of boxes) if (!b.disabled) t.checked ? set.add(+b.dataset[k]) : set.delete(+b.dataset[k]);
    if (k === 'pick') pickList();
    else projectList();
  }
  if (t.type === 'file' && t.closest('.uploader')) {
    const key = t.closest('.uploader').dataset.upload;
    for (const file of t.files) {
      if (uploads[key].length >= 12) {
        toast('每项最多上传 12 张照片', true);
        break;
      }
      if (file.size > 20 * 1024 * 1024) {
        toast('照片超过 20 MB，请重新选择', true);
        continue;
      }
      let src = URL.createObjectURL(file);
      objectUrls.push(src);
      uploads[key].push({ file, src });
    }
    t.value = '';
    previewPics(key);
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
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    if ($('#light')) $('#light').remove();
    else {
      closeModal();
      $('#menu').innerHTML = '';
    }
  }
});
setInterval(() => {
  if (D && !$('#dialog') && (currentPage() === 'home' || D.today !== currDate())) refresh().catch(() => {});
}, 60000);
refresh().catch((e) => {
  $('#main').innerHTML = empty(esc(e.message)) + btn('重新加载', 'retry', 'refresh-cw');
  $('[data-act=retry]').onclick = () => location.reload();
});
