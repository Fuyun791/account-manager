const TOKEN = document.querySelector('meta[name="api-token"]').content;
const state = {
  apps: [], fields: [], activeApp: null, instances: [], root: '', roots: {}, current: null,
  view: 'accounts', cache: {}, activeFilter: 'enabled', syncTarget: null, syncPlan: null,
  revealAll: false, revealed: {}, checkFolder: '', checkImageUrls: [],
  cityLoaded: false, cityClaimable: null,
  templates: [], templateRoots: [], templateId: null, compendium: null,
};

const $ = (id) => document.getElementById(id);
const escapeHtml = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
}[c]));

async function api(path, options = {}) {
  const res = await fetch(path, {
    ...options,
    headers: { 'Content-Type': 'application/json', 'X-Token': TOKEN, ...(options.headers || {}) }
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || data.error) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function toast(message, isError = false) {
  const el = $('toast');
  el.textContent = message;
  el.className = isError ? 'toast error' : 'toast';
  el.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { el.hidden = true; }, isError ? 5000 : 2600);
}

async function bootstrap() {
  try {
    const data = await api('/api/bootstrap');
    state.apps = data.apps;
    state.fields = data.fields;
    state.activeApp = data.apps[0]?.id || null;
    renderTabs();
    preloadTabCounts();
    await loadInstances();
  } catch (e) {
    toast(`加载失败：${e.message}`, true);
  }
}

async function preloadTabCounts() {
  // 后台拉取所有应用的实例数量，让每个 tab 的数字一进页面就显示
  await Promise.all(state.apps.map(async (app) => {
    if (state.cache[app.id]) return;
    try {
      const data = await api(`/api/instances?app=${encodeURIComponent(app.id)}`);
      state.cache[app.id] = data.instances;
      state.roots[app.id] = data.root;
    } catch (e) { /* 单个应用加载失败不影响其他 tab */ }
  }));
  renderTabs();
}

function renderTabs() {
  const appTabs = state.apps.map((app) => `
    <button class="tab ${state.view === 'accounts' && app.id === state.activeApp ? 'active' : ''}" data-app="${escapeHtml(app.id)}"
      title="${escapeHtml(app.desc)}">
      ${escapeHtml(app.name)}
      <span class="tab-count">${state.cache[app.id]?.length ?? '·'}</span>
    </button>`).join('');
  $('tabs').innerHTML = appTabs + `
    <button class="tab tab-tool ${state.view === 'check' ? 'active' : ''}" data-tab="check"
      title="体力检查 / 悬赏检查">
      检查工具 <span class="tab-count">2</span>
    </button>
    <button class="tab tab-gift ${state.view === 'citygift' ? 'active' : ''}" data-tab="gift"
      title="检测城募赠礼是否有可领取红标">
      城募赠礼 <span class="tab-count">${state.cityClaimable ?? '·'}</span>
    </button>
    <button class="tab tab-tool ${state.view === 'templates' ? 'active' : ''}" data-tab="templates"
      title="批量套用配置模板">
      配置模板
    </button>`;
}

function switchView(view) {
  state.view = ['check', 'citygift', 'templates'].includes(view) ? view : 'accounts';
  $('checkView').hidden = state.view !== 'check';
  $('cityGiftView').hidden = state.view !== 'citygift';
  $('templatesView').hidden = state.view !== 'templates';
  $('accountView').hidden = state.view !== 'accounts';
  // 切换视图时收起残留弹窗，避免遮住新页面
  closeEdit();
  closeSync();
  closeFeatures();
  closePicker();
  closeImageModal();
  renderTabs();
  if (state.view === 'check') loadStoredReport();
}

async function loadInstances(force = false) {
  if (!state.activeApp) return;
  if (!force && state.cache[state.activeApp]) {
    // 缓存的是实例列表；root 必须跟随当前 tab，否则空洞 tab 会显示日常的路径。
    state.root = state.roots[state.activeApp] || state.root;
    applyInstances(state.cache[state.activeApp]);
    return;
  }
  try {
    const data = await api(`/api/instances?app=${encodeURIComponent(state.activeApp)}`);
    state.cache[data.app] = data.instances;
    state.roots[data.app] = data.root;
    state.root = data.root;
    applyInstances(data.instances);
    renderTabs();
  } catch (e) {
    toast(`加载失败：${e.message}`, true);
  }
}

function applyInstances(items) {
  state.instances = items;
  render();
}

async function updateAppRoot(root) {
  const app = state.apps.find((a) => a.id === state.activeApp);
  if (!root || !confirm(`将「${app?.name || '当前软件'}」的账号配置目录改为：\n${root}\n\n该路径会保存到服务端配置，下次启动仍然生效。确定继续吗？`)) return;
  try {
    const data = await api('/api/apps/root', {
      method: 'POST', body: JSON.stringify({ app: state.activeApp, root })
    });
    state.root = data.root;
    state.roots[state.activeApp] = data.root;
    state.cache = {};
    state.revealAll = false;
    state.revealed = {};
    await Promise.all([loadInstances(true), preloadTabCounts()]);
    render();
    toast(`配置目录已更新：${data.root}`);
  } catch (e) {
    toast(`更新失败：${e.message}`, true);
  }
}

// 账密显示：全局开关打开时用已拉取的明文，否则保持脱敏
function accountText(it) {
  if (state.revealAll) {
    const plain = state.revealed[it.id];
    return plain ? plain.account : it.accountMasked;
  }
  return it.accountMasked;
}
function passwordText(it) {
  if (state.revealAll) {
    const plain = state.revealed[it.id];
    return plain ? plain.password : it.passwordMasked;
  }
  return it.hasPassword ? it.passwordMasked : '';
}

async function toggleRevealAll() {
  if (state.revealAll) {
    state.revealAll = false;
    state.revealed = {};
    $('revealAllBtn').textContent = '显示所有账密';
    $('revealAllBtn').classList.remove('active');
    render();
    return;
  }
  try {
    const data = await api('/api/accounts/reveal', {
      method: 'POST', body: JSON.stringify({ app: state.activeApp })
    });
    state.revealed = data.accounts || {};
    state.revealAll = true;
    $('revealAllBtn').textContent = '隐藏所有账密';
    $('revealAllBtn').classList.add('active');
    render();
    toast('已显示所有账密（仅本机）');
  } catch (e) {
    toast(`显示失败：${e.message}`, true);
  }
}

function filtered() {
  const q = $('searchInput').value.trim().toLowerCase();
  return state.instances.filter((it) => {
    if (state.activeFilter === 'enabled' && !it.activeInOd) return false;
    if (state.activeFilter === 'disabled' && it.activeInOd) return false;
    if (state.activeFilter === 'stale' && !(it.activeInOd && !it.notifyToday)) return false;
    if (!q) return true;
    // 用 name（真正的账号标识，卡片标题与检查报告口径）匹配，不用 idx（实例顺序/文件夹编号）
    return [it.name, it.account, it.accountMasked, it.regionLabel, it.bilibiliName, it.uidInfo?.uid]
      .some((v) => String(v || '').toLowerCase().includes(q));
  });
}

function render() {
  const all = state.instances;
  // 当前启用账号：注册表里 active=true 的那个（OneDragon 语义为单选）
  const activeItem = all.find((x) => x.active);
  $('statActive').textContent = activeItem ? activeItem.id : '无';
  // 参与运行账号：active_in_od=true
  const enabledItems = all.filter((x) => x.activeInOd !== false);
  $('statReady').textContent = enabledItems.length;
  $('statNotify').textContent = all.filter((x) => x.loginReady).length;
  // 剩余待执行：启用账号列表中，编号大于当前激活账号的个数。
  // 不能用「启用总数 - 激活编号」，因为编号可能不连续（如 05/07 未启用）。
  if (activeItem) {
    const curNum = parseInt(activeItem.id, 10);
    $('statRemaining').textContent = enabledItems.filter(
      (x) => parseInt(x.id, 10) > curNum
    ).length;
  } else {
    $('statRemaining').textContent = enabledItems.length;
  }
  const app = state.apps.find((a) => a.id === state.activeApp);
  $('statRoot').textContent = app ? app.desc : '本地 YAML';
  $('rootAppName').textContent = app ? app.name : '当前软件';
  $('rootPath').textContent = state.roots[state.activeApp] || state.root || '未设置';
  $('syncBar').hidden = state.activeApp !== 'daily';

  const items = filtered();
  $('resultCount').textContent = `显示 ${items.length} / ${all.length} 个实例`;
  $('grid').innerHTML = items.map((it) => `
    <article class="card">
      <div class="card-head">
        <div class="badge" title="实例顺序（文件夹编号）">${escapeHtml(it.id)}</div>
        <div class="card-title">
          <h3>实例 ${escapeHtml(it.name || it.id)}</h3>
          <p>${escapeHtml(it.regionLabel)} · ${escapeHtml(it.languageLabel)}</p>
        </div>
        <div class="tags">
          ${it.active ? '<span class="tag current">当前启用</span>' : ''}
          <span class="tag ${it.activeInOd ? 'ok' : 'off'}">${it.activeInOd ? '参与运行' : '不参与运行'}</span>
          <span class="tag ${it.loginReady ? 'ok' : 'warn'}">${it.loginReady ? '登录就绪' : '待补全'}</span>
        </div>
      </div>
      <div class="info">
        <div class="row"><span>账号</span><span class="mono">${escapeHtml(accountText(it) || '未填写')}</span></div>
        <div class="row"><span>密码</span><span class="mono">${escapeHtml(passwordText(it) || '未填写')}</span></div>
        <div class="row">
          <span>UID账号</span>
          <span class="card-expire">
            <span class="${it.uidInfo?.uid ? '' : 'muted-text'}">${escapeHtml(it.uidInfo?.uid || '未记录')}</span>
            <button class="btn-mini" data-action="uid-detect" data-id="${escapeHtml(it.id)}"
              title="截取绝区零游戏窗口并识别右下角红色 UID 标签（保存在本机网站项目，不改动游戏配置）">${it.uidInfo?.uid ? '重新识别' : '截屏识别'}</button>
            ${it.uidInfo?.uid ? `<button class="btn-mini btn-mini-danger" data-action="uid-clear" data-id="${escapeHtml(it.id)}"
              title="清空该账号已记录的 UID（仅删除网站项目内的记录）">清空</button>` : ''}
          </span>
        </div>
        <div class="row"><span>最近运行</span><span>${escapeHtml(it.lastRun || '无记录')}</span></div>
        <div class="row ${it.cardExpire?.soon ? 'row-expire-soon' : ''}">
          <span>小月卡到期</span>
          <span class="card-expire">
            ${it.cardExpire?.expireDate
              ? `<b>${escapeHtml(it.cardExpire.expireDate)}</b> · 剩 ${it.cardExpire.daysLeft} 天`
              : '<span class="muted-text">未记录</span>'}
            <button class="btn-mini" data-action="card-expire" data-id="${escapeHtml(it.id)}"
              title="截取绝区零游戏窗口并识别小月卡剩余天数">${it.cardExpire?.expireDate ? '重新识别' : '截屏识别'}</button>
            ${it.cardExpire?.expireDate ? `<button class="btn-mini btn-mini-danger" data-action="card-expire-clear" data-id="${escapeHtml(it.id)}"
              title="清空该账号的小月卡到期记录（不续费时清除旧时间）">清空</button>` : ''}
          </span>
        </div>
        <div class="row"><span>游戏路径</span><span class="mono" title="${escapeHtml(it.gamePath)}">${escapeHtml(it.gamePath ? it.gamePath.split('\\').pop() : '未设置')}</span></div>
      </div>
      <div class="card-foot">
        <button class="btn ${it.active ? 'btn-outline' : 'btn-primary'}" data-action="activate" data-id="${escapeHtml(it.id)}"
          ${it.active ? 'disabled' : ''}>${it.active ? '当前启用' : '启用'}</button>
        <button class="btn btn-ghost" data-action="edit" data-id="${escapeHtml(it.id)}">编辑账号</button>
        <button class="btn btn-ghost" data-action="features" data-id="${escapeHtml(it.id)}">功能配置</button>
        <button class="btn ${it.activeInOd ? 'btn-ghost' : 'btn-outline'}" data-action="toggle" data-id="${escapeHtml(it.id)}"
          data-enabled="${it.activeInOd ? 'true' : 'false'}">${it.activeInOd ? '取消运行' : '设为运行'}</button>
      </div>
    </article>`).join('');
  $('empty').hidden = items.length > 0;
}

function buildForm(fields) {
  $('formFields').innerHTML = fields.map((f) => {
    const value = state.current.fields[f.key] ?? '';
    if (f.type === 'bool') {
      return `<div class="field check">
        <input type="checkbox" id="f_${f.key}" ${value ? 'checked' : ''}>
        <label for="f_${f.key}">${escapeHtml(f.label)}</label>
      </div>`;
    }
    if (f.type === 'select') {
      const options = f.options.map((o) =>
        `<option value="${escapeHtml(o.value)}" ${o.value === value ? 'selected' : ''}>${escapeHtml(o.label)}</option>`).join('');
      return `<div class="field"><label for="f_${f.key}">${escapeHtml(f.label)}</label>
        <select id="f_${f.key}">${options}</select></div>`;
    }
    const type = f.type === 'secret' ? 'password' : 'text';
    const display = f.type === 'secret' && value ? '••••••••（留空保持不变）' : value;
    return `<div class="field"><label for="f_${f.key}">${escapeHtml(f.label)}</label>
      <input type="${type}" id="f_${f.key}" value="${escapeHtml(display)}"
        placeholder="${escapeHtml(f.placeholder || (f.type === 'secret' ? '留空保持不变' : ''))}"></div>`;
  }).join('');
}

function instanceApi(id, suffix = '') {
  return `/api/instance/${encodeURIComponent(state.activeApp)}/${encodeURIComponent(id)}${suffix}`;
}

async function openEdit(id) {
  try {
    state.current = await api(instanceApi(id));
    const app = state.apps.find((a) => a.id === state.activeApp);
    $('modalTitle').textContent = `编辑实例 ${id}`;
    $('modalSub').textContent = `${app?.name || ''} · ${state.current.gamePath || '账号信息保存在 game_account.yml'}`;
    buildForm(state.fields);
    $('modalMask').hidden = false;
  } catch (e) {
    toast(`读取失败：${e.message}`, true);
  }
}

function closeEdit() {
  $('modalMask').hidden = true;
  state.current = null;
}

async function saveEdit() {
  const updates = {};
  for (const f of state.fields) {
    const el = $(`f_${f.key}`);
    if (f.type === 'bool') {
      updates[f.key] = el.checked;
    } else if (f.type === 'secret') {
      const originalMasked = state.current.fields[f.key];
      updates[f.key] = (el.value === '' || el.value === '••••••••（留空保持不变）'
        || el.value === originalMasked) ? '' : el.value;
    } else {
      updates[f.key] = el.value;
    }
  }
  try {
    $('saveBtn').disabled = true;
    await api(instanceApi(state.current.id), {
      method: 'POST', body: JSON.stringify({ fields: updates })
    });
    closeEdit();
    toast('已保存，写回前已自动备份配置文件');
    await loadInstances(true);
  } catch (e) {
    toast(`保存失败：${e.message}`, true);
  } finally {
    $('saveBtn').disabled = false;
  }
}

async function setCurrentActive(id) {
  // active 是单选语义：启用当前账号会自动关闭其他账号的 active
  try {
    await api(instanceApi(id, '/active'), {
      method: 'POST', body: JSON.stringify({ active: true })
    });
    toast(`实例 ${id} 已设为当前启用账号`);
    await loadInstances(true);
  } catch (e) {
    toast(`启用失败：${e.message}`, true);
  }
}

async function toggleActive(id, currentEnabled) {
  const next = !currentEnabled;
  try {
    await api(instanceApi(id, '/active-in-od'), {
      method: 'POST', body: JSON.stringify({ enabled: next })
    });
    toast(`实例 ${id} 已${next ? '参与运行' : '退出运行'}`);
    await loadInstances(true);
  } catch (e) {
    toast(`切换失败：${e.message}`, true);
  }
}

async function openSync(toApp) {
  try {
    const data = await api('/api/sync', {
      method: 'POST', body: JSON.stringify({ from: state.activeApp, to: toApp })
    });
    state.syncTarget = toApp;
    state.syncPlan = data.plan;
    $('syncTitle').textContent = `同步到${data.toName}`;
    $('syncSub').textContent = `从${data.fromName}按实例编号配对，同步账号身份与功能配置；体力计划不复制，「启动的功能」按${data.toName}模板${data.template ? `（${data.template}）` : ''}设置`;

    const changes = data.plan.filter((p) => p.status !== 'same');
    if (!changes.length) {
      $('syncBody').innerHTML = '<p class="form-note">没有需要同步的变更，所有账号信息已一致。</p>';
      $('syncConfirmBtn').disabled = true;
    } else {
      $('syncConfirmBtn').disabled = true;
      $('syncBody').innerHTML = `
        <div class="sync-tools">
          <input class="search" id="syncSearch" type="search" placeholder="搜索账号标识 / 账号">
          <span class="sync-selected" id="syncSelected">已选 0 个</span>
        </div>
        <div id="syncList">
          ${changes.map((p) => {
            const tag = p.status === 'new'
              ? '<span class="badge-new">新建</span>'
              : '<span class="badge-same">更新</span>';
            const rows = p.diffs.map((d) => `
              <div class="diff">
                <span class="diff-label">${escapeHtml(d.label)}</span>
                <span class="diff-old">${escapeHtml(d.old || '空')}</span>
                <span class="diff-arrow">→</span>
                <span class="diff-new">${escapeHtml(d.new || '空')}</span>
              </div>`).join('');
            const cfgRows = (p.configDiffs || []).length
              ? `<div class="sync-cfg-line">功能配置：${p.configDiffs.map((c) =>
                  `<span class="cfg-chip">${escapeHtml(c.label)}<em>${escapeHtml(c.change)}</em></span>`).join('')}</div>`
              : '';
            const label = p.name || p.id;
            return `<label class="sync-row" data-search="${escapeHtml(label + ' ' + p.account + ' ' + p.region)}">
              <span class="sync-row-head">
                <span class="sync-check"><input type="checkbox" class="sync-cb" value="${escapeHtml(p.id)}"></span>
                <strong>实例 ${escapeHtml(label)} · ${escapeHtml(p.account || '未填写')} · ${escapeHtml(p.region)}</strong>
                ${tag}
              </span>${rows}${cfgRows}</label>`;
          }).join('')}
        </div>`;
      $('syncSearch').addEventListener('input', filterSyncList);
      $('syncBody').addEventListener('change', updateSyncSelected);
    }
    $('syncMask').hidden = false;
  } catch (e) {
    toast(`生成同步预览失败：${e.message}`, true);
  }
}

function filterSyncList() {
  const q = $('syncSearch').value.trim().toLowerCase();
  document.querySelectorAll('#syncList .sync-row').forEach((row) => {
    row.hidden = q ? !row.dataset.search.toLowerCase().includes(q) : false;
  });
}

function updateSyncSelected() {
  const count = document.querySelectorAll('#syncBody .sync-cb:checked').length;
  $('syncSelected').textContent = `已选 ${count} 个`;
  $('syncConfirmBtn').disabled = count === 0;
}

function closeSync() {
  $('syncMask').hidden = true;
  state.syncTarget = null;
  state.syncPlan = null;
}

async function confirmSync() {
  if (!state.syncTarget) return;
  const ids = Array.from(document.querySelectorAll('#syncBody .sync-cb:checked'))
    .map((el) => el.value);
  if (!ids.length) {
    toast('请至少勾选一个账号', true);
    return;
  }
  try {
    $('syncConfirmBtn').disabled = true;
    const data = await api('/api/sync/apply', {
      method: 'POST', body: JSON.stringify({ from: state.activeApp, to: state.syncTarget, ids })
    });
    closeSync();
    toast(`已同步 ${data.applied.length} 个账号到${state.apps.find((a) => a.id === data.to)?.name || ''}`);
    state.cache = {};
    await Promise.all([loadInstances(true), preloadTabCounts()]);
  } catch (e) {
    toast(`同步失败：${e.message}`, true);
    $('syncConfirmBtn').disabled = false;
  }
}

// ---------------- 功能配置 ----------------
const featState = { app: null, id: null, tab: 'apps', data: null, dirty: false };

function featuresApi(id) {
  return `/api/features/${encodeURIComponent(featState.app)}/${encodeURIComponent(id)}`;
}

async function openFeatures(id) {
  try {
    featState.app = state.activeApp;
    featState.id = id;
    if (!state.compendium) await initCompendium();
    const data = await api(featuresApi(id));
    featState.data = data;
    featState.dirty = false;
    featState.tab = 'apps';
    const app = state.apps.find((a) => a.id === state.activeApp);
    $('featuresTitle').textContent = `功能配置 · 实例 ${id}`;
    $('featuresSub').textContent = `${app?.name || ''} · 与截图中的一条龙/体力计划/预备编队对应`;
    renderFeatTabs();
    renderFeaturesBody();
    $('featuresMask').hidden = false;
  } catch (e) {
    toast(`读取功能配置失败：${e.message}`, true);
  }
}

function renderFeatTabs() {
  document.querySelectorAll('.feat-tab').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.tab === featState.tab);
  });
}

