const roles = ['一作', '二作', '协作建议'];
const choices = {
  expression: ['表达清楚', '需澄清', '存在歧义', '与本意不符', '待讨论'],
  decision: ['保留', '修改', '拆分', '合并', '移位', '暂缓', '不采用', '补入'],
  read: ['已对原文核对', '对照原文及译文', '仅读辅助译文', '尚未取得原文', '需要再查'],
  direction: ['支持', '反向', '混合', '不可比', '未决', '不适用'],
  strength: ['强', '中', '弱', '无直接证据', '未决', '不适用'],
  flag: ['待讨论', '已处理'],
  risk: ['核心', '局部', '背景', '不适用'],
  comparison: ['对应', '部分对应', '不对应', '待核'],
};
const fields = {
  s: new Set('expression opinion decision zh en enRequest origin target suggestion flag customSource limitNote risk comparison compareNote'.split(' ')),
  e: new Set('direction strength read reason pin counter suggestion quote translation model translationNote'.split(' ')),
  p: new Set('logic zh en suggestion placement'.split(' ')),
};
const browserSchema = 'ew-review-v1';
const eventSchema = 'ew-events-v1';
const draftWarning = '浏览器暂存不可用，关闭前请完成保存或导出';
const batchSize = 48;
const importLimit = 20000;
const K = (role, scope, field) => [role, scope, field].join('|');
const key = ({role, scope, field}) => K(role, scope, field);
const uuid = () => [...crypto.getRandomValues(new Uint32Array(3))]
  .map(n => n.toString(16).padStart(8, '0')).join('');
const version = n => Number.isSafeInteger(n) && n >= 0;
const validText = s => typeof s === 'string' && !/[\u0000\uD800-\uDFFF]/u.test(s);

function fromRows(rows) {
  const latest = new Map();
  for (const row of rows) {
    const k = key(row);
    if (!latest.has(k) || latest.get(k).rev < row.rev) latest.set(k, row);
  }
  return latest;
}

