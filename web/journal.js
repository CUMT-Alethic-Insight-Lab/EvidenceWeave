import {esc, fieldName, fmtTime, icon} from './common.js';

const collaborator = '协作建议';
const draftFields = ['zh', 'en'];
const pageSize = 35;

const button = (action, label, primary = false) =>
  `<button class="btn${primary ? ' primary' : ''}" type="button" data-ej-action="${action}">${esc(label)}</button>`;

const empty = text => `<p class="ej-empty">${esc(text)}</p>`;

function readable(row) {
  if (row.value === '') return '<p class="ej-blank">〔已清空〕</p>';
  if (row.field.startsWith('mark_')) {
    try {
      const mark = JSON.parse(row.value);
      return `<blockquote class="ej-value">${esc(mark.text)}</blockquote>${
        mark.note ? `<p class="ej-value">${esc(mark.note)}</p>` : ''
      }`;
    } catch {
      // A damaged backup can still be inspected as text.
    }
  }
  return `<p class="ej-value">${esc(row.value)}</p>`;
}

function download(name, content, type) {
  const a = document.createElement('a');
  const url = URL.createObjectURL(new Blob([content], {type: type + ';charset=utf-8'}));
  a.href = url;
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

async function fetchText(path) {
  const response = await fetch(path, {
    cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(9000),
  });
  if (!response.ok) throw Error('本机服务无法生成这个文件');
  return response.text();
}

function fileStamp() {
  return new Date().toISOString().slice(0, 19).replaceAll(':', '-');
}

export function createJournal(ctx) {
  const {D, store} = ctx;
  const items = new Map(D.items.map(item => [item.id, item]));
  const sources = new Map(D.items.flatMap(item =>
    item.sources.map(source => [source.id, {source, item}])));
  const wide = document.getElementById('wide');
  let screen, activeRole, displayRole, limit = pageSize;
  let dialog, view, refreshPending = false;

  function locationFor(scope) {
    const id = scope.slice(2);
    if (scope.startsWith('s:')) return {item: items.get(id), label: '句子 ' + id, tab: 'words'};
    if (scope.startsWith('p:')) {
      return {item: ctx.groups.get(id)?.[0], label: '段落 ' + id, tab: 'logic'};
    }
    const {source, item} = sources.get(id) ?? {};
    const doc = ctx.docs.get(source?.doc);
    const title = [doc?.title, source?.label].filter(Boolean).join(' · ');
    return {item, label: title ? '证据 ' + id + ' · ' + title : '证据 ' + id, tab: 'evidence'};
  }

  function groupRows(rows) {
    const groups = new Map();
    for (const row of rows) {
      if (!groups.has(row.scope)) groups.set(row.scope, []);
      groups.get(row.scope).push(row);
    }
    return [...groups];
  }

  function shownRole() {
    return screen === 'draft' && displayRole === collaborator ? store.roles[0] : displayRole;
  }

  function render() {
    if (!['journal', 'draft'].includes(ctx.screen)) return;
    refreshPending = false;
    if (activeRole !== ctx.role || screen !== ctx.screen) {
      screen = ctx.screen;
      activeRole = displayRole = ctx.role;
      limit = pageSize;
    }
    const draft = screen === 'draft';
    const role = shownRole();
    const roles = draft ? store.roles.filter(name => name !== collaborator) : store.roles;
    const roleOptions = roles.map(name =>
      `<option${name === role ? ' selected' : ''}>${esc(name)}</option>`).join('');

    let records = store.current(!draft).filter(row => row.role === role);
    if (draft) {
      records = records.filter(row => row.scope[0] !== 'e' && draftFields.includes(row.field));
      const order = new Map(D.items.map((item, index) => [item.id, index]));
      records.sort((a, b) => (order.get(locationFor(a.scope).item?.id) ?? Infinity) -
        (order.get(locationFor(b.scope).item?.id) ?? Infinity));
    } else {
      records.sort((a, b) => (b.stamp ?? '').localeCompare(a.stamp ?? ''));
    }
    const grouped = groupRows(records);
    const root = document.createElement('div');
    root.className = 'ej-wide';
    root.innerHTML = `<header class="ej-wide-head">
        <div>
          <h1>${draft ? '新稿' : '记录'}</h1>
          <p class="muted">${draft
            ? '按原稿顺序查看作者已写的改写片段。单句与整段分别保存。'
            : '查看各记录人已填写或明确清空的字段，按位置查阅历次修改。'}</p>
        </div>
        <div class="ej-actions">
          <label class="ej-inline">查看<select data-ej-role aria-label="查看记录人">${roleOptions}</select></label>
          ${button(draft ? 'draft-export' : 'notes-export', draft ? '导出新稿' : '导出意见')}
        </div>
      </header>
      <div class="ej-list">${grouped.length ? grouped.slice(0, limit).map(([scope, rows]) => {
        const {label, item, tab} = locationFor(scope);
        return `<article class="ej-card">
          <header class="ej-card-head">
            <div><h2>${esc(label)}</h2>${item?.section ? `<p class="muted">${esc(item.section)}</p>` : ''}</div>
            <div class="ej-actions">
              ${item ? `<button type="button" class="btn" data-ej-go="${esc(item.id)}"
                 data-ej-tab="${draft && scope[0] === 's' ? 'rewrite' : tab}">回到${scope[0] === 'p' ? '段落' : '原句'}</button>` : ''}
              <button type="button" class="btn" data-ej-history="${esc(scope)}">修改历史</button>
            </div>
          </header>
          <div class="${draft ? 'ej-draft-fields' : 'ej-record-fields'}">
            ${rows.map(row => `<div class="ej-field">
              <div class="ej-meta"><strong>${esc(fieldName(row.field))}</strong>
                <small>${row.pending ? '待保存' : esc(fmtTime(row.stamp))}</small></div>
              ${readable(row)}
            </div>`).join('')}
          </div>
        </article>`;
      }).join('') : empty(draft ? '此作者尚未写下改写片段。' : '这个记录人尚无记录。')}</div>
      ${grouped.length > limit ? button('more', '显示更多记录') : ''}`;
    root.querySelector('[data-ej-role]').addEventListener('change', event => {
      displayRole = event.target.value;
      limit = pageSize;
      render();
      wide.querySelector('[data-ej-role]')?.focus({preventScroll: true});
    });
    root.addEventListener('click', event => {
      const control = event.target.closest('button');
      if (!control) return;
      const {ejGo, ejTab, ejHistory, ejAction} = control.dataset;
      if (ejGo) ctx.go(ejGo, ejTab);
      if (ejHistory) void history(ejHistory);
      if (ejAction === 'more') {
        const oldLimit = limit;
        limit += pageSize;
        render();
        wide.querySelectorAll('.ej-card')[oldLimit]?.querySelector('button')?.focus();
      }
      if (ejAction === 'draft-export' || ejAction === 'notes-export') {
        const sameScreen = ctx.screen;
        const who = ctx.role;
        void exportRole(role, draft ? 'draft' : 'notes', () =>
          ctx.screen === sameScreen && ctx.role === who && shownRole() === role)
          .catch(error => ctx.toast(error.message));
      }
    });
    wide.replaceChildren(root);
  }

  function makeDialog() {
    dialog = document.createElement('dialog');
    dialog.className = 'ej-dialog';
    dialog.setAttribute('aria-labelledby', 'ej-dialog-title');
    dialog.innerHTML = `<header class="ej-dialog-head">
      <h2 id="ej-dialog-title" tabindex="-1"></h2>
      <button class="btn" type="button" data-ej-close aria-label="关闭" title="关闭" autofocus>${icon('close')}</button>
      </header><div class="ej-dialog-body"></div><p class="ej-message" role="status" hidden></p>`;
    dialog.querySelector('[data-ej-close]').addEventListener('click', close);
    dialog.addEventListener('cancel', event => {
      event.preventDefault();
      close();
    });
    dialog.addEventListener('click', event => {
      const control = event.target.closest('[data-ej-action]');
      if (!control || !view || !alive(view) || view.busy) return;
      const action = view.actions[control.dataset.ejAction];
      if (action) void run(view, () => action(control), control);
    });
    document.body.append(dialog);
  }

  function close() {
    view = null;
    if (dialog?.open) dialog.close();
  }

  function alive(current) {
    return view === current && dialog?.open && ctx.role === current.role && ctx.screen === current.screen;
  }

  function show(title, html, actions = {}, kind = '') {
    if (!dialog) makeDialog();
    view = {actions, role: ctx.role, screen: ctx.screen, kind, busy: false};
    const heading = dialog.querySelector('h2');
    heading.textContent = title;
    dialog.querySelector('.ej-dialog-body').innerHTML = html;
    message('');
    if (!dialog.open) dialog.showModal();
    heading.focus({preventScroll: true});
    return view;
  }

  function message(text, error = false) {
    const node = dialog.querySelector('.ej-message');
    node.textContent = text;
    node.hidden = !text;
    node.classList.toggle('ej-error', error);
  }

  async function run(current, action, control) {
    current.busy = true;
    if (control) control.disabled = true;
    message('');
    try {
      await action();
    } catch (error) {
      if (alive(current)) message(error.message || '操作未能完成', true);
    } finally {
      current.busy = false;
      if (control?.isConnected) control.disabled = false;
    }
  }

  function downloadJson(pack, label) {
    download(label + '-' + fileStamp() + '.json', JSON.stringify(pack, null, 2) + '\n', 'application/json');
  }

  function backupWindow(extra) {
    const queue = new Map(store.queue);
    const original = extra && queue.get(store.key(extra));
    if (extra) queue.set(store.key(extra), extra);
    downloadJson({
      schema: 'ew-review-v1',
      dataset: D.dataset,
      version: D.version,
      exported: new Date().toISOString(),
      hasPending: queue.size > 0,
      complete: false,
      historyAvailable: false,
      records: [...store.db.values()],
      history: [],
      pending: [...queue.values()],
      ...(original ? {alternatives: [original]} : {}),
    }, '当前窗口备份');
    message(original ? '已备份合并文字及当前窗口原输入。' : '已下载当前窗口的记录和待保存内容。');
  }

  async function exportRole(role, format, valid) {
    const saved = await store.flush();
    if (!valid()) return;
    const type = format === 'tsv' ? 'text/tab-separated-values' : 'text/markdown';
    const suffix = {notes: '意见', draft: '新稿', tsv: '记录'}[format];
    const args = new URLSearchParams({role, format});
    const content = await fetchText('/api/export?' + args);
    if (!valid()) return;
    download(role + '-' + suffix + (format === 'tsv' ? '.tsv' : '.md'), format === 'tsv' ? '\uFEFF' + content : content, type);
    ctx.toast(saved ? '已下载' + role + '的' + suffix : '已下载已同步内容。待保存内容可另行备份。');
  }

  function io() {
    const role = ctx.role;
    const item = ctx.current;
    const canImport = !ctx.advisory && role !== collaborator;
    const current = show('导出、备份与导入', `
      <section class="ej-dialog-section">
        <h3>Markdown 证据台账</h3>
        <p class="muted">含中英稿件和公开文献链接，不带作者记录或本机路径。</p>
        <div class="ej-actions">
          ${item ? button('ledger-item', '下载本句 · ' + item.id) : ''}
          ${item?.tag ? button('ledger-tag', '下载本章 · ' + item.tag) : ''}
          ${button('ledger-all', '下载整篇')}
        </div>
      </section>
      <section class="ej-dialog-section">
        <h3>${esc(role)}的已同步记录</h3>
        <div class="ej-actions">
          ${button('notes', role === collaborator ? '建议 Markdown' : '意见 Markdown')}
          ${role === collaborator ? '' : button('draft', '新稿 Markdown')}
          ${button('tsv', '记录 TSV')}
        </div>
      </section>
      <section class="ej-dialog-section">
        <h3>备份与导入</h3>
        <div class="ej-actions">
          ${button('bundle', '下载记录与历史 JSON')}
          ${button('quick', '即时备份当前窗口')}
          ${!ctx.advisory ? button('snapshot', '保存本机快照') : ''}
        </div>
        ${canImport ? `<label class="ej-input">选择 JSON，预览后补入
           <input type="file" accept=".json,application/json"></label>` : ''}
      </section>`, {
        'ledger-item': () => ledger('item', item.id),
        'ledger-tag': () => ledger('tag', item.tag),
        'ledger-all': () => ledger(),
        notes: () => exportRole(role, 'notes', () => alive(current)),
        draft: () => exportRole(role, 'draft', () => alive(current)),
        tsv: () => exportRole(role, 'tsv', () => alive(current)),
        quick: () => backupWindow(),
        snapshot: async () => {
          const result = await store.snapshot();
          if (alive(current)) message(result.path ? '已保存本机快照 · ' + result.path : '已保存本机快照');
        },
        bundle: async () => {
          const pack = await store.bundle();
          if (!alive(current)) return;
          downloadJson(pack, pack.complete ? '完整记录' : '记录备份');
          message(pack.complete ? '已下载完整记录和历史。' :
            '已下载本机可用记录及待保存内容。完整历史可在连接恢复后另行导出。');
        },
      });
    async function ledger(key, value) {
      const params = new URLSearchParams({share: '1'});
      if (key) params.set(key, value);
      const text = await fetchText('/api/ledger?' + params);
      if (!alive(current)) return;
      download('证据台账' + (key ? '-' + value : '') + '.md', text, 'text/markdown');
      message('已下载 Markdown 证据台账。');
    }
    dialog.querySelector('input[type=file]')?.addEventListener('change', event => {
      const input = event.target;
      const file = input.files[0];
      if (!file || current.busy) return;
      void run(current, async () => {
        try {
          const obj = JSON.parse((await file.text()).replace(/^\uFEFF/, ''));
          if (!alive(current)) return;
          if (obj && !Object.hasOwn(obj, 'schema') && Object.hasOwn(obj, 'edition')) {
            selectLegacyAuthor(obj);
          } else {
            preview(obj);
          }
        } catch (error) {
          if (error instanceof SyntaxError) throw Error('无法读取此 JSON 文件');
          throw error;
        } finally {
          input.value = '';
        }
      });
    });
  }

  function selectLegacyAuthor(obj) {
    show('为旧版意见指定记录人', `
      <p>旧版 JSON 的意见未记录作者署名。请选择这些意见的原记录人。</p>
      <label class="ej-input">旧版记录人
        <select data-ej-import-role>
          <option value="">请选择记录人</option>
          ${store.roles.filter(role => role !== collaborator).map(role => `<option>${esc(role)}</option>`).join('')}
        </select>
      </label>
      <div class="ej-actions">${button('back', '返回')}${button('next', '预览导入', true)}</div>`, {
      back: io,
      next: () => {
        const role = dialog.querySelector('[data-ej-import-role]').value;
        if (!role) throw Error('请为旧版意见选择记录人');
        preview(obj, role);
      },
    });
  }

  function preview(obj, legacyRole) {
    const plan = store.previewImport(obj, legacyRole);
    const present = (rows, showExisting) => rows.slice(0, 20).map(row => `
      <div class="ej-field">
        <div class="ej-meta"><strong>${esc(recordLabel(row))}</strong></div>
        ${showExisting ? `<small>现有内容</small>${readable({...row, value: store.val(row.role, row.scope, row.field)})}<small>导入内容</small>` : ''}
        ${readable(row)}
      </div>`).join('') + (rows.length > 20 ? `<p class="muted">另有 ${rows.length - 20} 项。</p>` : '');
    const current = show('核对导入内容', `
      ${legacyRole ? `<p>旧版意见将以 <strong>${esc(legacyRole)}</strong> 署名。</p>` : ''}
      <p>补入 <strong>${plan.add.length}</strong> 项，跳过已有相同内容 ${plan.same} 项，保留本机已有差异 ${plan.diff.length} 项。</p>
      <p class="muted">已写过的字段保留本机现值，包括后来清空的字段。旧修订仍可在原备份中查阅。</p>
      ${plan.add.length ? `<details open><summary>查看将补入的字段</summary>${present(plan.add, false)}</details>` : ''}
      ${plan.diff.length ? `<details><summary>查看保留的本机字段</summary>${present(plan.diff, true)}</details>` : ''}
      <div class="ej-actions">
        ${button('back', '返回')}
        ${plan.add.length ? button('confirm', '确认补入未写字段', true) : ''}
      </div>`, {
      back: () => legacyRole ? selectLegacyAuthor(obj) : io(),
      confirm: async () => {
        try {
          const result = await store.acceptImport(obj, legacyRole);
          if (!alive(current)) return;
          close();
          ctx.refresh();
          ctx.toast('已补入 ' + result.added + ' 项，保留本机已有差异 ' + result.skipped + ' 项。');
        } catch (error) {
          if (alive(current)) {
            message(error.message + '。已保存的字段可在记录中查看，重试时会重新检查。', true);
          }
        }
      },
    });
  }

  function recordLabel(row) {
    return [row.role, locationFor(row.scope).label, fieldName(row.field)].join(' · ');
  }

  function summary() {
    const current = store.state();
    const label = current.writing ? '正在写入本机' :
      current.ok ? '已连接本机服务' : '本机服务未连接';
    return `<p><strong>${label}</strong> · ${current.pending} 项待保存 · ${current.blocked} 项冲突</p>
      ${current.error ? `<p class="ej-error">${esc(current.error)}</p>` : ''}`;
  }

  function status() {
    const drafts = store.pendingFiles(ctx.role);
    const queue = [...store.queue.values()];
    const current = show('本机保存状态', `
      <div data-ej-summary aria-live="polite">${summary()}</div>
      <div class="ej-actions">
        ${button('retry', '重试同步', true)}
        ${button('conflict', '比较冲突')}
        ${button('quick', '即时备份当前窗口')}
      </div>
      ${queue.length ? `<details><summary>查看当前窗口待保存字段（${queue.length}）</summary>
        ${queue.map(row => `<div class="ej-field"><strong>${esc(recordLabel(row))}</strong>${readable(row)}</div>`).join('')}
        </details>` : ''}
      <section class="ej-dialog-section">
        <h3>${esc(ctx.role)}的浏览器暂存</h3>
        ${drafts.length
          ? `<p class="muted">暂存可能来自仍在编辑的窗口。可先核对内容，再逐条取回。</p>
             <div class="ej-actions">${button('recovery', '查看 ' + drafts.length + ' 份暂存')}</div>`
          : empty('当前没有其他可取回的暂存内容。')}
      </section>`, {
      retry: async () => {
        await store.refresh(true);
        if (!alive(current)) return;
        if (await store.flush()) {
          if (!alive(current)) return;
          status();
          message('本机记录已同步。');
        } else if (alive(current)) {
          status();
          message(store.state().error || '还有字段待保存，可比较冲突或备份。', true);
        }
      },
      conflict: () => conflict(),
      recovery: () => recover(),
      quick: () => backupWindow(),
    }, 'status');
    updateStatus();
  }

  function updateStatus() {
    if (!view || !alive(view) || view.kind !== 'status') return;
    const el = dialog.querySelector('[data-ej-summary]');
    const html = summary();
    if (el.innerHTML !== html) el.innerHTML = html;
    dialog.querySelector('[data-ej-action=conflict]').disabled = !store.conflicts.size;
  }

  function conflict() {
    const entry = [...store.conflicts].find(([key]) => store.queue.has(key));
    if (!entry) return status();
    const [key, blocked] = entry;
    const prior = store.db.get(key) ?? blocked;
    const mine = store.queue.get(key);
    const canMerge = !Object.hasOwn(store.choices, mine.field) && !mine.field.startsWith('mark_');
    const mergeName = store.uuid();
    let merge;
    const current = show('比较同一字段的两个版本', `
      <p>${esc(recordLabel(mine))} · 共 ${store.conflicts.size} 项冲突</p>
      <div class="ej-compare">
        <div class="ej-field"><strong>本机已保存</strong>${prior.rev ? readable(prior) : empty('此字段尚无已保存记录。')}</div>
        <div class="ej-field"><strong>当前窗口输入</strong>${readable(mine)}</div>
      </div>
      ${canMerge ? `<label class="ej-input">手动合并
        <textarea rows="5" maxlength="65000" data-ej-merge></textarea></label>` : ''}
      <div class="ej-actions">
        ${button('back', '返回保存状态')}
        ${button('quick', '即时备份')}
        ${button('saved', '采用已保存版')}
        ${button('mine', '保留当前输入')}
        ${canMerge ? button('merge', '保存合并内容', true) : ''}
      </div>`, {
      back: status,
      quick: () => backupWindow(merge),
      saved: () => resolve('saved'),
      mine: () => resolve('mine'),
      merge: () => resolve('merge'),
    });
    const edit = dialog.querySelector('[data-ej-merge]');
    if (edit) {
      edit.value = mine.value;
      const keep = () => {
        const value = edit.value;
        merge = value === mine.value ? undefined : {...mine, value, prior: prior.rev, stamp: new Date().toISOString()};
        try {
          store.remember(mergeName, merge ? [merge] : []);
        } catch (error) {
          message(error.message, true);
        }
      };
      edit.addEventListener('input', event => {
        if (!event.isComposing) keep();
      });
      edit.addEventListener('compositionend', keep);
    }

    async function resolve(choice) {
      if ((store.db.get(key) ?? store.conflicts.get(key)) !== prior || store.queue.get(key) !== mine) {
        conflict();
        message('这个字段有新的改动，请比较当前版本后再选择。', true);
        return;
      }
      if (store.state().composing) throw Error('请先完成正在输入的文字');
      const done = await store.resolve(key, choice, edit?.value);
      if (choice === 'merge' && merge && !store.queue.has(key)) {
        try { store.remember(mergeName, []); } catch {}
      }
      if (!alive(current)) return;
      ctx.refresh();
      if (store.conflicts.size) conflict();
      else {
        status();
        message(done ? '此字段已处理。' : '处理结果待保存，可重试同步或备份。', !done);
      }
    }
  }

  function recover() {
    const drafts = store.pendingFiles(ctx.role).flatMap(file => file.records);
    const current = show('核对浏览器暂存', `
      <p class="muted">暂存恢复按原有版本提交。同一字段有更新时，可在保存状态中比较两个版本。</p>
      ${drafts.length ? drafts.map((row, index) => {
        const revision = store.revision(row.role, row.scope, row.field);
        return `<div class="ej-field">
          <div class="ej-meta"><strong>${esc(recordLabel(row))}</strong>
            <small>${esc(fmtTime(row.stamp))}</small></div>
          <div class="ej-compare">
            <div><strong>当前值</strong>${revision || store.queue.has(store.key(row))
              ? readable({...row, value: store.val(row.role, row.scope, row.field)})
              : empty('此字段尚无记录。')}</div>
            <div><strong>暂存值</strong>${readable(row)}</div>
          </div>
          ${revision !== row.prior ? '<p class="muted">暂存所依据的版本已有变化。</p>' : ''}
          <div class="ej-actions">
            <button type="button" class="btn" data-ej-action="recover" data-ej-index="${index}">${row.value === ''
              ? '取回清空操作' : '取回此字段'}</button>
          </div>
        </div>`;
      }).join('') : empty('当前没有其他可取回的暂存内容。')}
      <div class="ej-actions">${button('back', '返回保存状态')}</div>`, {
      back: status,
      recover: async control => {
        const row = drafts[Number(control.dataset.ejIndex)];
        if (!row || row.role !== ctx.role) return;
        const done = await store.recover(row, ctx.role);
        if (!alive(current)) return;
        ctx.refresh();
        if (store.conflicts.size) conflict();
        else if (done) {
          recover();
          message('已取回暂存字段。');
        } else {
          status();
          message('已取回至当前窗口，仍待保存。', true);
        }
      },
    });
  }

  async function history(scope) {
    const label = scope ? locationFor(scope).label : '全稿记录';
    const current = show('修改历史 · ' + label, '<p role="status">正在读取已保存的修改…</p>');
    try {
      const rows = await store.history(scope);
      if (!alive(current)) return;
      const ordered = [...rows].sort((a, b) => b.rev - a.rev);
      let count = pageSize;
      const results = dialog.querySelector('.ej-dialog-body');
      const showRows = () => {
        results.innerHTML = ordered.length ? ordered.slice(0, count).map(row => `
          <article class="ej-field">
            <div class="ej-meta">
              <strong>${esc(row.role)} · ${esc(fieldName(row.field))}${scope ? '' : ' · ' + esc(locationFor(row.scope).label)}</strong>
              <small>${esc(fmtTime(row.stamp))} · 修订 ${esc(row.rev)}</small>
            </div>
            ${readable(row)}
          </article>`).join('') + (ordered.length > count ? button('more', '显示更早的修订') : '')
          : empty('此处尚无已保存的修改。');
      };
      current.actions.more = () => {
        const previous = count;
        count += pageSize;
        showRows();
        const first = results.querySelectorAll('article')[previous];
        if (first) {
          first.tabIndex = -1;
          first.focus();
        }
      };
      showRows();
    } catch (error) {
      if (!alive(current)) return;
      dialog.querySelector('.ej-dialog-body').innerHTML = button('retry', '重试读取历史');
      current.actions.retry = () => history(scope);
      message(error.message, true);
    }
  }

  window.addEventListener('review-store', event => {
    updateStatus();
    if (!['remote', 'saved', 'conflict'].includes(event.detail?.mode)) return;
    if (!['journal', 'draft'].includes(ctx.screen)) return;
    if (wide.contains(document.activeElement)) refreshPending = true;
    else render();
  });
  wide.addEventListener('focusout', () => {
    if (!refreshPending) return;
    queueMicrotask(() => {
      if (refreshPending && !wide.contains(document.activeElement)) render();
    });
  });

  return {render, io, status, history};
}