function markFeatDirty() {
  featState.dirty = true;
  $('featDirty').hidden = false;
}

function planSelect(field, index, value, options, listId, allowEmpty) {
  const list = options || [];
  // YAML 的 null / 空串统一视为未设置，避免下拉里出现字面量 "null"
  const raw = (value == null || value === 'null' || value === '') ? '' : String(value);
  const has = list.some((o) => String(typeof o === 'string' ? o : o.value) === raw);
  let all;
  if (has) all = list;
  else if (raw) all = [{ value: raw, label: raw }, ...list];
  else all = allowEmpty ? [{ value: '', label: '未设置' }, ...list] : list;
  const listAttr = listId ? ` data-list="${listId}"` : '';
  return `<select data-plan="${field}" data-index="${index}"${listAttr}>${all.map((o) => {
    const v = typeof o === 'string' ? o : o.value;
    const l = typeof o === 'string' ? o : (o.label || o.value);
    return `<option value="${escapeHtml(v)}" ${String(v) === raw ? 'selected' : ''}>${escapeHtml(l)}</option>`;
  }).join('')}</select>`;
}

function planCategories(tab) { return state.compendium?.categories?.[tab] || []; }
function planMissionTypes(tab, cat) { return state.compendium?.missionTypes?.[`${tab}|${cat}`] || []; }
function planMissions(tab, cat, mt) { return state.compendium?.missions?.[`${tab}|${cat}|${mt}`] || []; }