export function createReviewStore(data) {
  const advisory = new URLSearchParams(location.search).get('role') === 'assistant';
  const {dataset, workspace} = data;
  if (!workspace || typeof workspace !== 'string') throw Error('请升级本机服务并重新载入审阅台');
  const base = 'ew-review:' + dataset + ':' + workspace + ':';
  const recoverable = new WeakSet();
  let detached = false;
  const detachedMessage = '稿件或记录目录已变，已停止同步。请即时备份当前窗口，再打开原记录目录';
  const txName = base + 'queue-' + uuid();
  const signalName = base + 'saved';
  const items = new Map(data.items.map(item => [item.id, item]));
  const previousItems = new Map(data.previousItems.map(item => [item.id, item]));
  const scopes = new Set();
  for (const item of items.values()) {
    scopes.add('s:' + item.id);
    if (item.group) scopes.add('p:' + item.group);
    for (const source of item.sources) scopes.add('e:' + source.id);
  }

  const db = new Map();
  const queue = new Map();
  const conflicts = new Map();
  const deferredModes = new Set();
  let cursor = 0, session = '', timer = 0, writing = null, refreshing = null;
  let serviceError = '', draftError = '', ok = false, composing = null, refreshPending = false;

  function validate(row) {
    if (!row || !roles.includes(row.role) || !scopes.has(row.scope) ||
        !validText(row.value) || row.value.length > 130000 ||
        (row.value.length > 65000 && [...row.value].length > 65000)) {
      throw Error('存在未识别的位置、记录人或无效内容');
    }
    const {role, scope, field, value} = row;
    const isMark = scope[0] === 's' && typeof field === 'string' && /^mark_[a-z0-9]{12,40}$/.test(field);
    if (!fields[scope[0]].has(field) && !isMark) throw Error('未知记录类型');
    if (advisory && role !== roles[2]) throw Error('协作窗口仅可记录建议');
    if ((role === roles[2]) !== (field === 'suggestion')) throw Error('作者记录与协作建议分开保存');
    if (value && choices[field] && !choices[field].includes(value)) throw Error('记录中包含未知选择');
    if (isMark && value) {
      let mark;
      try { mark = JSON.parse(value); } catch { throw Error('无效划注'); }
      if (!mark || !['en', 'zh', 'old'].includes(mark.lane) || !validText(mark.text) ||
          !mark.text.length || mark.text.length > 10000 || !validText(mark.note) || !version(mark.start)) {
        throw Error('无效划注');
      }
      const item = items.get(scope.slice(2));
      const previous = previousItems.get(item.oldId);
      const origin = mark.lane === 'old' ? (previous?.en || previous?.zh || '') : item[mark.lane];
      if (origin.slice(mark.start, mark.start + mark.text.length) !== mark.text) {
        throw Error('划注未匹配当前底稿');
      }
    }
  }

  function val(role, scope, field) {
    const k = K(role, scope, field);
    return queue.get(k)?.value ?? db.get(k)?.value ?? '';
  }

  function current(includeBlank = false) {
    const latest = new Map(db);
    for (const [k, row] of queue) latest.set(k, {...row, rev: row.prior, pending: true});
    return [...latest.values()].filter(row => includeBlank || row.value !== '');
  }

  function revision(role, scope, field) {
    const k = K(role, scope, field);
    return queue.get(k)?.prior ?? db.get(k)?.rev ?? 0;
  }

  function state() {
    return {
      local: false, ok, error: [serviceError, draftError].filter(Boolean).join('。'),
      pending: queue.size, blocked: conflicts.size, writing: !!writing, cursor, composing: !!composing,
    };
  }

  function notify(mode = 'status') {
    if (composing && ['remote', 'saved', 'conflict'].includes(mode)) {
      deferredModes.add(mode);
      mode = 'status';
    }
    window.dispatchEvent(new CustomEvent('review-store', {detail: {...state(), mode}}));
  }

  function persist() {
    try {
      if (queue.size) localStorage.setItem(txName, JSON.stringify([...queue.values()]));
      else localStorage.removeItem(txName);
      draftError = '';
    } catch {
      draftError = queue.size ? draftWarning : '';
    }
  }

  function publish() {
    try { localStorage.setItem(signalName, uuid()); } catch {}
  }

  function incoming(rows) {
    let changed = false;
    for (const row of rows) {
      const k = key(row);
      if (row.rev === 0 || (db.get(k)?.rev ?? 0) >= row.rev) continue;
      db.set(k, row);
      changed = true;
    }
    return changed;
  }

  function detach() {
    detached = true;
    clearTimeout(timer);
    ok = false;
    serviceError = detachedMessage;
    notify();
    throw Error(detachedMessage);
  }

  async function req(path, body, asText = false) {
    if (detached) throw Error(detachedMessage);
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 9000);
    try {
      let response;
      try {
        response = await fetch(path, {
          signal: controller.signal, cache: 'no-store', redirect: 'error',
          ...(body ? {
            method: 'POST',
            headers: {'Content-Type': 'application/json', 'X-Review-Session': session},
            body: JSON.stringify(body),
          } : {headers: {'X-Review-Dataset': dataset, 'X-Review-Workspace': workspace}}),
        });
      } catch {
        throw Error('未连接本机服务，草稿仍保留');
      }
      if (asText && response.ok) {
        if (response.headers.get('X-Review-Dataset') !== dataset ||
            response.headers.get('X-Review-Workspace') !== workspace) detach();
        const text = await response.text();
        if (detached) throw Error(detachedMessage);
        return text;
      }
      let result;
      try { result = await response.json(); } catch { throw Error('本机服务返回了无效响应'); }
      if (detached) throw Error(detachedMessage);
      if (result?.code === 'review_identity' ||
          (response.ok && (result?.dataset !== dataset || result?.workspace !== workspace))) detach();
      if (!response.ok) {
        const error = Error(result?.error || '本机服务暂不可用');
        error.staleSession = response.status === 403 || /会话已更新|会话无效/.test(error.message);
        throw error;
      }
      return result;
    } finally {
      clearTimeout(timeout);
    }
  }

  function scheduleFlush(delay, replace = false) {
    if (detached || composing || writing || queue.size <= conflicts.size || (timer && !replace)) return;
    clearTimeout(timer);
    timer = setTimeout(() => { void flush(); }, delay);
  }

  async function readChanges() {
    try {
      const result = await req('/api/records?after=' + cursor);
      if (!Array.isArray(result.records) || !version(result.cursor) ||
          typeof result.session !== 'string' || !result.session) throw Error('本机服务返回了无效记录');
      session = result.session;
      const changed = incoming(result.records);
      cursor = Math.max(cursor, result.cursor);
      ok = true;
      serviceError = '';
      if (draftError && queue.size) persist();
      notify(changed ? 'remote' : 'status');
      scheduleFlush(240);
    } catch (error) {
      ok = false;
      serviceError = error.message;
      notify();
      throw error;
    }
  }

  async function refresh(force = false) {
    if (detached) {
      if (force) throw Error(detachedMessage);
      return;
    }
    if (!force && (writing || composing)) {
      refreshPending = true;
      return;
    }
    refreshPending = false;
    if (!refreshing) refreshing = readChanges().finally(() => { refreshing = null; });
    try {
      await refreshing;
    } catch (error) {
      if (force) throw error;
    }
  }

  function stage(role, scope, field, value, prior) {
    const target = composing?.dataset;
    if (target?.role === role && target.scope === scope && target.field === field) return;
    const item = {role, scope, field, value, stamp: new Date().toISOString()};
    validate(item);
    const k = key(item);
    const old = queue.get(k);
    if (old?.value === value || (!old && db.get(k)?.value === value)) return;
    item.prior = old?.prior ?? prior ?? revision(role, scope, field);
    if (!version(item.prior)) throw Error('记录版本无效');
    queue.set(k, item);
    persist();
    notify('input');
    scheduleFlush(470, true);
  }

  async function post(path, payload) {
    const body = {...payload, dataset, workspace};
    if (!session) await refresh(true);
    try {
      return await req(path, body);
    } catch (error) {
      if (!error.staleSession) throw error;
      session = '';
      await refresh(true);
      return req(path, body);
    }
  }

  async function write(rows, source = 'editor') {
    const result = await post('/api/save', {records: rows, source});
    if (!Array.isArray(result.records) || !Array.isArray(result.conflicts)) throw Error('本机服务返回了无效保存结果');
    const unmatched = new Map(rows.map(row => [key(row), row.value]));
    for (const row of result.records) {
      if (!row || !version(row.rev) || !row.rev || unmatched.get(key(row)) !== row.value || !unmatched.delete(key(row))) {
        throw Error('本机服务返回了无效保存结果');
      }
    }
    for (const row of result.conflicts) {
      if (!row || !version(row.rev) || !unmatched.delete(key(row))) throw Error('本机服务返回了无效冲突结果');
    }
    if (unmatched.size) throw Error('本机服务未确认部分记录');
    return result;
  }

  async function drain() {
    let acknowledged = false;
    try {
      while (!composing) {
        const edits = [...queue].filter(([k]) => !conflicts.has(k)).slice(0, batchSize);
        if (!edits.length) break;
        const result = await write(edits.map(([, row]) => row));
        const sent = new Map(edits);
        incoming(result.records);
        incoming(result.conflicts);
        for (const row of result.records) {
          const k = key(row);
          const left = queue.get(k);
          if (!left || !sent.has(k)) continue;
          if (left.value === row.value) queue.delete(k);
          else queue.set(k, {...left, prior: row.rev});
        }
        for (const row of result.conflicts) {
          const k = key(row);
          const left = queue.get(k);
          if (!left || !sent.has(k)) continue;
          const latest = db.get(k) ?? row;
          if (latest.rev && left.value === latest.value) queue.delete(k);
          else conflicts.set(k, latest);
        }
        ok = true;
        serviceError = '';
        acknowledged ||= !!result.records.length;
        persist();
        if (result.records.length) publish();
      }
    } catch (error) {
      ok = false;
      session = '';
      serviceError = error.message;
      persist();
    } finally {
      writing = null;
      notify(conflicts.size ? 'conflict' : acknowledged && !queue.size && ok ? 'saved' : 'status');
      if (refreshPending) void refresh();
    }
    return !queue.size;
  }

  async function flush() {
    clearTimeout(timer);
    timer = 0;
    if (writing) return writing;
    if (detached || composing || queue.size <= conflicts.size) {
      notify();
      return !queue.size;
    }
    writing = drain();
    notify();
    return writing;
  }

  function resolve(k, choice, text) {
    const old = conflicts.get(k);
    const pending = queue.get(k);
    if (!old || !pending) return;
    if (choice === 'saved') queue.delete(k);
    else {
      if (!['mine', 'merge'].includes(choice)) throw Error('未知冲突处理方式');
      const row = {...pending, prior: old.rev, value: choice === 'merge' ? text : pending.value};
      validate(row);
      queue.set(k, row);
    }
    conflicts.delete(k);
    persist();
    notify('remote');
    return flush();
  }

  async function history(scope = '') {
    const result = await req('/api/history' + (scope ? '?scope=' + encodeURIComponent(scope) : ''));
    if (!Array.isArray(result.records)) throw Error('本机服务返回了无效历史记录');
    return result.records;
  }

  async function bundle() {
    await flush();
    let events = [], snapshot = db, full = false;
    try {
      events = await history();
      snapshot = fromRows(events);
      full = true;
    } catch {}
    const pending = [...queue.values()];
    return {
      schema: browserSchema, dataset: data.dataset, base: data.base, version: data.version,
      exported: new Date().toISOString(), hasPending: !!pending.length,
      complete: full && !pending.length, historyAvailable: full,
      records: [...snapshot.values()], history: events, pending,
    };
  }

  function legacyRows(obj, role) {
    if (!data.legacyEdition || obj.edition !== data.legacyEdition || !Array.isArray(obj.rows)) {
      throw Error('旧审阅记录与当前稿件版本不符');
    }
    if (!roles.slice(0, 2).includes(role)) throw Error('请指定旧意见对应的一作或二作');
    if (obj.rows.length > importLimit) throw Error('一次可导入的记录过多');
    const seen = new Set();
    const rows = [];
    for (const row of obj.rows) {
      const item = row && items.get(row.id);
      if (!item || seen.has(item.id) || typeof row.en !== 'string' || typeof row.zh !== 'string' ||
          row.en !== item.en || row.zh !== item.zh || !validText(row.note)) {
        throw Error('旧审阅记录含重复编号、无效意见或与当前稿件不同的原句及译文');
      }
      seen.add(item.id);
      if (row.note !== '') rows.push({scope: 's:' + item.id, field: 'opinion', role, value: row.note});
    }
    return rows;
  }

  function importRows(obj, role) {
    if (obj && !Object.hasOwn(obj, 'schema') && Object.hasOwn(obj, 'edition')) return legacyRows(obj, role);
    if (!obj || obj.dataset !== data.dataset || ![browserSchema, eventSchema].includes(obj.schema) ||
        !Array.isArray(obj.records)) throw Error('请选择本版审查记录');
    const pending = obj.schema === browserSchema && Object.hasOwn(obj, 'pending') ? obj.pending : [];
    if (!Array.isArray(pending)) throw Error('导入文件含无效的待保存草稿');
    if (obj.records.length + pending.length > importLimit) throw Error('一次可导入的记录过多');
    const recordKeys = new Set();
    for (const row of obj.records) {
      validate(row);
      if (obj.schema === eventSchema && (!version(row.rev) || !row.rev)) throw Error('快照含无效的修订版本');
      const k = obj.schema === eventSchema ? row.rev : key(row);
      if (recordKeys.has(k)) throw Error('导入文件有重复记录');
      recordKeys.add(k);
    }
    const records = obj.schema === eventSchema ? fromRows(obj.records) : new Map(obj.records.map(row => [key(row), row]));
    const pendingKeys = new Set();
    for (const row of pending) {
      validate(row);
      const k = key(row);
      if (pendingKeys.has(k)) throw Error('导入文件有重复的待保存字段');
      pendingKeys.add(k);
      records.set(k, row);
    }
    return [...records.values()];
  }

  function previewImport(obj, role) {
    if (advisory) throw Error('请在作者入口导入');
    const add = [], diff = [];
    let same = 0;
    for (const row of importRows(obj, role)) {
      validate(row);
      const {scope, field, role, value} = row;
      const k = key(row);
      const candidate = {scope, field, role, value, prior: 0};
      if (!db.has(k) && !queue.has(k)) add.push(candidate);
      else if (val(role, scope, field) === value) same++;
      else diff.push(candidate);
    }
    return {add, same, diff};
  }

  async function acceptImport(obj, role) {
    previewImport(obj, role);
    if (!await flush()) throw Error('请先处理未保存的修改');
    await refresh(true);
    const plan = previewImport(obj, role);
    let added = 0, skipped = plan.diff.length;
    for (let n = 0; n < plan.add.length; n += batchSize) {
      const result = await write(plan.add.slice(n, n + batchSize), 'import');
      incoming(result.records);
      incoming(result.conflicts);
      added += result.records.length;
      skipped += result.conflicts.length;
      if (result.records.length) publish();
      notify('remote');
    }
    return {added, skipped};
  }

  function remember(name, rows) {
    if (typeof name !== 'string' || !/^[a-zA-Z0-9._-]{1,96}$/.test(name) || !Array.isArray(rows)) {
      throw Error('暂存稿格式无效');
    }
    const path = base + 'queue-draft-' + name;
    try {
      if (rows.length) localStorage.setItem(path, JSON.stringify(rows));
      else localStorage.removeItem(path);
    } catch {
      throw Error(draftWarning);
    }
  }

  function pendingFiles(role = null) {
    const files = [];
    try {
      for (const token of Object.keys(localStorage)) {
        if (!token.startsWith(base + 'queue-') || token === txName) continue;
        let records;
        try { records = JSON.parse(localStorage.getItem(token)); } catch { continue; }
        if (!Array.isArray(records)) continue;
        const missing = records.filter(row => {
          try { validate(row); } catch { return false; }
          if ((role && row.role !== role) || !version(row.prior)) return false;
          const existing = queue.get(key(row)) ?? db.get(key(row));
          return !existing || existing.value !== row.value;
        });
        for (const row of missing) recoverable.add(row);
        if (missing.length) files.push({schema: browserSchema, dataset: data.dataset, records: missing, token});
      }
    } catch {}
    return files;
  }

  function recover(row, role, prior = row?.prior) {
    validate(row);
    if (!recoverable.has(row)) throw Error('请从当前记录目录的暂存中选择草稿');
    if (row.role !== role) throw Error('请选择同一角色的草稿');
    if (queue.size || composing) throw Error('请先处理本页尚未保存的内容');
    if (!version(prior)) throw Error('草稿版本无效');
    stage(row.role, row.scope, row.field, row.value, prior);
    return flush();
  }

  function exportRole(role, format) {
    return req('/api/export?' + new URLSearchParams({role, format}), null, true);
  }

  async function snapshot() {
    if (!await flush()) throw Error('存在未保存内容');
    return post('/api/snapshot', {});
  }

  document.addEventListener('compositionstart', event => {
    composing = event.target;
    clearTimeout(timer);
    timer = 0;
  }, true);
  document.addEventListener('compositionend', event => {
    if (event.target !== composing) return;
    composing = null;
    setTimeout(() => {
      if (composing) return;
      for (const mode of deferredModes) {
        if (mode !== 'conflict' || conflicts.size) notify(mode);
      }
      deferredModes.clear();
      scheduleFlush(470);
      void refresh();
    }, 0);
  }, true);
  window.addEventListener('beforeunload', event => {
    if (!queue.size && !composing) return;
    persist();
    event.preventDefault();
    event.returnValue = '';
  });
  window.addEventListener('pagehide', () => {
    persist();
    if (queue.size) void flush();
  });
  window.addEventListener('focus', () => { void refresh(); });
  window.addEventListener('online', () => { void refresh(); });
  window.addEventListener('storage', event => {
    if (event.key === signalName) void refresh();
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) void flush();
    else void refresh();
  });
  setInterval(() => {
    if (!document.hidden) void refresh();
  }, 6200);

  return {
    K, key, db, queue, conflicts, roles, choices, val, current, revision, state, stage, refresh,
    flush, resolve, history, bundle, previewImport, acceptImport, pendingFiles, remember, recover,
    uuid, snapshot, exportRole,
  };
}
