'use strict';
const $ = (s) => document.querySelector(s),
  view = $('#view'),
  msg = $('#message');
const esc = (v) =>
  String(v ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
const id = () => crypto.randomUUID(),
  day = (d = new Date()) => new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(d),
  year = () => day().slice(0, 4);
const button = (label, a, c = 'wide') =>
  '<button type="button" class="' + c + '" data-a="' + esc(a) + '">' + esc(label) + '</button>';
const file = (label, key, accept, attrs = '') =>
  '<label class="file">' +
  label +
  '<input hidden type="file" data-file="' +
  key +
  '" accept="' +
  accept +
  '" ' +
  attrs +
  '></label>';
let installEvent,
  canLogin = false;
window.addEventListener('beforeinstallprompt', (e) => {
  e.preventDefault();
  installEvent = e;
  if (db && !edit && tab === 3) screen(3);
});
let db,
  base = { projects: [], received: [] },
  records = [],
  historyLog = [],
  tab = 0,
  edit = null,
  timer;
function tell(s) {
  $('#flash').textContent = s;
  clearTimeout(timer);
  timer = setTimeout(() => ($('#flash').textContent = ''), 4500);
}
function read(store, key) {
  return new Promise((ok, no) => {
    const s = db.transaction(store).objectStore(store),
      r = key ? s.get(key) : s.getAll();
    r.onsuccess = () => ok(r.result);
    r.onerror = () => no(r.error);
  });
}
function write(...ops) {
  return new Promise((ok, no) => {
    const tx = db.transaction([...new Set(ops.map((o) => o[0]))], 'readwrite');
    tx.oncomplete = ok;
    tx.onabort = () => no(Error('本地保存失败，请检查剩余空间，勿关闭页面'));
    for (const [store, k, v] of ops) {
      const s = tx.objectStore(store);
      if (v === undefined) s.delete(k);
      else s.put(v, k);
    }
  });
}
const acknowledged = (r) => base.receipts?.[r.id] === r.submitted;
const local = (p) =>
  records.filter(
    (r) =>
      r.submitted &&
      r.project.id === p.id &&
      r.checked.startsWith(year()) &&
      !(base.counted || base.received).includes(r.id),
  ).length;
function stats(p) {
  const n = p.annual[year()],
    d = (p.completed[year()] || 0) + local(p);
  return (
    '计划 ' +
    (n ?? '未设置') +
    ' · 已完成 ' +
    d +
    ' · 剩余检查项目数量 ' +
    (n == null ? '—' : n - d) +
    (n ? ' · ' + Math.round((d / n) * 100) + '%' : '')
  );
}
function showProjects() {
  const q = $('#search').value.trim(),
    type = $('#type').value;
  $('#list').innerHTML =
    base.projects
      .filter((p) => (!type || type === p.type) && p.name.includes(q))
      .map(
        (p) =>
          '<section><h3>' +
          esc(p.name) +
          '</h3><p>' +
          esc([p.type, p.address, p.contact, p.phone].filter(Boolean).join(' · ')) +
          '</p><small>' +
          stats(p) +
          '</small>' +
          button('开始检查', 'start:' + p.id) +
          '</section>',
      )
      .join('') || '<p>没有符合条件的项目。请在「我的」更新台账。</p>';
}
function screen(n) {
  urls.forEach((u) => URL.revokeObjectURL(u));
  urls = [];
  tab = n;
  edit = null;
  scrollTo(0, 0);
  $('nav').innerHTML = ['首页', '项目', '检查', '我的']
    .map((s, i) => button(s, 'nav:' + i, n === i ? 'active' : ''))
    .join('');
  const ps = base.projects,
    drafts = records.filter((r) => !r.submitted),
    pending = records.filter((r) => r.submitted && !r.exported);
  const total = ps.reduce((a, p) => a + (p.annual[year()] || 0), 0),
    done = ps.reduce((a, p) => a + (p.completed[year()] || 0) + local(p), 0);
  if (!n)
    view.innerHTML =
      '<section class="hero"><h2>' +
      year() +
      ' 年现场检查</h2><div class="grid">' +
      ['项目总数', '本年度计划次数', '已完成检查次数', '剩余检查项目数量', '待处理草稿', '尚未导出']
        .map(
          (s, i) =>
            '<div><small>' +
            s +
            '</small><b>' +
            [ps.length, total, done, total - done, drafts.length, pending.length][i] +
            '</b></div>',
        )
        .join('') +
      '</div><small>未设计划按 0 计算，包含本机已提交记录。</small></section>' +
      button('开始检查', 'nav:1', 'main wide') +
      button('继续未完成检查', 'nav:2') +
      button('导出检查数据', 'export') +
      (!ps.length ? button('首次使用 · 更新项目', 'nav:3') : '');
  if (n === 1) {
    view.innerHTML =
      '<h2>项目台账</h2><input id="search" placeholder="搜索项目名称"><select id="type"><option value="">全部类型</option>' +
      [...new Set(ps.map((p) => p.type))].map((t) => '<option>' + esc(t) + '</option>').join('') +
      '</select><div id="list"></div>';
    $('#search').oninput = $('#type').onchange = showProjects;
    showProjects();
  }
  if (n === 2)
    view.innerHTML =
      '<h2>本机检查</h2>' +
      button('新建检查', 'nav:1', 'wide main') +
      [...drafts, ...records.filter((r) => r.submitted)]
        .map(
          (r) =>
            '<section><b>' +
            esc(r.project.name) +
            '</b><p>' +
            esc(r.checked) +
            ' · ' +
            r.issues.length +
            ' 条问题 · ' +
            (!r.submitted ? '草稿' : acknowledged(r) ? '电脑已接收' : r.exported ? '已导出' : '待导出') +
            '</p>' +
            button(r.submitted ? '查看记录' : '继续检查', 'open:' + r.id) +
            (r.submitted ? button('单独导出', 'export:' + r.id) : '') +
            '</section>',
        )
        .join('');
  if (n === 3)
    view.innerHTML =
      (installEvent ? button('安装到手机桌面', 'install', 'wide main') : '') +
      '<section><h2>项目同步</h2><small>' +
      ps.length +
      ' 个项目 · ' +
      esc(base.space || '未连接') +
      ' · ' +
      esc(base.updated || '暂无更新') +
      '</small>' +
      button('联网刷新项目', 'sync') +
      '<div class="grid">' +
      file('导入项目文件', 'base', '.json,application/json') +
      (canLogin ? button('密钥登录', 'login', '') : '') +
      '</div></section><section><h3>本地数据</h3>全部 ' +
      records.length +
      ' · 草稿 ' +
      drafts.length +
      ' · 待导出 ' +
      pending.length +
      ' · 已导出 ' +
      records.filter((r) => r.exported).length +
      button('导出检查数据', 'export', 'main wide') +
      button('再次导出全部已提交', 'all') +
      button('清理已确认导入的记录', 'clean', 'danger wide') +
      '<h3>导出历史（最近在前）</h3>' +
      historyLog.map((h) => '<p>' + esc(h.time) + ' · ' + h.count + ' 条</p>').join('') +
      '</section>';
}
async function update(b) {
  if (
    b.version !== 1 ||
    !b.workspace ||
    !Array.isArray(b.received) ||
    !Array.isArray(b.projects) ||
    !b.projects.every(
      (p) =>
        Number.isSafeInteger(p.id) &&
        typeof p.name === 'string' &&
        typeof p.type === 'string' &&
        p.annual &&
        p.completed,
    )
  )
    throw Error('项目文件格式错误');
  if (
    !['work', 'demo'].includes(b.space) ||
    typeof b.workspace !== 'string' ||
    (b.counted && !Array.isArray(b.counted))
  )
    throw Error('无效空间');
  if (
    base.workspace &&
    base.workspace !== b.workspace &&
    (records.length || !confirm('切换项目库并更新台账？'))
  )
    throw Error('项目库不同，为保护本地检查，请使用原项目库');
  await write(['meta', 'base', b]);
  base = b;
  msg.textContent = '台账已更新 · ' + b.projects.length + ' 个项目';
  if (!edit) screen(tab);
}
async function sync() {
  const res = await fetch('/api/' + (base.space === 'demo' ? 'demo' : 'work') + '/field', {
    cache: 'no-store',
  });
  canLogin = res.status === 401;
  if (canLogin && tab === 3 && !edit) screen(3);
  if (!res.ok)
    throw Error(res.status === 401 ? '请在「我的」登录后刷新' : '无法联网更新，请在「我的」导入项目文件');
  if (!res.headers.get('content-type')?.includes('application/json'))
    throw Error('请在「我的」导入电脑项目文件');
  await update(await res.json());
}
function network() {
  $('#net').textContent = navigator.onLine ? '在线' : '离线';
}
async function init() {
  network();
  onoffline = network;
  ononline = () => {
    network();
    sync().catch((e) => (msg.textContent = e.message));
  };
  if (!isSecureContext || !navigator.serviceWorker) throw Error('请使用受信任的 HTTPS 地址打开现场端');
  await navigator.serviceWorker.register('./sw.js');
  db = await new Promise((ok, no) => {
    const r = indexedDB.open('energy-field', 1);
    r.onupgradeneeded = () => ['meta', 'records', 'photos'].forEach((k) => r.result.createObjectStore(k));
    r.onsuccess = () => ok(r.result);
    r.onerror = () => no(r.error);
  });
  base = (await read('meta', 'base')) || base;
  records = await read('records');
  historyLog = (await read('meta', 'exports')) || [];
  screen(0);
  if (navigator.onLine) sync().catch((e) => (msg.textContent = e.message));
}
init().catch((e) => (view.textContent = e.message));

let urls = [],
  saving = Promise.resolve();
function persist(...more) {
  saving = write(['records', edit.id, edit], ...more);
  saving.catch((e) => {
    msg.textContent = e.message;
    tell(e.message);
  });
  return saving;
}
function field(label, k, v, type = 'text', idx = '') {
  const attr = ' data-key="' + k + '" data-index="' + idx + '"';
  const input =
    type === 'area'
      ? '<textarea' + attr + '>' + esc(v) + '</textarea>'
      : type === 'choice'
        ? '<select' +
          attr +
          '>' +
          ['未评估', '符合要求', '不符合要求', '不适用']
            .map((x) => '<option ' + (x === v ? 'selected' : '') + '>' + x + '</option>')
            .join('') +
          '</select>'
        : '<input type="' + type + '"' + attr + ' value="' + esc(v) + '">';
  return '<label>' + label + input + '</label>';
}
function form() {
  const r = edit,
    locked = r.submitted;
  urls.forEach((u) => URL.revokeObjectURL(u));
  urls = [];
  view.innerHTML =
    '<section><h2>' +
    esc(r.project.name) +
    '</h2><small>' +
    (locked ? '已提交 · ' + esc(r.submitted) : '本地草稿 · 输入自动保存') +
    '</small>' +
    field('检查日期', 'checked', r.checked, 'date') +
    field('检查人', 'inspector', r.inspector) +
    field('安全生产教育培训', 'training', r.training, 'choice') +
    field('现场制度与执行情况', 'duty', r.duty, 'choice') +
    '</section><section><h3>整改问题 · ' +
    r.issues.length +
    '</h3>' +
    (locked
      ? ''
      : field('批量录入，每行一条', 'raw', r.raw, 'area') +
        button('解析问题', 'parse') +
        button('新增单条问题', 'add')) +
    '</section>' +
    r.issues
      .map(
        (i, j) =>
          '<section><h3>问题 ' +
          (j + 1) +
          '</h3>' +
          field('问题描述与整改要求', 'text', i.text, 'area', j) +
          field('整改期限', 'due', i.due, 'date', j) +
          i.photos
            .map(
              (k) =>
                '<img alt="现场照片" id="pic' +
                k +
                '">' +
                (locked ? '' : button('删除照片', 'removePic:' + j + ':' + k)),
            )
            .join('') +
          (locked
            ? ''
            : '<div class="grid">' +
              file('现场拍照', 'pic:' + j, 'image/*', 'capture="environment"') +
              file('相册选择', 'pic:' + j, 'image/*', 'multiple') +
              '</div>' +
              button('移除问题', 'remove:' + j, 'wide danger')) +
          '</section>',
      )
      .join('') +
    '<section>' +
    field('检查结论 / 备注', 'note', r.note, 'area') +
    (locked
      ? button('导出本次检查', 'export:' + r.id)
      : button('保存草稿并返回', 'nav:2') + button('提交检查', 'submit', 'wide main')) +
    '</section>';
  if (locked && !acknowledged(r)) view.insertAdjacentHTML('beforeend', button('修正未导入的记录', 'revise'));
  if (locked) view.querySelectorAll('input,textarea,select').forEach((el) => (el.disabled = true));
  for (const i of r.issues)
    for (const k of i.photos)
      read('photos', k).then((blob) => {
        const el = $('#pic' + k);
        if (!el) return;
        if (!blob) return tell('照片读取失败');
        const u = URL.createObjectURL(blob);
        urls.push(u);
        el.src = u;
      });
}
view.oninput = (e) => {
  const { key, index } = e.target.dataset;
  if (!key || !edit || edit.submitted) return;
  (index === '' ? edit : edit.issues[+index])[key] = e.target.value;
  persist();
};
async function action(a) {
  const [op, k, h] = a.split(':');
  if (op === 'nav') {
    if (edit) await saving;
    return screen(+k);
  }
  if (op === 'sync') return sync();
  if (op === 'install' && installEvent) {
    await installEvent.prompt();
    installEvent = null;
    return screen(3);
  }
  if (op === 'login' && canLogin) {
    view.innerHTML =
      '<form><label>电脑端访问密钥<input type="password" name="key" required></label><button class="main wide">登录并刷新</button></form>';
    $('form').onsubmit = async (e) => {
      e.preventDefault();
      try {
        const r = await fetch('/login', { method: 'POST', body: new FormData(e.target) });
        if (!r.ok) throw Error('登录失败');
        await sync();
      } catch (err) {
        tell(err.message);
      }
    };
    return;
  }
  if (op === 'start') {
    const project = base.projects.find((p) => p.id === +k);
    edit = {
      project,
      id: id(),
      checked: day(),
      inspector: localStorage.inspector || '',
      training: '未评估',
      duty: '未评估',
      raw: '',
      note: '',
      issues: [],
    };
    records.unshift(edit);
    await persist();
    navigator.storage?.persist?.().catch(() => {});
    form();
    scrollTo(0, 0);
    return;
  }
  if (op === 'open') {
    edit = records.find((r) => r.id === k);
    form();
    scrollTo(0, 0);
    return;
  }
  if (op === 'all' || op === 'export') return pack(k, op === 'all');
  if (op === 'clean') return clean();
  if (op === 'revise' && edit?.submitted && !acknowledged(edit)) {
    if (
      !confirm('仅当电脑尚未导入这条记录时修正。请停用旧 ZIP。若已导入，新内容会被标记为冲突。确认返回草稿？')
    )
      return;
    delete edit.submitted;
    delete edit.exported;
    await persist();
    form();
    return;
  }
  if (!edit || edit.submitted) return;
  const r = edit;
  if (op === 'add' || op === 'parse') {
    const lines =
      op === 'add'
        ? ['']
        : r.raw
            .split(/\r\n?|\n/)
            .map((x) => x.trim())
            .filter(Boolean);
    if (!lines.length) throw Error('请粘贴问题');
    for (const text of lines)
      r.issues.push({
        id: id(),
        text,
        due: day(new Date(Date.parse(r.checked || day()) + 604800000)),
        photos: [],
      });
    if (op === 'parse') {
      r.raw = '';
      tell('识别 ' + lines.length + ' 条，请核对后提交');
    }
  }
  if (op === 'remove' || op === 'removePic') {
    if (!confirm('确认移除所选内容？')) return;
    const i = r.issues[k],
      keys = h ? [h] : i.photos;
    if (h) i.photos = i.photos.filter((x) => x !== h);
    else r.issues.splice(+k, 1);
    await persist(...keys.map((x) => ['photos', x]));
    form();
    return;
  }
  if (op === 'submit') {
    if (!r.checked || r.checked > day() || !r.inspector.trim() || r.inspector.trim().length > 60)
      throw Error('请检查日期及检查人（1–60 字）');
    if (r.raw.trim()) throw Error('请先解析批量文本');
    const bad = r.issues.findIndex(
      (i) => !i.text.trim() || i.text.length > 2000 || !i.due || i.due < r.checked,
    );
    if (bad >= 0) throw Error('请检查问题 ' + (bad + 1) + ' 的内容和整改期限');
    if (
      !confirm(
        r.issues.length
          ? '确认提交 ' + r.issues.length + ' 条问题？请在电脑导入前核对内容。'
          : '确认未发现隐患并提交？',
      )
    )
      return;
    localStorage.inspector = r.inspector;
    r.submitted = new Date().toISOString();
    try {
      await persist();
    } catch (e) {
      delete r.submitted;
      throw e;
    }
    screen(2);
    tell('已提交至本机，请导出到电脑');
    return;
  }
  await persist();
  form();
}
async function files(el) {
  const [op, k] = el.dataset.file.split(':'),
    list = [...el.files];
  if (!list.length) return;
  if (op === 'base') return update(JSON.parse(await list[0].text()));
  const i = edit.issues[k];
  let size = list.reduce((total, f) => total + f.size, 0);
  for (const issue of edit.issues) for (const key of issue.photos) size += (await read('photos', key)).size;
  if (size > 180 * 1024 ** 2) throw Error('本次照片将超过 180 MB，请选择较小的照片');
  if (i.photos.length + list.length > 4) throw Error('每条最多 4 张照片');
  for (const f of list) {
    if (f.size > 20 * 1024 ** 2 || !['image/jpeg', 'image/png', 'image/webp'].includes(f.type))
      throw Error('请选择 20 MB 以内的 JPG、PNG 或 WebP');
    const img = await createImageBitmap(f);
    const pixels = img.width * img.height;
    img.close();
    if (pixels > 60000000) throw Error('照片超过 6000 万像素');
  }
  const ops = list.map((f) => ['photos', id(), f]);
  i.photos.push(...ops.map((x) => x[1]));
  try {
    await persist(...ops);
  } catch (e) {
    i.photos.splice(-ops.length);
    throw e;
  }
  form();
  tell('照片已保存到本机');
}
let working = false;
async function run(fn) {
  if (working) return;
  working = true;
  try {
    await fn();
  } catch (e) {
    tell(e.message);
  } finally {
    working = false;
  }
}
document.onclick = (e) => {
  const b = e.target.closest('[data-a]');
  if (b) run(() => action(b.dataset.a));
};
view.onchange = (e) => {
  if (e.target.dataset.file) run(() => files(e.target));
};
async function pack(key, all) {
  const rows = records.filter((r) => r.submitted && (key ? r.id === key : all || !r.exported));
  if (!rows.length) throw Error('没有待导出的检查，可在「我的」再次导出');
  const entries = {},
    issues = [],
    inspections = [],
    projects = new Map(),
    attachments = [];
  const time = new Date().toISOString();
  let bytes = 0;
  for (const r of rows) {
    const { project, issues: items, raw, exported, ...fields } = r;
    projects.set(project.id, project);
    inspections.push({ ...fields, project: project.id });
    for (const i of items) {
      issues.push({ ...i, visit: r.id });
      for (const uid of i.photos) {
        const f = await read('photos', uid);
        if (!f) throw Error('照片缺失，导出已停止');
        bytes += f.size;
        if (bytes > 180 * 1024 ** 2) throw Error('照片合计超过 180 MB，请按记录分别导出');
        const buf = await f.arrayBuffer();
        entries['attachments/' + uid] = new Uint8Array(buf);
        attachments.push({
          id: uid,
          issue: i.id,
          sha256: Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', buf)), (n) =>
            n.toString(16).padStart(2, '0'),
          ).join(''),
        });
      }
    }
  }
  const manifest = {
    version: 1,
    workspace: base.workspace,
    time,
    device: navigator.userAgent,
    visits: rows.length,
    issues: issues.length,
    photos: attachments.length,
    attachments,
  };
  for (const [name, data] of Object.entries({
    manifest,
    projects: [...projects.values()],
    inspections,
    issues,
  }))
    entries[name + '.json'] = fflate.strToU8(JSON.stringify(data));
  const url = URL.createObjectURL(
    new Blob([fflate.zipSync(entries, { level: 0 })], { type: 'application/zip' }),
  );
  const a = document.createElement('a');
  a.download =
    '项目检查数据_' +
    day().replaceAll('-', '') +
    '_' +
    new Date().toTimeString().slice(0, 5).replace(':', '') +
    '.zip';
  a.href = url;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
  const log = [{ time: new Date().toLocaleString(), count: rows.length }, ...historyLog];
  await write(['meta', 'exports', log], ...rows.map((r) => ['records', r.id, { ...r, exported: time }]));
  rows.forEach((r) => (r.exported = time));
  historyLog = log;
  screen(3);
  alert(
    '已生成 ZIP，请核对下载后导入电脑。检查 ' +
      rows.length +
      ' 条，整改问题 ' +
      issues.length +
      ' 条，照片 ' +
      attachments.length +
      ' 张。本机记录已保留。',
  );
}
async function clean() {
  const rows = records.filter((r) => r.exported && acknowledged(r));
  if (!rows.length) throw Error('尚无已确认导入的记录。请先更新电脑端台账。');
  if (
    !confirm('确认电脑已成功导入并备份这 ' + rows.length + ' 条检查？') ||
    !confirm('删除上述本地检查和照片？无法恢复。')
  )
    return;
  await write(
    ...rows.flatMap((r) => [
      ['records', r.id],
      ...r.issues.flatMap((i) => i.photos.map((k) => ['photos', k])),
    ]),
  );
  records = records.filter((r) => !rows.includes(r));
  screen(3);
}