function renderFeaturesBody() {
  const d = featState.data;
  const body = $('featuresBody');
  if (featState.tab === 'apps') {
    body.innerHTML = `
      <p class="form-note">对应软件「一条龙运行」tab 的启用开关，修改后需点保存。</p>
      ${d.apps.map((a, i) => `
        <div class="app-row">
          <span class="app-name">${escapeHtml(a.name)}</span>
          <label class="switch">
            <input type="checkbox" data-feat="apps" data-index="${i}" ${a.enabled ? 'checked' : ''}>
            <span class="slider"></span>
          </label>
        </div>`).join('')}`;
  } else if (featState.tab === 'plans') {
    // OneDragon 体力计划的页签恒为「训练」：其 GUI 保存时硬编码 tab_name='训练'，
    // 且传送只按训练页签下的类别/项目定位。compendium_data.yml 里其余页签（目标/日常/作战）
    // 是快捷手册其他功能的，体力计划用不到——这里固定，避免保存出软件跑不通的配置。
    const tab = '训练';
    // 空的上级项自动取第一项，保证下级下拉始终有选项
    d.plans.forEach((p) => {
      p.tab_name = tab;
      const cats = planCategories(tab);
      const cat = p.category_name || cats[0] || '';
      const mts = planMissionTypes(tab, cat);
      const mt = p.mission_type_name || (mts[0] && (typeof mts[0] === 'string' ? mts[0] : mts[0].value)) || '';
      const mms = planMissions(tab, cat, mt);
      const mm = p.mission_name || (mms[0] && (typeof mms[0] === 'string' ? mms[0] : mms[0].value)) || '';
      p.category_name = cat;
      p.mission_type_name = mt;
      p.mission_name = mm;
    });
    body.innerHTML = `
      <p class="form-note">对应「体力计划」tab。页签固定为「训练」（与 OneDragon 软件一致）；类别 → 项目类型 → 项目为级联选择，如「代理人技能 → 电属性」。</p>
      <div class="plan-options">
        <div class="app-row">
          <span class="app-name">循环执行</span>
          <label class="switch"><input type="checkbox" data-plan-option="loop" ${d.planOptions?.loop !== false ? 'checked' : ''}><span class="slider"></span></label>
        </div>
        <div class="app-row">
          <span class="app-name">跳过计划</span>
          <label class="switch"><input type="checkbox" data-plan-option="skipPlan" ${d.planOptions?.skipPlan ? 'checked' : ''}><span class="slider"></span></label>
        </div>
      </div>
      ${d.plans.map((p, i) => {
        const tab = '训练';
        const cat = p.category_name || '';
        const mt = p.mission_type_name || '';
        const teamOpts = d.teams.map((t, ti) => ({ value: ti, label: `编队${ti + 1}` }));
        return `
        <div class="item-card plan-card">
          <div class="item-card-head">
            <strong>计划 ${i + 1}</strong>
            <div class="item-card-actions">
              ${i > 0 ? `<button class="btn-mini" data-top="plans" data-index="${i}" title="移到执行顺序最前">置顶</button>` : ''}
              <button class="btn-mini" data-del="plans" data-index="${i}">删除</button>
            </div>
          </div>
          <div class="plan-grid">
            <div><label>页签</label><span class="fixed-field" title="体力计划固定使用训练页签，与 OneDragon 软件一致">训练</span></div>
            <div><label>类别</label>${planSelect('category_name', i, cat, planCategories(tab))}</div>
            <div><label>项目类型</label>${planSelect('mission_type_name', i, mt, planMissionTypes(tab, cat))}</div>
            <div><label>项目</label>${planSelect('mission_name', i, p.mission_name || '', planMissions(tab, cat, mt))}</div>
            <div><label>等级</label>${planSelect('level', i, p.level || '', state.compendium?.levels || [])}</div>
            <div><label>数量</label>${planSelect('card_num', i, p.card_num || '', state.compendium?.cardNums || [])}</div>
            <div><label>编队</label>${planSelect('predefined_team_idx', i, p.predefined_team_idx ?? 0, teamOpts)}</div>
            <div><label>自动战斗</label>${planSelect('auto_battle_config', i, p.auto_battle_config || '', state.compendium?.autoBattleConfigs || [])}</div>
            <div><label>已运行次数</label><input type="number" data-plan="run_times" data-index="${i}" value="${escapeHtml(p.run_times ?? 0)}"></div>
            <div><label>计划次数</label><input type="number" data-plan="plan_times" data-index="${i}" value="${escapeHtml(p.plan_times ?? 1)}"></div>
          </div>
        </div>`;
      }).join('')}
      <button class="btn btn-ghost" id="addPlanBtn">+ 新增体力计划</button>`;
  } else if (featState.tab === 'roomTeams') {
    const rooms = ['第一间', '第二间', '第三间'];
    // 与 OneDragon 软件界面一致：固定显示 14 行。没有 team.yml 时用占位名「编队1~14」。
    // 关键：OneDragon 按编队下标 idx（= team_list 数组位置，从 0 开始）匹配，不是按队名匹配。
    // 这里勾选的 ti 直接写入 room_team_idx_list，软件运行时用 get_team_by_idx(idx) 取编队。
    const shown = Array.from({ length: 14 }, (_, i) => ({
      name: d.teams[i]?.name || `编队${i + 1}`
    }));
    const checked = d.roomTeams || [-1, -1, -1];
    body.innerHTML = `
      <p class="form-note">按<b>编队序号（下标）</b>对应，与队名文字无关——软件运行时用第 N 个预备编队，不看名字。一间一队：勾选后该间其他编队自动取消；未勾选的间软件会跳过。账号还没配预备编队也能先勾选。</p>
      <table class="room-table">
        <thead><tr><th>序号 / 预备编队</th>${rooms.map((r) => `<th>${r}</th>`).join('')}</tr></thead>
        <tbody>${shown.map((t, ti) => `
          <tr>
            <td><span class="room-idx">#${ti}</span> ${escapeHtml(t.name || `编队${ti + 1}`)}</td>
            ${rooms.map((_, ri) => `
              <td><input type="checkbox" data-room-team="${ri}" data-team="${ti}"
                ${Number(checked[ri]) === ti ? 'checked' : ''}></td>`).join('')}
          </tr>`).join('')}
        </tbody>
      </table>`;
  } else if (featState.tab === 'notorious') {
    const huntTypes = planMissionTypes('训练', '恶名狩猎');
    const attrOptions = planMissions('训练', '实战模拟室', '代理人技能');
    body.innerHTML = `
      <p class="form-note">对应「恶名狩猎」tab。目标来自 compendium_data.yml 的训练 → 恶名狩猎；增加或修改后点「保存配置」写回 notorious_hunt.yml。</p>
      ${d.notorious.map((p, i) => {
        const teamOpts = d.teams.map((t, ti) => ({ value: ti, label: `编队${ti + 1}` }));
        return `
        <div class="item-card plan-card">
          <div class="item-card-head">
            <strong>计划 ${i + 1} · ${escapeHtml(p.mission_type_name || '未选择目标')}</strong>
            <div class="item-card-actions">
              ${i > 0 ? `<button class="btn-mini" data-top="notorious" data-index="${i}" title="移到执行顺序最前">置顶</button>` : ''}
              <button class="btn-mini" data-del="notorious" data-index="${i}">删除</button>
            </div>
          </div>
          <div class="plan-grid">
            <div><label>目标</label>${planSelect('mission_type_name', i, p.mission_type_name || '', huntTypes, 'notorious')}</div>
            <div><label>等级</label>${planSelect('level', i, p.level || '', state.compendium?.levels || [], 'notorious')}</div>
            <div><label>编队</label>${planSelect('predefined_team_idx', i, p.predefined_team_idx ?? 0, teamOpts, 'notorious')}</div>
            <div><label>自动战斗</label>${planSelect('auto_battle_config', i, p.auto_battle_config || '', state.compendium?.autoBattleConfigs || [], 'notorious')}</div>
            <div><label>属性</label>${planSelect('mission_name', i, p.mission_name || '', attrOptions, 'notorious', true)}</div>
            <div><label>已运行次数</label><input type="number" data-plan="run_times" data-list="notorious" data-index="${i}" value="${escapeHtml(p.run_times ?? 0)}"></div>
            <div><label>计划次数</label><input type="number" data-plan="plan_times" data-list="notorious" data-index="${i}" value="${escapeHtml(p.plan_times ?? 1)}"></div>
            <div><label>恶名增益</label><input type="number" data-plan="notorious_hunt_buff_num" data-list="notorious" data-index="${i}" value="${escapeHtml(p.notorious_hunt_buff_num ?? 1)}"></div>
            <div><label>计划 ID</label><input type="text" data-plan="plan_id" data-list="notorious" data-index="${i}" value="${escapeHtml(p.plan_id || '')}" readonly></div>
          </div>
        </div>`;
      }).join('')}
      <button class="btn btn-ghost" id="addNotoriousBtn">+ 新增恶名狩猎计划</button>`;
  } else {
    body.innerHTML = `
      <p class="form-note">对应「预备编队」tab。可修改编队名、自动战斗配置与角色（逗号分隔）。</p>
      ${d.teams.map((t, i) => `
        <div class="item-card">
          <div class="item-card-head">
            <strong>编队 ${i + 1}</strong>
            <button class="btn-mini" data-del="teams" data-index="${i}">删除</button>
          </div>
          <div class="item-grid">
            <div><label>名称</label><input type="text" data-team="name" data-index="${i}" value="${escapeHtml(t.name ?? '')}"></div>
            <div><label>自动战斗配置</label><input type="text" data-team="auto_battle" data-index="${i}" value="${escapeHtml(t.auto_battle ?? '')}"></div>
          </div>
          <div class="agent-list">${(t.agent_id_list || []).map((a) => `<span class="agent-chip">${escapeHtml(a)}</span>`).join('') || '<span class="diff-label">无角色</span>'}</div>
          <div style="margin-top:8px"><label class="diff-label">角色 ID 列表（逗号分隔）</label>
            <input type="text" data-team="agent_id_list" data-index="${i}" value="${escapeHtml((t.agent_id_list || []).join(', '))}"></div>
        </div>`).join('')}
      <button class="btn btn-ghost" id="addTeamBtn">+ 新增编队</button>`;
  }
}

function collectFeatures() {
  const d = featState.data;
  if (featState.tab === 'apps') {
    document.querySelectorAll('#featuresBody input[data-feat="apps"]').forEach((el) => {
      d.apps[Number(el.dataset.index)].enabled = el.checked;
    });
  } else if (featState.tab === 'plans' || featState.tab === 'notorious') {
    const key = featState.tab;
    if (key === 'plans') {
      d.planOptions = d.planOptions || {};
      document.querySelectorAll('#featuresBody input[data-plan-option]').forEach((el) => {
        d.planOptions[el.dataset.planOption] = el.checked;
      });
    }
    document.querySelectorAll('#featuresBody input[data-plan], #featuresBody select[data-plan]').forEach((el) => {
      const target = el.dataset.list || (featState.tab === 'plans' ? 'plans' : null);
      if (target && d[target]?.[Number(el.dataset.index)]) {
        d[target][Number(el.dataset.index)][el.dataset.plan] = el.value;
      }
    });
  } else if (featState.tab === 'teams') {
    document.querySelectorAll('#featuresBody input[data-team]').forEach((el) => {
      const key = el.dataset.team;
      d.teams[Number(el.dataset.index)][key] = key === 'agent_id_list'
        ? el.value.split(',').map((x) => x.trim()).filter(Boolean)
        : el.value;
    });
  }
  // roomTeams 的勾选已在 change 事件里直接写入 featState.data.roomTeams，这里无需处理
}

async function saveFeatures() {
  collectFeatures();
  const section = featState.tab;
  const value = section === 'apps' ? featState.data.apps
    : section === 'plans' ? featState.data.plans
    : section === 'notorious' ? featState.data.notorious
    : section === 'roomTeams' ? featState.data.roomTeams : featState.data.teams;
  try {
    $('featuresSaveBtn').disabled = true;
    const payload = { section, value };
    if (section === 'plans') payload.options = featState.data.planOptions || {};
    const data = await api(featuresApi(featState.id), {
      method: 'POST', body: JSON.stringify(payload)
    });
    featState.data = data.config;
    featState.dirty = false;
    $('featDirty').hidden = true;
    toast('配置已保存，写回前已自动备份');
    renderFeaturesBody();
  } catch (e) {
    toast(`保存失败：${e.message}`, true);
  } finally {
    $('featuresSaveBtn').disabled = false;
  }
}

function closeFeatures() {
  $('featuresMask').hidden = true;
  featState.data = null;
  featState.dirty = false;
}

async function createInstance() {
    const app = state.apps.find((a) => a.id === state.activeApp);
  if (!confirm(`确定要在「${app?.name || ''}」下新建下一个实例吗？会创建序号文件夹、默认账号配置，并注册到 one_dragon.yml。`)) return;
  try {
    $('createBtn').disabled = true;
    const data = await api('/api/instances', {
      method: 'POST', body: JSON.stringify({ app: state.activeApp })
    });
    await loadInstances(true);
    toast(`已新建实例 ${data.id}`);
  } catch (e) {
    toast(`新建失败：${e.message}`, true);
  } finally {
    $('createBtn').disabled = false;
  }
}

$('tabs').addEventListener('click', (e) => {
  const toolBtn = e.target.closest('[data-tab="check"]');
  if (toolBtn) {
    switchView('check');
    return;
  }
  const giftBtn = e.target.closest('[data-tab="gift"]');
  if (giftBtn) {
    switchView('citygift');
    return;
  }
  const tplBtn = e.target.closest('[data-tab="templates"]');
  if (tplBtn) {
    switchView('templates');
    return;
  }
  const btn = e.target.closest('.tab[data-app]');
  if (!btn) return;
  const sameApp = btn.dataset.app === state.activeApp && state.view === 'accounts';
  if (!sameApp) {
    state.activeApp = btn.dataset.app;
    // 切换应用时收起明文账密，避免显示上一个应用的数据
    state.revealAll = false;
    state.revealed = {};
    $('revealAllBtn').textContent = '显示所有账密';
    $('revealAllBtn').classList.remove('active');
    $('searchInput').value = '';
    state.activeFilter = 'enabled';
    renderActiveFilter();
    loadInstances();
  }
  switchView('accounts');
});
$('grid').addEventListener('click', (e) => {
  const btn = e.target.closest('button[data-action]');
  if (!btn) return;
  if (btn.dataset.action === 'edit') openEdit(btn.dataset.id);
  if (btn.dataset.action === 'activate') setCurrentActive(btn.dataset.id);
  if (btn.dataset.action === 'toggle') toggleActive(btn.dataset.id, btn.dataset.enabled === 'true');
  if (btn.dataset.action === 'features') openFeatures(btn.dataset.id);
  if (btn.dataset.action === 'card-expire') scanCardExpire(btn.dataset.id, btn);
  if (btn.dataset.action === 'card-expire-clear') clearCardExpire(btn.dataset.id);
  if (btn.dataset.action === 'uid-detect') scanUid(btn.dataset.id, btn);
  if (btn.dataset.action === 'uid-clear') clearUid(btn.dataset.id);
});

async function scanCardExpire(id, btn) {
  if (!confirm(`将对「${state.activeApp}」实例 ${id} 识别小月卡剩余天数。\n\n会把绝区零窗口切到前台并截屏，请勿遮挡游戏界面。继续吗？`)) return;
  const original = btn.textContent;
  btn.disabled = true;
  btn.textContent = '识别中...';
  try {
    const data = await api(instanceApi(id, '/card-expire'), { method: 'POST', body: '{}' });
    toast(`已识别：剩余 ${data.days} 天，到期 ${data.cardExpire.expireDate}`);
    await loadInstances(true);
  } catch (e) {
    toast(`识别失败：${e.message}`, true);
    btn.disabled = false;
    btn.textContent = original;
  }
}

async function clearCardExpire(id) {
  if (!confirm(`确认清空「${state.activeApp}」实例 ${id} 的小月卡到期记录？\n\n适用于月卡已过期且不再续费的情况；清空后如需记录可重新截屏识别。`)) return;
  try {
    await api(instanceApi(id, '/card-expire'), {
      method: 'POST', body: JSON.stringify({ action: 'clear' })
    });
    toast(`实例 ${id} 的小月卡到期记录已清空`);
    await loadInstances(true);
  } catch (e) {
    toast(`清空失败：${e.message}`, true);
  }
}

async function scanUid(id, btn) {
  if (!confirm(`将对「${state.activeApp}」实例 ${id} 截屏识别右下角 UID。\n\n会把绝区零窗口切到前台并截屏，请确保游戏停在能看到右下角红色 UID 标签的界面，且未被遮挡。继续吗？`)) return;
  const original = btn.textContent;
  btn.disabled = true;
  btn.textContent = '识别中...';
  try {
    const data = await api(instanceApi(id, '/uid'), { method: 'POST', body: '{}' });
    const changed = data.previous && data.previous !== data.uid
      ? `（原 ${data.previous}）` : '';
    toast(`已识别 UID：${data.uid}${changed}`);
    await loadInstances(true);
  } catch (e) {
    toast(`识别失败：${e.message}`, true);
    btn.disabled = false;
    btn.textContent = original;
  }
}

async function clearUid(id) {
  if (!confirm(`确认清空「${state.activeApp}」实例 ${id} 已记录的 UID？\n\n仅删除本机网站项目里的 UID 记录，不会改动游戏账号配置。`)) return;
  try {
    await api(instanceApi(id, '/uid'), {
      method: 'POST', body: JSON.stringify({ action: 'clear' })
    });
    toast(`实例 ${id} 的 UID 记录已清空`);
    await loadInstances(true);
  } catch (e) {
    toast(`清空失败：${e.message}`, true);
  }
}
$('featTabs').addEventListener('click', (e) => {
  const btn = e.target.closest('.feat-tab');
  if (!btn) return;
  collectFeatures();
  featState.tab = btn.dataset.tab;
  renderFeatTabs();
  renderFeaturesBody();
});
$('featuresBody').addEventListener('change', (e) => {
  if (e.target.matches('input[data-room-team]')) {
    const room = Number(e.target.dataset.roomTeam);
    const team = Number(e.target.dataset.team);
    const rooms = Array.isArray(featState.data.roomTeams)
      ? [...featState.data.roomTeams] : [-1, -1, -1];
    while (rooms.length < 3) rooms.push(-1);
    if (e.target.checked) {
      // 一间一队：同一编队从其他房间移除
      for (let i = 0; i < 3; i++) if (i !== room && rooms[i] === team) rooms[i] = -1;
      rooms[room] = team;
    } else if (rooms[room] === team) {
      rooms[room] = -1;
    }
    featState.data.roomTeams = rooms.slice(0, 3);
    markFeatDirty();
    renderFeaturesBody();
    return;
  }
  if (e.target.matches('select[data-plan]')) {
    collectFeatures();
    const idx = Number(e.target.dataset.index);
    const key = e.target.dataset.list || 'plans';
    const p = featState.data[key]?.[idx];
    const field = e.target.dataset.plan;
    if (p && key === 'plans') {
      if (field === 'tab_name') {
        p.category_name = planCategories(p.tab_name)[0] || '';
        p.mission_type_name = '';
        p.mission_name = '';
      } else if (field === 'category_name') {
        p.mission_type_name = '';
        p.mission_name = '';
      } else if (field === 'mission_type_name') {
        p.mission_name = '';
      }
    }
    markFeatDirty();
    if (['tab_name', 'category_name', 'mission_type_name', 'mission_name'].includes(field)) renderFeaturesBody();
    return;
  }
  markFeatDirty();
});
$('featuresBody').addEventListener('input', markFeatDirty);
$('featuresBody').addEventListener('click', (e) => {
  const top = e.target.closest('[data-top]');
  if (top) {
    collectFeatures();
    const key = top.dataset.top === 'plans' ? 'plans' : 'notorious';
    const idx = Number(top.dataset.index);
    const arr = featState.data[key];
    if (idx > 0 && idx < arr.length) {
      const [item] = arr.splice(idx, 1);
      arr.unshift(item);
      markFeatDirty();
      renderFeaturesBody();
    }
    return;
  }
  const del = e.target.closest('[data-del]');
  if (del) {
    collectFeatures();
    const key = del.dataset.del === 'plans' ? 'plans'
      : del.dataset.del === 'notorious' ? 'notorious' : 'teams';
    featState.data[key].splice(Number(del.dataset.index), 1);
    markFeatDirty();
    renderFeaturesBody();
    return;
  }
  if (e.target.id === 'addPlanBtn') {
    collectFeatures();
    featState.data.plans.push({ tab_name: '训练', category_name: '', mission_type_name: '',
      mission_name: '', level: '默认等级', auto_battle_config: '全配队通用',
      run_times: 1, plan_times: 1, card_num: '默认数量', predefined_team_idx: 0,
      notorious_hunt_buff_num: 1, plan_id: '' });
    markFeatDirty();
    renderFeaturesBody();
    return;
  }
  if (e.target.id === 'addNotoriousBtn') {
    collectFeatures();
    const types = planMissionTypes('训练', '恶名狩猎');
    featState.data.notorious.push({
      tab_name: '训练', category_name: '恶名狩猎',
      mission_type_name: (types[0] && (typeof types[0] === 'string' ? types[0] : types[0].value)) || '',
      mission_name: null, level: '默认等级', auto_battle_config: '全配队通用',
      run_times: 0, plan_times: 1, predefined_team_idx: 0, notorious_hunt_buff_num: 1,
      plan_id: (crypto.randomUUID ? crypto.randomUUID() : `plan-${Date.now()}-${Math.floor(Math.random() * 100000)}`),
    });
    markFeatDirty();
    renderFeaturesBody();
    return;
  }
  if (e.target.id === 'addTeamBtn') {
    collectFeatures();
    featState.data.teams.push({ name: `编队${featState.data.teams.length + 1}`,
      auto_battle: '全配队通用', agent_id_list: [] });
    markFeatDirty();
    renderFeaturesBody();
  }
});
$('featuresSaveBtn').addEventListener('click', saveFeatures);
$('featuresCloseBtn').addEventListener('click', closeFeatures);
$('featuresCancelBtn').addEventListener('click', closeFeatures);
$('featuresMask').addEventListener('click', (e) => { if (e.target === $('featuresMask')) closeFeatures(); });
$('activeFilter').addEventListener('click', (e) => {
  const btn = e.target.closest('.seg');
  if (!btn) return;
  state.activeFilter = btn.dataset.value;
  renderActiveFilter();
  render();
});
$('refreshBtn').addEventListener('click', () => Promise.all([loadInstances(true), preloadTabCounts()]));
$('createBtn').addEventListener('click', createInstance);
$('revealAllBtn').addEventListener('click', toggleRevealAll);
$('syncBar').addEventListener('click', (e) => {
  const btn = e.target.closest('[data-sync-to]');
  if (btn) openSync(btn.dataset.syncTo);
});
$('syncCloseBtn').addEventListener('click', closeSync);
$('syncCancelBtn').addEventListener('click', closeSync);
$('syncConfirmBtn').addEventListener('click', confirmSync);
$('syncMask').addEventListener('click', (e) => { if (e.target === $('syncMask')) closeSync(); });
$('closeBtn').addEventListener('click', closeEdit);
$('cancelBtn').addEventListener('click', closeEdit);
$('saveBtn').addEventListener('click', saveEdit);
$('modalMask').addEventListener('click', (e) => { if (e.target === $('modalMask')) closeEdit(); });
// ========== 检查工具（体力 / 悬赏） ==========
let checkTool = 'stamina';
let reportSeq = 0;  // 防止切换目录时的旧请求覆盖新结果
const checkDefaults = {};
const STAMINA_THRESHOLD_KEY = 'am_stamina_threshold_v2';
let runAccountsEdited = false;  // 用户是否手动改过运行账号框（改过就不再自动填入）

// 体力阈值：默认 60；本地记忆上次设置，非法输入回退默认值。
function initCheckThreshold() {
  let saved = 60;
  try { saved = Number(localStorage.getItem(STAMINA_THRESHOLD_KEY)) || 60; } catch (e) { /* ignore */ }
  $('checkThreshold').value = String(saved >= 1 && saved <= 999 ? Math.round(saved) : 60);
}
function getCheckThreshold() {
  const n = Number($('checkThreshold').value);
  return Number.isFinite(n) && n >= 1 && n <= 999 ? Math.round(n) : 60;
}

async function initCheckTools() {
  initCheckThreshold();
  try {
    const data = await api('/api/check/defaults', { method: 'POST', body: '{}' });
    Object.assign(checkDefaults, data.tools || {});
    setCheckDir(checkTool);
  } catch (e) {
    $('checkHint').textContent = '默认目录加载失败，可手动输入';
  }
}

// 悬赏检查：把可编辑框里的账号名转换为 idx 并启动对应软件
async function runSelectedAccounts() {
  const names = $('runAccountsInput').value.trim();
  const hint = $('runAccountsHint');
  hint.className = 'run-accounts-hint';
  if (!names) {
    hint.textContent = '请先输入账号名（例如：01 02 03）';
    hint.className = 'run-accounts-hint error';
    return;
  }
  const app = (checkDefaults[checkTool] || {}).app || 'kongdong';
  const btn = $('runAccountsBtn');
  btn.disabled = true;
  hint.textContent = '正在启动…';
  try {
    const data = await api('/api/run-accounts', {
      method: 'POST', body: JSON.stringify({ app, names })
    });
    if (data.ok) {
      hint.textContent = `已启动 ${data.names.join(' ')}（idx: ${data.ids.join(',')}）· ${data.appName} · 请勿动鼠标键盘`;
      hint.className = 'run-accounts-hint ok';
    } else {
      hint.textContent = data.error || '启动失败';
      hint.className = 'run-accounts-hint error';
    }
  } catch (e) {
    hint.textContent = `启动失败：${e.message}`;
    hint.className = 'run-accounts-hint error';
  } finally {
    btn.disabled = false;
  }
}

const CHECK_DIR_KEY = 'am_check_dir_';
const CITY_DIR_KEY = 'am_city_dir';
const TPL_ROOT_KEY = 'am_tpl_root';

function dirKey(targetId) {
  if (targetId === 'cityDir') return CITY_DIR_KEY;
  if (targetId === 'templateRoot') return TPL_ROOT_KEY;
  return CHECK_DIR_KEY + checkTool;
}

function saveDir(targetId, value) {
  if (targetId === 'appRoot') return;  // 软件配置目录保存在服务端 config.json
  try { localStorage.setItem(dirKey(targetId), value || ''); } catch (e) { /* 隐私模式下忽略 */ }
}

function setCheckDir(tool) {
  const d = checkDefaults[tool];
  let remembered = '';
  try { remembered = localStorage.getItem(CHECK_DIR_KEY + tool) || ''; } catch (e) { /* ignore */ }
  if (remembered) {
    $('checkDir').value = remembered;
    $('checkHint').textContent = `上次选择：${remembered}`;
  } else {
    $('checkDir').value = d ? (d.folder || '') : '';
    $('checkHint').textContent = d ? `默认：${d.name}` : '';
  }
  loadStoredReport();
}

// 选中目录后优先展示 report 里已有的结果，不重新跑识别
async function loadStoredReport() {
  const seq = ++reportSeq;
  const folder = $('checkDir').value.trim();
  if (!folder) {
    $('checkResult').hidden = true;
    return;
  }
  try {
    const data = await api('/api/check/report', {
      method: 'POST', body: JSON.stringify({
        tool: checkTool, folder, threshold: getCheckThreshold()
      })
    });
    if (seq !== reportSeq) return;  // 目录已再次变化，丢弃旧结果
    clearCheckImages();
    state.checkFolder = data.folder || folder;
    renderCheckResult(data);
    $('checkHint').textContent = `已读取报告 · ${data.reportTime || ''}`;
  } catch (e) {
    if (seq !== reportSeq) return;
    $('checkResult').hidden = true;
    const d = checkDefaults[checkTool];
    $('checkHint').textContent = `${d ? `默认：${d.name} · ` : ''}暂无已保存报告，点「开始检查」生成`;
  }
}

function switchCheckTool(tool) {
  checkTool = tool;
  document.querySelectorAll('#checkTabs .check-tab').forEach((b) => {
    b.classList.toggle('active', b.dataset.tool === tool);
  });
  $('thresholdWrap').hidden = tool !== 'stamina';  // 阈值只对体力检查有意义
  $('runAccountsWrap').hidden = tool !== 'bounty';  // 运行账号只对悬赏检查有意义
  if (tool === 'bounty') runAccountsEdited = false;  // 进入悬赏检查时允许重新自动填入
  setCheckDir(tool);
  $('checkResult').hidden = true;
}

// 文件夹选择：优先系统原生窗口，不可用时降级为网页目录浏览
const pickerState = { path: '', selected: '' };
let pickerTarget = 'checkDir';

function onPickedFolder() {
  if (pickerTarget === 'cityDir') {
    // 城募检测必须由用户点「开始检测」触发，选目录只填路径
    $('cityHint').textContent = `已选择：${$('cityDir').value.trim()}，点「开始检测」扫描`;
    return;
  }
  if (pickerTarget === 'templateRoot') return;
  loadStoredReport();
}

async function chooseFolder(targetId = 'checkDir') {
  pickerTarget = targetId;
  const btn = targetId === 'cityDir' ? $('cityPickBtn')
    : targetId === 'templateRoot' ? $('templatePickBtn')
    : targetId === 'appRoot' ? $('rootPickBtn') : $('checkPickBtn');
  const originalLabel = btn.textContent;
  // 配置目录只在 rootPath 里展示，没有同名的 input；用 state.root 作为初始路径。
  const targetInput = $(targetId);
  const initial = targetInput
    ? targetInput.value.trim()
    : (targetId === 'appRoot' ? (state.roots[state.activeApp] || state.root || '') : '');
  btn.disabled = true;
  btn.textContent = '选择中...';
  try {
    const data = await api('/api/folder/pick', {
      method: 'POST', body: JSON.stringify({ initial })
    });
    if (data.ok && data.path) {
      if (pickerTarget === 'appRoot') {
        updateAppRoot(data.path);
      } else {
        $(pickerTarget).value = data.path;
        saveDir(pickerTarget, data.path);
        const hint = pickerTarget === 'cityDir' ? $('cityHint')
          : pickerTarget === 'templateRoot' ? null : $('checkHint');
        if (hint) hint.textContent = `已选择：${data.path}`;
        onPickedFolder();
      }
    } else if (!data.ok) {
      openPicker(initial);  // 无原生弹窗组件，降级
    } else if (data.error) {
      toast(data.error, true);
    }
    // 用户点取消时 data.path 为空，保持原值不变
  } catch (e) {
    toast(`选择文件夹失败：${e.message}`, true);
  } finally {
    btn.disabled = false;
    btn.textContent = originalLabel;
  }
}

function closePicker() {
  $('pickerMask').hidden = true;
  pickerState.selected = '';
}

async function openPicker(initial) {
  pickerState.selected = '';
  $('pickerMask').hidden = false;
  await loadPicker(initial || '');
}

async function loadPicker(path) {
  try {
    const data = await api('/api/folder/browse', {
      method: 'POST', body: JSON.stringify({ path })
    });
    pickerState.path = data.path;
    pickerState.selected = '';
    $('pickerPath').value = data.path;
    $('pickerSub').textContent = data.current;
    $('pickerUpBtn').disabled = data.parent === null;
    $('pickerUpBtn').dataset.parent = data.parent || '';
    $('pickerList').innerHTML = data.dirs.length
      ? data.dirs.map((d) => `
        <div class="picker-row" data-path="${escapeHtml(d.path)}">
          <span class="folder-icon">&#9626;</span><span>${escapeHtml(d.name)}</span>
        </div>`).join('')
      : '<div class="picker-empty">该文件夹下没有子文件夹</div>';
  } catch (e) {
    toast(`读取目录失败：${e.message}`, true);
  }
}

function confirmPicker() {
  const target = pickerState.selected || pickerState.path;
  if (!target) {
    toast('请先选择文件夹', true);
    return;
  }
  if (pickerTarget === 'appRoot') {
    closePicker();
    updateAppRoot(target);
    return;
  }
  $(pickerTarget).value = target;
  saveDir(pickerTarget, target);
  const hint = pickerTarget === 'cityDir' ? $('cityHint')
    : pickerTarget === 'templateRoot' ? null : $('checkHint');
  if (hint) hint.textContent = `已选择：${target}`;
  closePicker();
  onPickedFolder();
}

async function runCheck() {
  const btn = $('checkRunBtn');
  const folder = $('checkDir').value.trim();
  btn.disabled = true;
  btn.textContent = '检查中...';
  $('checkHint').textContent = '正在识别截图，可能需要几十秒到几分钟';
  $('checkResult').hidden = true;
  try {
    const data = await api('/api/check', {
      method: 'POST', body: JSON.stringify({
        tool: checkTool, folder, threshold: getCheckThreshold()
      })
    });
    reportSeq++;  // 作废可能还在进行中的报告读取
    clearCheckImages();
    state.checkFolder = data.folder || folder;
    renderCheckResult(data);
    $('checkHint').textContent = data.warning
      ? `完成 · ${data.warning}`
      : `完成并已保存到 ${data.reportDir || data.folder}`;
  } catch (e) {
    $('checkHint').textContent = `检查失败：${e.message}`;
    toast(`检查失败：${e.message}`, true);
  } finally {
    btn.disabled = false;
    btn.textContent = '开始检查';
  }
}

function clearCheckImages() {
  closeImageModal();
  state.checkImageUrls.forEach((url) => URL.revokeObjectURL(url));
  state.checkImageUrls = [];
}

async function fetchCheckImage(file) {
  const res = await fetch('/api/check/image', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Token': TOKEN },
    body: JSON.stringify({ folder: state.checkFolder, file })
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.error || `HTTP ${res.status}`);
  }
  return res.blob();
}

async function fillCheckThumb(img) {
  const holder = img.parentElement;
  try {
    const blob = await fetchCheckImage(img.dataset.file);
    const url = URL.createObjectURL(blob);
    state.checkImageUrls.push(url);
    img.src = url;
    img.alt = `账号 ${img.dataset.account} 的截图`;
  } catch (e) {
    holder.textContent = '截图不可用';
    holder.title = e.message;
  }
}

async function openCheckImage(file, title) {
  if (!file) return;
  $('imageTitle').textContent = title || '截图预览';
  $('imageSub').textContent = file;
  $('imagePreview').hidden = true;
  $('imagePreview').removeAttribute('src');
  $('imageLoading').hidden = false;
  $('imageMask').hidden = false;
  try {
    const blob = await fetchCheckImage(file);
    const url = URL.createObjectURL(blob);
    state.checkImageUrls.push(url);
    $('imagePreview').src = url;
    $('imagePreview').hidden = false;
    $('imageLoading').hidden = true;
  } catch (e) {
    $('imageLoading').textContent = `加载失败：${e.message}`;
  }
}

function closeImageModal() {
  $('imageMask').hidden = true;
  $('imagePreview').hidden = true;
  $('imagePreview').removeAttribute('src');
  $('imageLoading').hidden = false;
  $('imageLoading').textContent = '加载中...';
}

function renderCheckResult(data) {
  $('checkResult').hidden = false;
  // 悬赏检查：把有问题的账号名默认填入可编辑框；用户已手动改过则不覆盖
  if (checkTool === 'bounty') {
    $('runAccountsWrap').hidden = false;
    if (!runAccountsEdited) {
      const names = data.bad.map((a) => String(a.account || '').trim()).filter(Boolean);
      $('runAccountsInput').value = names.join(' ');
    }
  }
  const badSet = new Set(data.bad.map((a) => a.account));
  $('checkSummary').innerHTML = `
    <span class="source">${data.source === 'report'
      ? `已保存报告 · ${escapeHtml(data.reportTime || '')}`
      : '本次检查'}</span>
    ${data.threshold ? `<span>体力阈值 <b>${escapeHtml(String(data.threshold))}</b></span>` : ''}
    <span>截图 <b>${data.total_images}</b></span>
    <span>账号 <b>${data.total_accounts}</b></span>
    <span class="bad">待处理 <b>${data.bad_count}</b></span>
    ${data.missing_count ? `<span class="bad">未截图 <b>${data.missing_count}</b></span>` : ''}
    ${data.no_coffee_count ? `<span class="bad">未喝咖啡 <b>${data.no_coffee_count}</b></span>` : ''}
    ${data.unclaimed_count ? `<span class="bad">日常未领取 <b>${data.unclaimed_count}</b></span>` : ''}
    <span>目录 <b>${escapeHtml(data.folder)}</b></span>`;

  // 重点区域：只展示需要处理的账号，并直接给出对应截图
  $('checkBadCount').textContent = data.bad_count
    ? `共 ${data.bad_count} 个（含未截图账号，按最后一次有效截图判定）`
    : '全部账号已达标';
  $('checkBadList').innerHTML = data.bad.length
    ? data.bad.map((a) => `
      <div class="bad-card ${a.no_shot ? 'no-shot' : ''} ${a.coffee === '未喝咖啡' ? 'no-coffee' : ''} ${a.claim === '未领取' ? 'unclaimed' : ''}">
        <div class="bad-thumb">
          ${a.file ? `<img data-file="${escapeHtml(a.file)}" data-account="${escapeHtml(a.account)}" alt="加载中">` : (a.no_shot ? '未截图' : '无截图')}
        </div>
        <div class="bad-info">
          <h4>账号 ${escapeHtml(a.account)} · ${escapeHtml(a.conclusion)}</h4>
          ${a.no_shot ? '' : `<div class="bad-line"><span>识别结果</span><span>${escapeHtml(a.value || '-')}</span></div>`}
          ${a.coffee === '未喝咖啡' ? `<div class="bad-line coffee-line"><span>咖啡提示</span><span>${escapeHtml(a.coffeeText || '日常面板出现「品尝1次咖啡」')}</span></div>` : ''}
          ${a.claim === '未领取' ? `<div class="bad-line claim-line"><span>日常领取</span><span>活跃度奖励未领取（红色感叹号）</span></div>` : ''}
          <div class="bad-line"><span>截图时间</span><span>${escapeHtml(a.time || '-')}</span></div>
          ${a.no_shot ? '' : `<div class="bad-line"><span>界面</span><span>${escapeHtml(a.screen || '-')}</span></div>`}
          ${a.note ? `<div class="bad-note">${escapeHtml(a.note)}</div>` : ''}
          ${a.file ? `<div class="bad-line"><span>截图</span><span class="check-shot" data-file="${escapeHtml(a.file)}">查看大图</span></div>` : ''}
          ${(a.shots || []).length > 1 ? `
            <details class="bad-shots">
              <summary>该账号共 ${a.shots.length} 张截图</summary>
              <div class="shot-links">${a.shots.map((s) => `
                <span class="check-shot" data-file="${escapeHtml(s.file)}" title="${escapeHtml(s.screen)} · ${escapeHtml(s.value)}">
                  ${escapeHtml(s.time)}</span>`).join('')}</div>
            </details>` : ''}
        </div>
      </div>`).join('')
    : '<div class="picker-empty">本次检查没有发现需要处理的账号</div>';
  document.querySelectorAll('#checkBadList img[data-file]').forEach(fillCheckThumb);

  // 明细区域：保留逐账号表格，并加一列截图入口
  const cols = ['账号', '最后时间', '界面', '结果', '结论', '备注', '截图'];
  const rows = data.accounts.map((a) => `
    <tr class="${badSet.has(a.account) ? 'is-bad' : ''}">
      <td>${escapeHtml(a.account)}</td>
      <td>${escapeHtml(a.time)}</td>
      <td>${escapeHtml(a.screen)}</td>
      <td>${escapeHtml(a.value || '-')}</td>
      <td>${escapeHtml(a.conclusion)}</td>
      <td>${escapeHtml(a.note)}</td>
      <td>${a.file ? `<span class="check-shot" data-file="${escapeHtml(a.file)}">查看</span>` : '-'}</td>
    </tr>`).join('');
  $('checkTableWrap').innerHTML = `
    <table class="check-table">
      <thead><tr>${cols.map((c) => `<th>${c}</th>`).join('')}</tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
}

// ---------------- 城募赠礼检测 ----------------
async function initCityGift() {
  let remembered = '';
  try { remembered = localStorage.getItem(CITY_DIR_KEY) || ''; } catch (e) { /* ignore */ }
  if (remembered) {
    $('cityDir').value = remembered;
    $('cityHint').textContent = `上次选择：${remembered}，点「开始检测」扫描`;
    return;
  }
  try {
    const data = await api('/api/city-gift/defaults', { method: 'POST', body: '{}' });
    $('cityDir').value = data.folder || '';
    $('cityHint').textContent = data.folder ? '默认目录已填入，点「开始检测」扫描' : '';
  } catch (e) {
    $('cityHint').textContent = '默认目录加载失败，可手动输入';
  }
}

async function runCityGift() {
  const btn = $('cityRunBtn');
  const folder = $('cityDir').value.trim();
  btn.disabled = true;
  btn.textContent = '检测中...';
  $('cityHint').textContent = '正在扫描截图，可能需要几十秒';
  $('cityResult').hidden = true;
  try {
    const data = await api('/api/city-gift/scan', {
      method: 'POST', body: JSON.stringify({ folder })
    });
    state.cityLoaded = true;
    state.cityClaimable = data.claimable_count;
    clearCheckImages();
    state.checkFolder = data.folder || folder;
    renderCityGift(data);
    renderTabs();
    $('cityHint').textContent = `完成 · ${data.folder}`;
  } catch (e) {
    $('cityHint').textContent = `检测失败：${e.message}`;
    toast(`检测失败：${e.message}`, true);
  } finally {
    btn.disabled = false;
    btn.textContent = '开始检测';
  }
}

function renderCityGift(data) {
  $('cityResult').hidden = false;
  $('citySummary').innerHTML = `
    <span class="source">本次检测</span>
    <span>城募截图 <b>${data.total_images}</b></span>
    <span>账号 <b>${data.total_accounts}</b></span>
    <span class="bad">可领取 <b>${data.claimable_count}</b></span>
    <span>目录 <b>${escapeHtml(data.folder)}</b></span>`;
  $('cityGiftCount').textContent = data.claimable_count
    ? `共 ${data.claimable_count} 个账号可领取` : '没有发现可领取的账号';
  $('cityGiftList').innerHTML = data.claimable.length
    ? data.claimable.map((a) => `
      <div class="gift-card">
        <div class="bad-thumb">
          ${a.file ? `<img data-file="${escapeHtml(a.file)}" data-account="${escapeHtml(a.account)}" alt="加载中">` : '无截图'}
        </div>
        <div class="bad-info">
          <h4>账号 ${escapeHtml(a.account)} · 可领取</h4>
          <div class="bad-line"><span>截图时间</span><span>${escapeHtml(a.time || '-')}</span></div>
          <div class="bad-line"><span>红标像素</span><span>${a.red}</span></div>
          ${a.file ? `<div class="bad-line"><span>截图</span><span class="check-shot" data-file="${escapeHtml(a.file)}">查看大图</span></div>` : ''}
        </div>
      </div>`).join('')
    : '<div class="picker-empty">没有发现带有红标的城募截图</div>';
  document.querySelectorAll('#cityGiftList img[data-file]').forEach(fillCheckThumb);

  const cols = ['账号', '截图时间', '界面', '结论', '红标像素', '截图'];
  const rows = data.accounts.map((a) => `
    <tr class="${a.claimable ? 'is-bad' : ''}">
      <td>${escapeHtml(a.account)}</td>
      <td>${escapeHtml(a.time)}</td>
      <td>${escapeHtml(a.screen)}</td>
      <td>${a.claimable ? '可领取' : '无可领取标记'}</td>
      <td>${a.red}</td>
      <td>${a.file ? `<span class="check-shot" data-file="${escapeHtml(a.file)}">查看</span>` : '-'}</td>
    </tr>`).join('');
  $('cityTableWrap').innerHTML = `
    <table class="check-table">
      <thead><tr>${cols.map((c) => `<th>${c}</th>`).join('')}</tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
}

async function initCompendium() {
  try {
    state.compendium = await api('/api/compendium/options');
  } catch (e) {
    state.compendium = null;
    console.warn('compendium options failed', e);
  }
}

// ---------------- 配置模板批量应用 ----------------
async function initTemplates() {
  try {
    const data = await api('/api/templates');
    state.templates = data.templates || [];
    state.templateRoots = data.roots || [];
    let savedRoot = '';
    try { savedRoot = localStorage.getItem(TPL_ROOT_KEY) || ''; } catch (e) { /* ignore */ }
    $('templateRoot').value = savedRoot || state.templateRoots[0]?.root || '';
    renderTemplateList();
    renderTemplateRoots();
    if (state.templates.length) selectTemplate(state.templates[0].id);
  } catch (e) {
    toast(`模板加载失败：${e.message}`, true);
  }
}

function renderTemplateList() {
  $('templateList').innerHTML = state.templates.map((t) => `
    <button class="tpl-item ${t.id === state.templateId ? 'active' : ''}" data-id="${escapeHtml(t.id)}">
      <strong>${escapeHtml(t.name)}</strong><span>${escapeHtml(t.desc)}</span>
    </button>`).join('');
}

function renderTemplateRoots() {
  $('templateRoots').innerHTML = state.templateRoots.map((r) =>
    `<button type="button" data-root="${escapeHtml(r.root)}">${escapeHtml(r.name)}</button>`).join('');
}

function selectTemplate(id) {
  const t = state.templates.find((x) => x.id === id);
  if (!t) return;
  state.templateId = id;
  $('templateEditor').value = JSON.stringify(t.content, null, 2);
  $('templateResult').hidden = true;
  renderTemplateList();
}

async function saveTemplate() {
  let content;
  try {
    content = JSON.parse($('templateEditor').value);
  } catch (e) {
    toast(`JSON 格式错误：${e.message}`, true);
    return;
  }
  try {
    await api('/api/templates/save', {
      method: 'POST', body: JSON.stringify({ id: state.templateId, content })
    });
    const fresh = await api('/api/templates');
    state.templates = fresh.templates || [];
    selectTemplate(state.templateId);
    toast('模板已保存');
  } catch (e) {
    toast(`保存失败：${e.message}`, true);
  }
}

function resetTemplate() {
  const t = state.templates.find((x) => x.id === state.templateId);
  if (!t) return;
  $('templateEditor').value = JSON.stringify(t.content, null, 2);
  toast('已恢复为已保存内容');
}

async function applyTemplate() {
  if (!state.templateId) return;
  const root = $('templateRoot').value.trim();
  const accounts = $('templateAccounts').value.trim();
  const t = state.templates.find((x) => x.id === state.templateId);
  if (!root) {
    toast('请先填写配置目录', true);
    return;
  }
  const scope = accounts ? `账号 ${accounts}` : '全部数字账号目录';
  if (!confirm(`即将把模板「${t.name}」写入：\n${root}\n${scope}\n\n覆盖前会自动生成备份。确定继续吗？`)) return;
  const btn = $('templateApplyBtn');
  btn.disabled = true;
  btn.textContent = '应用中...';
  try {
    const data = await api('/api/templates/apply', {
      method: 'POST', body: JSON.stringify({ id: state.templateId, configRoot: root, accounts })
    });
    $('templateResult').hidden = false;
    $('templateSummary').innerHTML = `
      <span class="source">应用完成</span>
      <span>账号 <b>${data.accounts.length}</b></span>
      <span>写入文件 <b>${data.written.length}</b></span>
      <span>新建 <b>${data.created.length}</b></span>`;
    const rows = [
      ...data.written.map((f) => `<tr><td>覆盖</td><td>${escapeHtml(f)}</td></tr>`),
      ...data.created.map((f) => `<tr><td>新建</td><td>${escapeHtml(f)}</td></tr>`),
    ].join('');
    $('templateFileList').innerHTML = `
      <table class="check-table"><thead><tr><th>操作</th><th>文件</th></tr></thead><tbody>${rows}</tbody></table>`;
    toast(`已应用到 ${data.accounts.length} 个账号`);
  } catch (e) {
    toast(`应用失败：${e.message}`, true);
  } finally {
    btn.disabled = false;
    btn.textContent = '应用到账号配置';
  }
}

function renderActiveFilter() {
  document.querySelectorAll('#activeFilter .seg').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.value === state.activeFilter);
  });
}

$('searchInput').addEventListener('input', render);
$('checkRunBtn').addEventListener('click', runCheck);
$('checkReportBtn').addEventListener('click', loadStoredReport);
$('runAccountsBtn').addEventListener('click', runSelectedAccounts);
$('runAccountsInput').addEventListener('input', () => { runAccountsEdited = true; });
$('checkThreshold').addEventListener('change', (e) => {
  const n = Number(e.target.value);
  const safe = Number.isFinite(n) && n >= 1 && n <= 999 ? Math.round(n) : 60;
  e.target.value = String(safe);
  try { localStorage.setItem(STAMINA_THRESHOLD_KEY, String(safe)); } catch (err) { /* ignore */ }
  loadStoredReport();  // 按新阈值重判已保存的报告，无需重跑识别
});
$('checkDir').addEventListener('change', (e) => {
  saveDir('checkDir', e.target.value.trim());
  loadStoredReport();
});
$('checkDir').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') {
    e.preventDefault();
    saveDir('checkDir', e.target.value.trim());
    loadStoredReport();
  }
});
$('cityDir').addEventListener('change', (e) => saveDir('cityDir', e.target.value.trim()));
$('cityDir').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') {
    e.preventDefault();
    saveDir('cityDir', e.target.value.trim());
  }
});
$('checkPickBtn').addEventListener('click', () => chooseFolder('checkDir'));
$('cityPickBtn').addEventListener('click', () => chooseFolder('cityDir'));
$('rootPickBtn').addEventListener('click', () => chooseFolder('appRoot'));
$('templatePickBtn').addEventListener('click', () => chooseFolder('templateRoot'));
$('templateRoot').addEventListener('change', (e) => saveDir('templateRoot', e.target.value.trim()));
$('templateList').addEventListener('click', (e) => {
  const item = e.target.closest('.tpl-item');
  if (item) selectTemplate(item.dataset.id);
});
$('templateRoots').addEventListener('click', (e) => {
  const btn = e.target.closest('button[data-root]');
  if (!btn) return;
  $('templateRoot').value = btn.dataset.root;
  saveDir('templateRoot', btn.dataset.root);
});
$('templateSaveBtn').addEventListener('click', saveTemplate);
$('templateResetBtn').addEventListener('click', resetTemplate);
$('templateApplyBtn').addEventListener('click', applyTemplate);
$('cityRunBtn').addEventListener('click', runCityGift);
$('cityResult').addEventListener('click', (e) => {
  const shot = e.target.closest('.check-shot, .bad-thumb img[data-file]');
  if (!shot) return;
  let title = '截图预览';
  if (shot.dataset.account) title = `账号 ${shot.dataset.account} · 截图预览`;
  openCheckImage(shot.dataset.file, title);
});
$('imageCloseBtn').addEventListener('click', closeImageModal);
$('imageMask').addEventListener('click', (e) => {
  if (e.target === $('imageMask')) closeImageModal();
});
$('checkResult').addEventListener('click', (e) => {
  const shot = e.target.closest('.check-shot, .bad-thumb img[data-file]');
  if (!shot) return;
  let title = '截图预览';
  if (shot.dataset.account) {
    title = `账号 ${shot.dataset.account} · 截图预览`;
  } else {
    const heading = shot.closest('.bad-card')?.querySelector('h4')?.textContent;
    if (heading) title = `${heading} · 截图预览`;
  }
  openCheckImage(shot.dataset.file, title);
});
$('pickerCloseBtn').addEventListener('click', closePicker);
$('pickerCancelBtn').addEventListener('click', closePicker);
$('pickerMask').addEventListener('click', (e) => { if (e.target === $('pickerMask')) closePicker(); });
$('pickerSelectBtn').addEventListener('click', confirmPicker);
$('pickerUpBtn').addEventListener('click', (e) => loadPicker(e.currentTarget.dataset.parent));
$('pickerGoBtn').addEventListener('click', () => loadPicker($('pickerPath').value.trim()));
$('pickerPath').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') { e.preventDefault(); loadPicker(e.target.value.trim()); }
});
$('pickerList').addEventListener('click', (e) => {
  const row = e.target.closest('.picker-row');
  if (!row) return;
  document.querySelectorAll('#pickerList .picker-row').forEach((x) => x.classList.remove('selected'));
  row.classList.add('selected');
  pickerState.selected = row.dataset.path;
});
$('pickerList').addEventListener('dblclick', (e) => {
  const row = e.target.closest('.picker-row');
  if (row) loadPicker(row.dataset.path);
});
$('checkTabs').addEventListener('click', (e) => {
  const btn = e.target.closest('.check-tab');
  if (btn) switchCheckTool(btn.dataset.tool);
});
document.addEventListener('keydown', (e) => {
  if (e.key !== 'Escape') return;
  closeEdit();
  closeSync();
  closeFeatures();
  closePicker();
  closeImageModal();
});

initCheckTools();
initCompendium();
initCityGift();
initTemplates();
bootstrap();
