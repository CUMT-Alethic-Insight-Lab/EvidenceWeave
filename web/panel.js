import {esc, icon, docUrl, numberLabel, fieldName} from './common.js';

const tabs = {words: '表述', evidence: '证据', compare: '版本', rewrite: '改写', logic: '段落'};
const sourceVia = {cite: '本句引用', paragraph: '同段线索', previous: '旧稿线索', guide: '整理线索'};
const panelLabels = {
  opinion: '作者意见', decision: '处置选择', expression: '表述判断', risk: '影响范围',
  compareNote: '改动观感', comparison: '版间对应', strength: '证据强度', direction: '证据方向',
  reason: '核对说明', counter: '限制与竞争解释', pin: '实际版本与位置', quote: '个人摘记',
  limitNote: '本句证据边界', customSource: '补充来源', logic: '本段论证与遗漏', flag: '待讨论',
};

function labelFor(field) {
  return panelLabels[field] || fieldName(field) || field;
}

function button(action, label, attrs = '', classes = 'btn') {
  return `<button type="button" class="${classes}" data-panel-action="${action}" ${attrs}>${esc(label)}</button>`;
}

function iconButton(action, name, label, extra = '') {
  return `<button type="button" class="ew-panel-icon ${extra}" data-panel-action="${action}"
    aria-label="${esc(label)}" title="${esc(label)}">${icon(name)}</button>`;
}

function pageLink(url, label, main = false) {
  return url ? `<a class="${main ? 'btn ew-panel-page' : 'link'}" href="${esc(url)}"
    target="_blank" rel="noopener noreferrer">${esc(label)}</a>` : '';
}

function publicUrl(url) {
  return typeof url === 'string' && /^https:\/\//i.test(url) ? url : '';
}

function publicPage(url, page) {
  if (!page) return url;
  let target;
  try { target = new URL(url); } catch { return url; }
  // Preserve a source's explicit fragment and ordinary web links.
  if (target.hash || !/(?:\.pdf$|\/pdf(?:\/|$))/i.test(target.pathname)) return url;
  target.hash = 'page=' + page;
  return target.href;
}

function details(label, body, attrs = '') {
  return `<details class="ew-panel-fold" ${attrs}><summary>${esc(label)}</summary>
    <div class="ew-panel-fold-body">${body}</div></details>`;
}

function paragraph(value, css = '') {
  return value ? `<p class="${css}">${esc(value)}</p>` : '';
}

function chunks(text) {
  return text.match(/\p{L}[\p{L}\p{M}\p{N}]*|\p{N}+|\s+|[^\s]/gu) || [];
}

function diffEnglish(before, after) {
  const oldTokens = chunks(before);
  const newTokens = chunks(after);
  let start = 0;
  while (start < oldTokens.length && start < newTokens.length && oldTokens[start] === newTokens[start]) start++;
  let oldEnd = oldTokens.length;
  let newEnd = newTokens.length;
  while (oldEnd > start && newEnd > start && oldTokens[oldEnd - 1] === newTokens[newEnd - 1]) {
    oldEnd--;
    newEnd--;
  }
  const oldMiddle = oldTokens.slice(start, oldEnd);
  const newMiddle = newTokens.slice(start, newEnd);
  const oldChanged = new Uint8Array(oldMiddle.length).fill(1);
  const newChanged = new Uint8Array(newMiddle.length).fill(1);
  const columns = newMiddle.length + 1;
  const cells = (oldMiddle.length + 1) * columns;

  // Large replacement blocks retain their exact common prefix and suffix.
  if (cells <= 180000 && oldMiddle.length && newMiddle.length) {
    const lengths = new Uint16Array(cells);
    for (let row = oldMiddle.length - 1; row >= 0; row--) {
      for (let col = newMiddle.length - 1; col >= 0; col--) {
        const pos = row * columns + col;
        lengths[pos] = oldMiddle[row] === newMiddle[col]
          ? 1 + lengths[pos + columns + 1]
          : Math.max(lengths[pos + columns], lengths[pos + 1]);
      }
    }
    let row = 0;
    let col = 0;
    while (row < oldMiddle.length && col < newMiddle.length) {
      const pos = row * columns + col;
      if (oldMiddle[row] === newMiddle[col]) {
        oldChanged[row++] = 0;
        newChanged[col++] = 0;
      } else if (lengths[pos + columns] >= lengths[pos + 1]) {
        row++;
      } else {
        col++;
      }
    }
  }

  function render(tokens, middle, changed, end, tag) {
    const parts = [esc(tokens.slice(0, start).join(''))];
    for (let offset = 0; offset < middle.length;) {
      let next = offset + 1;
      while (next < middle.length && changed[next] === changed[offset]) next++;
      const part = esc(middle.slice(offset, next).join(''));
      parts.push(changed[offset] ? `<${tag}>${part}</${tag}>` : part);
      offset = next;
    }
    parts.push(esc(tokens.slice(end).join('')));
    return parts.join('');
  }

  return {
    before: render(oldTokens, oldMiddle, oldChanged, oldEnd, 'del'),
    after: render(newTokens, newMiddle, newChanged, newEnd, 'ins'),
  };
}

function createPanel(ctx) {
  const root = document.getElementById('review');
  const {store, D} = ctx;
  const items = new Map(D.items.map(item => [item.id, item]));
  const controls = new WeakMap();
  let selected = null;
  let markDialog = null;
  let markEdit = null;
  let view = null;

  const isAdvisory = () => ctx.advisory || ctx.role === '协作建议';
  const sentence = item => 's:' + item.id;
  const evidence = source => 'e:' + source.id;
  const group = item => item.group ? 'p:' + item.group : '';
  const search = (doc, page, label, css = 'link') =>
    button('library', label, `data-doc="${esc(doc)}" data-page="${page || 0}"`, css);
  const history = (scope, label = '查看修改历史') =>
    button('history', label, `data-scope="${esc(scope)}"`, 'link ew-panel-history');

  function field(scope, name, {label = labelFor(name), rows = 3, lang = ''} = {}) {
    const attrs = `data-scope="${esc(scope)}" data-field="${name}" data-role="${esc(ctx.role)}"`;
    const options = store.choices[name];
    let control = '';
    if (options) {
      control = `<select ${attrs}><option value="">请选择</option>${options.map(value =>
        `<option value="${esc(value)}">${esc(value)}</option>`).join('')}</select>`;
    } else {
      control = `<textarea ${attrs} rows="${rows}" maxlength="65000" ${lang ? `lang="${lang}"` : ''}></textarea>`;
    }
    return `<div class="ew-panel-field"><label><span>${esc(label)}</span>${control}</label>
      <div class="ew-panel-field-status" role="status" hidden></div></div>`;
  }

  function others(scope) {
    return details('其他作者与协作建议', '<div data-panel-others-body></div>',
      `data-panel-others="${esc(scope)}" hidden`);
  }

  function sentenceActions(item) {
    return `<div class="ew-panel-actions">
      ${button('ledger', '复制本句 Markdown', `data-item="${esc(item.id)}"`, 'btn ew-panel-ledger')}
    </div>`;
  }

  function manuscriptLink(docId, item, label) {
    const doc = ctx.docs.get(docId);
    if (doc?.format === 'text') {
      const url = publicUrl(doc.origin);
      return url ? pageLink(url, label) : search(doc.id, item?.page, label);
    }
    return pageLink(doc ? docUrl(doc, item?.page || 0) : publicUrl(item?.link), label);
  }

  function wordsPanel(item) {
    const scope = sentence(item);
    const author = `<div class="ew-panel-grid">${field(scope, 'expression')}${field(scope, 'risk')}</div>
      ${field(scope, 'opinion', {rows: 5})}
      ${item.kind !== 'table' ? `<div class="ew-panel-mark-tools">
        ${button('annotate', '为选中文字划注')}
        <p>在中栏的原句或译文中选中文字，再添加划注。</p>
      </div>` : ''}
      <div data-panel-marks="${esc(scope)}" hidden></div>`;
    return `${paragraph(item.hint, 'ew-panel-hint')}
      ${isAdvisory() ? field(scope, 'suggestion', {rows: 5}) : author}
      ${others(scope)}
      <div class="ew-panel-links">
        ${item.sources.length ? button('tab', `查看 ${item.sources.length} 条证据线索`, 'data-panel-tab="evidence"', 'link') : ''}
        ${manuscriptLink(D.doc, item, '查看本稿原页')}
        ${history(scope)}
      </div>`;
  }

  function sourceLinks(source, doc) {
    const pages = [...new Set(source.pages)];
    const result = [];
    if (doc?.format === 'pdf') {
      if (pages.length) {
        for (const page of pages) result.push(pageLink(docUrl(doc, page), numberLabel(doc, page), true));
      } else {
        result.push(pageLink(docUrl(doc), '打开 PDF 原件', true));
      }
    } else if (doc?.format === 'text' && D.hasCorpus) {
      for (const page of pages) result.push(search(doc.id, page, numberLabel(doc, page), 'btn ew-panel-page'));
    }
    const urls = [...new Set([publicUrl(source.link), publicUrl(source.origin), publicUrl(doc?.origin)].filter(Boolean))];
    for (const url of urls) {
      const target = doc?.format === 'text' ? url : publicPage(url, pages[0]);
      const label = urls.length === 1 ? '公开原文' : url === source.link ? '公开定位链接'
        : url === doc?.origin ? '文献原站' : '公开原址';
      result.push(pageLink(target, target !== url ? '公开 PDF 原页' : label, !result.length));
    }
    if (doc && D.hasCorpus) result.push(search(doc.id, 0, '在文献台查找'));
    return result.filter(Boolean).join('');
  }

  function sourceCard(source) {
    const doc = ctx.docs.get(source.doc);
    const scope = evidence(source);
    const title = doc?.title || (source.doc || (source.link || source.origin ? '外部来源' : '来源待定位'));
    const links = sourceLinks(source, doc);
    const inputs = isAdvisory() ? field(scope, 'suggestion', {rows: 3}) : `
      <div class="ew-panel-grid">${field(scope, 'direction')}${field(scope, 'strength')}</div>
      ${field(scope, 'reason')}
      ${field(scope, 'counter')}
      ${details('查阅情况、位置与个人摘记',
        field(scope, 'read') + field(scope, 'pin') + field(scope, 'quote', {rows: 4, label: '原文摘记'})
        + details('辅助对译（选填）',
          field(scope, 'translation') + field(scope, 'translationNote') + field(scope, 'model', {rows: 2})))}`;
    return `<li class="ew-panel-source">
      <div class="ew-panel-source-via">${esc(sourceVia[source.via] || '定位线索')}
        ${doc ? `<span class="code">${esc(doc.id)}</span>` : ''}</div>
      <h3>${esc(title)}</h3>
      ${paragraph(doc?.short, 'ew-panel-subtle')}
      ${paragraph(source.label, 'ew-panel-location')}
      ${paragraph(source.note, 'ew-panel-source-note')}
      ${source.anchor ? `<p class="ew-panel-anchor"><span>检索词</span> ${esc(source.anchor)}</p>` : ''}
      ${links ? `<div class="ew-panel-source-links">${links}</div>` : ''}
      ${!source.pages.length && doc ? `<p class="ew-panel-subtle">${doc.format === 'pdf' ? '页码尚未定位' : '段落尚未定位'}</p>` : ''}
      ${details(isAdvisory() ? '协作建议与作者记录' : '审查记录（选填）',
        inputs + others(scope) + history(scope, '查看此来源的修改历史'),
        `data-panel-source="${esc(scope)}"`)}
    </li>`;
  }

  function evidencePanel(item) {
    const scope = sentence(item);
    const records = isAdvisory() ? field(scope, 'suggestion', {rows: 4})
      : field(scope, 'limitNote') + field(scope, 'customSource', {rows: 4});
    return `${sentenceActions(item)}
      ${item.sources.length ? `<ul class="ew-panel-sources">${item.sources.map(sourceCard).join('')}</ul>`
        : '<p class="ew-panel-empty">本句暂无来源条目。</p>'}
      ${details(isAdvisory() ? '本句协作建议' : '补充来源与证据边界', records)}
      ${others(scope)}${history(scope)}`;
  }

  function comparisonCard(version, item, english, side) {
    return `<section class="ew-panel-version ${side}">
      <div class="ew-panel-version-head"><h3>${esc(version)}</h3>
        <span class="code">${esc(item.id)}</span></div>
      ${paragraph(item.loc, 'ew-panel-location')}
      ${english ? `<p class="ew-panel-english" lang="en">${english}</p>` : '<p class="ew-panel-subtle">暂无英文文本</p>'}
      ${paragraph(item.zh, 'ew-panel-chinese')}
    </section>`;
  }

  // The automatic match stays intact. An author can read any older item,
  // including text that has no proposed successor, without transferring notes.
  const matchedOld = new Set(D.items.map(x => x.oldId).filter(Boolean));
  function oldLookup(prior) {
    if (!D.previousItems.length) return '';
    return details(prior ? '查找其他旧句' : '查找旧稿原句', `
      <input type="search" data-previous-search placeholder="输入旧编号或中英关键词" aria-label="查找旧稿原句">
      <div class="ew-previous-results" aria-live="polite"></div>`, prior ? '' : 'open');
  }

  function showOldResults(input) {
    const terms = input.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const matches = D.previousItems.filter(x => {
      const text = [x.id, x.en, x.zh].join(' ').toLowerCase();
      return terms.length ? terms.every(t => text.includes(t)) : x.tag === ctx.current.tag;
    });
    const count = matches.length;
    input.nextElementSibling.innerHTML = paragraph(
      (terms.length ? '查到 ' : '同章 ') + count + ' 条' + (count > 16 ? '，显示前 16 条，可继续输入关键词' : ''), 'ew-panel-subtle') +
      matches.slice(0, 16).map(row =>
        '<div class="ew-old-result">' + manuscriptLink(D.previousDoc, row, row.id + (row.page ? ' · p.' + row.page : '')) +
        (!matchedOld.has(row.id) ? ' <small>未配对</small>' : '') + paragraph(row.en, 'ew-panel-english') +
        paragraph(row.zh, 'ew-panel-chinese') + '</div>'
      ).join('');
  }

  function comparePanel(item) {
    const scope = sentence(item);
    const prior = ctx.prev.get(item.oldId);
    const oldName = D.previousName || '旧稿';
    const newName = D.version || '本稿';
    const matchLabel = !prior ? '暂无配对' : item.match === 'same' ? '英文同文' : '文字相似，待核';
    let pair = '<p class="ew-panel-empty">本句暂无可并排核对的旧稿条目。</p>';
    if (prior) {
      const diff = diffEnglish(prior.en, item.en);
      pair = `<div class="ew-panel-versions">
        ${comparisonCard(oldName, prior, diff.before, 'is-old')}
        ${comparisonCard(newName, item, diff.after, 'is-new')}
      </div>`;
    }
    return `<div class="ew-panel-links ew-panel-version-links">
      <span class="ew-panel-match">${esc(matchLabel)}</span>
      ${manuscriptLink(D.previousDoc, prior, prior?.page ? '打开旧稿原页' : '打开旧稿备查')}
      ${manuscriptLink(D.doc, item, '打开本稿原页')}
    </div>
    ${pair}
    ${oldLookup(prior)}
    ${isAdvisory() ? field(scope, 'suggestion', {rows: 4}) : field(scope, 'comparison')
      + field(scope, 'compareNote', {label: '改动观感（可读性、准确性、证据）', rows: 4})}
    ${others(scope)}${history(scope)}`;
  }

  function rewritePanel(item) {
    const scope = sentence(item);
    return `${isAdvisory() ? field(scope, 'suggestion', {rows: 5}) : field(scope, 'decision')
      + field(scope, 'zh', {label: '中文新稿', rows: 5, lang: 'zh'})
      + field(scope, 'en', {label: '英文新稿', rows: 5, lang: 'en'})
      + details('改写要求、来源与终稿位置',
        field(scope, 'enRequest') + field(scope, 'origin', {rows: 2}) + field(scope, 'target', {rows: 2}))}
    ${others(scope)}${history(scope)}`;
  }

  function logicPanel(item) {
    const scope = group(item);
    if (!scope) return '<p class="ew-panel-empty">本句暂无段落编号。</p>';
    const rows = ctx.groups.get(item.group) || [item];
    const context = details(`段落原文 · ${rows.length} 项`, `<ul class="ew-panel-paragraph">${rows.map(row =>
      `<li>${button('go', row.id, `data-item="${esc(row.id)}" ${row.id === item.id ? 'aria-current="true"' : ''}`, 'link')
      }${paragraph(row.en, 'ew-panel-english')}${paragraph(row.zh, 'ew-panel-chinese')}</li>`).join('')}</ul>`);
    const writing = details('整段改写', field(scope, 'zh', {label: '段落中文新稿', rows: 6, lang: 'zh'})
      + field(scope, 'en', {label: '段落英文新稿', rows: 6, lang: 'en'}));
    return `<div class="ew-panel-paragraph-head"><h3>${esc(item.section || '当前段落')}</h3>
      <span class="code">${esc(item.group)}</span></div>
    ${context}
    ${isAdvisory() ? field(scope, 'suggestion', {rows: 5}) : field(scope, 'logic', {rows: 5})
      + field(scope, 'placement', {rows: 2}) + writing}
    ${others(scope)}${history(scope, '查看本段修改历史')}`;
  }

  const pages = {words: wordsPanel, evidence: evidencePanel, compare: comparePanel, rewrite: rewritePanel, logic: logicPanel};
  function fieldControl(node) {
    return node instanceof HTMLElement && node.matches('textarea[data-field],select[data-field]') ? node : null;
  }

  function fieldStatus(node, value) {
    const status = node.closest('.ew-panel-field').querySelector('.ew-panel-field-status');
    if (status.textContent !== value) status.textContent = value;
    status.hidden = !value;
  }

  function loadControl(node) {
    const {role, scope, field: name} = node.dataset;
    const observed = store.val(role, scope, name);
    node.value = observed;
    const state = {observed, display: node.value, prior: store.revision(role, scope, name), composing: false};
    controls.set(node, state);
    return state;
  }

  function reviseControl(node) {
    const {role, scope, field: name} = node.dataset;
    const key = store.K(role, scope, name);
    const state = controls.get(node) || loadControl(node);
    const latest = store.val(role, scope, name);
    const revision = store.revision(role, scope, name);
    const blocked = store.conflicts.has(key);
    const holding = node === document.activeElement || state.composing || node.value !== state.display;
    if (!holding) {
      if (latest !== state.observed) node.value = latest;
      state.observed = latest;
      state.display = node.value;
      state.prior = revision;
    } else if (state.observed === latest && !blocked) {
      // Acknowledgements can advance this field while the same editor keeps focus.
      state.prior = revision;
    }
    const saved = store.db.get(key);
    const remote = saved?.rev > state.prior && saved.value !== state.observed;
    fieldStatus(node, blocked ? '此字段有保存冲突，可在页顶的保存状态中比较。' : remote ? '此字段在其他窗口有更新。' : '');
    return state;
  }

  function commitControl(node) {
    const state = reviseControl(node);
    if (state.composing || node.value === state.display) return;
    const {role, scope, field: name} = node.dataset;
    const value = node.value;
    // A synchronous store notification can refresh the panel during this call.
    const previous = {...state};
    state.display = value;
    state.observed = value;
    try {
      store.stage(role, scope, name, value, state.prior);
    } catch (error) {
      Object.assign(state, previous);
      fieldStatus(node, error.message || '此字段暂未保存。');
      return;
    }
    reviseControl(node);
  }

  function sync() {
    for (const node of root.querySelectorAll('textarea[data-field],select[data-field]')) commitControl(node);
    if (markEdit && markDialog.open) rememberMark();
  }

  function parseMark(value) {
    try { return JSON.parse(value); } catch { return null; }
  }

  function showAuthors(node, rows) {
    const values = store.roles.map(role => {
      if (!view || role === view.role) return '';
      const records = rows.filter(row => row.role === role);
      if (!records.length) return '';
      return `<section class="ew-panel-other-author"><h4>${esc(role)}</h4>
        <dl>${records.map(row => {
          const mark = row.field.startsWith('mark_') ? parseMark(row.value) : null;
          const value = mark ? `「${mark.text}」\n${mark.note}` : row.value;
          return `<dt>${esc(mark ? '划注' : labelFor(row.field))}</dt><dd>${esc(value)}</dd>`;
        }).join('')}</dl></section>`;
    }).join('');
    const body = node.querySelector('[data-panel-others-body]');
    if (body._ewHtml !== values) {
      body.innerHTML = values;
      body._ewHtml = values;
    }
    node.hidden = !values;
  }

  function showMarks(node, rows) {
    const remaining = new Map([...node.children].map(entry => [entry.dataset.panelMarkEntry, entry]));
    for (const row of rows) {
      if (row.role !== view.role || !row.field.startsWith('mark_')) continue;
      const mark = parseMark(row.value);
      if (!mark) continue;
      let entry = remaining.get(row.field);
      remaining.delete(row.field);
      if (!entry) {
        entry = document.createElement('div');
        entry.className = 'ew-panel-mark';
        entry.dataset.panelMarkEntry = row.field;
        entry.innerHTML = `<div class="ew-panel-mark-head"><span></span>
          ${button('edit-mark', '编辑划注', `data-mark="${esc(row.field)}"`, 'link')}</div>
          <blockquote></blockquote><p></p>`;
        node.append(entry);
      }
      if (entry._ewValue !== row.value) {
        entry.querySelector('span').textContent = mark.lane === 'en' ? '英文原句' : mark.lane === 'zh' ? '中文译文' : '旧稿';
        entry.querySelector('blockquote').textContent = mark.text;
        entry.querySelector('p').textContent = mark.note;
        entry._ewValue = row.value;
      }
    }
    for (const entry of remaining.values()) {
      if (!entry.contains(document.activeElement)) entry.remove();
    }
    node.hidden = !node.childElementCount;
  }

  function refresh() {
    if (!view) return;
    for (const node of root.querySelectorAll('textarea[data-field],select[data-field]')) reviseControl(node);
    const scopes = new Map();
    for (const row of store.current()) {
      if (!view.scopes.has(row.scope)) continue;
      if (!scopes.has(row.scope)) scopes.set(row.scope, []);
      scopes.get(row.scope).push(row);
    }
    for (const node of root.querySelectorAll('[data-panel-others]')) showAuthors(node, scopes.get(node.dataset.panelOthers) || []);
    for (const node of root.querySelectorAll('[data-panel-marks]')) showMarks(node, scopes.get(node.dataset.panelMarks) || []);
    const flag = root.querySelector('[data-panel-action="flag"]');
    if (flag) {
      const marked = store.val(view.role, view.scope, 'flag') === '待讨论';
      flag.setAttribute('aria-pressed', String(marked));
      flag.title = marked ? '标记为已处理' : '标记为待讨论';
    }
    if (markEdit && markDialog.open) updateMarkStatus();
  }

  function render() {
    if (store.state().composing) return;
    sync();
    const item = ctx.current;
    if (!item) {
      view = null;
      selected = null;
      root.innerHTML = '<p class="ew-panel-empty">请选择一句开始审阅。</p>';
      return;
    }
    const tab = Object.hasOwn(tabs, ctx.tab) ? ctx.tab : 'words';
    const scope = sentence(item);
    const sameView = view?.scope === scope && view.tab === tab && view.role === ctx.role;
    if (sameView) {
      refresh();
      return;
    }
    if (view && view.scope !== scope) selected = null;
    view = {scope, tab, role: ctx.role, scopes: new Set([scope, group(item), ...item.sources.map(evidence)])};
    root.innerHTML = `<div class="ew-panel-bar">
      <div class="ew-panel-sequence">
        ${iconButton('previous', 'prev', '上一句')}
        <span class="code ew-panel-id">${esc(item.id)}</span>
        ${iconButton('next', 'next', '下一句')}
      </div>
      <div class="ew-panel-utilities">
        ${isAdvisory() ? '' : button('flag', '待讨论', `data-scope="${esc(scope)}"
          data-field="flag" data-role="${esc(ctx.role)}" aria-pressed="false"`, 'btn ew-panel-flag')}
        ${iconButton('link', 'copy', '复制定位链接')}
        ${iconButton('close', 'close', '收起审阅栏', 'ew-panel-close')}
      </div>
    </div>
    <nav class="ew-panel-tabs" aria-label="审查页签">${Object.entries(tabs).map(([key, label]) =>
      button('tab', label, `data-panel-tab="${key}" ${key === tab ? 'aria-current="page"' : ''}`, 'ew-panel-tab')).join('')}</nav>
    <div class="ew-panel-body">${pages[tab](item)}</div>`;
    const lookup = root.querySelector('[data-previous-search]');
    if (lookup) {
      const run = () => showOldResults(lookup);
      lookup.addEventListener('input', run);
      lookup.closest('details').addEventListener('toggle', () => {
        if (lookup.closest('details').open && !lookup.nextElementSibling.childNodes.length) run();
      });
      if (lookup.closest('details').open) run();
    }
    refresh();
  }

  function captureSelection() {
    const selection = document.getSelection();
    if (!selection || selection.isCollapsed || selection.rangeCount !== 1) return;
    const range = selection.getRangeAt(0);
    const container = range.commonAncestorContainer;
    const element = container.nodeType === Node.ELEMENT_NODE ? container : container.parentElement;
    const lane = element?.closest('#article [data-lane]');
    const item = lane && items.get(lane.closest('[data-id]')?.dataset.id);
    const key = lane?.dataset.lane;
    if (!item || item.kind === 'table' || !['en', 'zh'].includes(key)) {
      if (element?.closest('#article')) selected = null;
      return;
    }
    const prefix = document.createRange();
    prefix.selectNodeContents(lane);
    prefix.setEnd(range.startContainer, range.startOffset);
    const start = prefix.toString().length;
    const text = range.toString();
    selected = text.trim() && item[key].slice(start, start + text.length) === text
      ? {id: item.id, lane: key, start, text} : null;
  }

  function markValue(note) {
    const {lane, start, text} = markEdit;
    return JSON.stringify({lane, start, text, note});
  }

  function updateMarkStatus() {
    const {role, scope, field: name, original} = markEdit;
    const latest = store.val(role, scope, name);
    const status = markDialog.querySelector('[data-panel-mark-status]');
    const key = store.K(role, scope, name);
    const blocked = store.conflicts.has(key);
    if (latest === original && !blocked) markEdit.prior = store.revision(role, scope, name);
    const changed = (store.db.get(key)?.rev || 0) > markEdit.prior;
    const text = blocked ? '此划注有保存冲突，可在页顶的保存状态中比较。'
      : changed ? '此划注在其他窗口有更新。' : '';
    if (status.textContent !== text) status.textContent = text;
    status.hidden = !text;
  }

  function rememberMark() {
    if (store.state().composing) return;
    const {draft, role, scope, field: name, prior, note} = markEdit;
    const value = markDialog.querySelector('textarea').value;
    if (markEdit.remembered === value) return;
    try {
      store.remember(draft, value !== note ? [{role, scope, field: name, prior, value: markValue(value)}] : []);
      markEdit.remembered = value;
    } catch (error) {
      ctx.toast(error.message || '未能暂存划注。');
    }
  }

  function finishMark(clear = false) {
    if (!markEdit || store.state().composing) return;
    const textarea = markDialog.querySelector('textarea');
    if (!clear && !textarea.value.trim()) {
      ctx.toast('请填写划注意见。');
      textarea.focus();
      return;
    }
    updateMarkStatus();
    const {role, scope, field: name, prior, draft, note} = markEdit;
    try {
      if (clear || textarea.value !== note) {
        store.stage(role, scope, name, clear ? '' : markValue(textarea.value), prior);
      }
    } catch (error) {
      ctx.toast(error.message || '未能记录划注。');
      return;
    }
    try { store.remember(draft, []); } catch {}
    markDialog.close();
    if (clear) root.querySelector('[data-panel-action="annotate"]')?.focus();
    refresh();
  }

  function openMark(item, source, key = '') {
    if (source.text.length > 10000) {
      ctx.toast('请缩短划注选区。');
      return;
    }
    const role = ctx.role;
    const scope = sentence(item);
    const name = key || 'mark_' + store.uuid();
    const note = source.note || '';
    markEdit = {...source, role, scope, field: name, note, remembered: note, draft: store.uuid(),
      original: store.val(role, scope, name), prior: store.revision(role, scope, name)};
    if (!markDialog) {
      markDialog = document.createElement('dialog');
      markDialog.className = 'ew-panel-mark-dialog';
      markDialog.setAttribute('aria-labelledby', 'ew-panel-mark-title');
      markDialog.addEventListener('submit', event => {
        event.preventDefault();
        finishMark();
      });
      markDialog.addEventListener('click', event => {
        const action = event.target.closest('[data-panel-mark-action]')?.dataset.panelMarkAction;
        if (action === 'cancel') markDialog.close();
        if (action === 'clear' && window.confirm('清除此条划注？')) finishMark(true);
      });
      markDialog.addEventListener('input', event => {
        if (markEdit && !event.isComposing) rememberMark();
      });
      markDialog.addEventListener('compositionend', () => {
        if (markEdit) rememberMark();
      });
      markDialog.addEventListener('close', () => {
        if (markEdit) {
          try { store.remember(markEdit.draft, []); } catch {}
        }
        markEdit = null;
        refresh();
      });
      document.body.append(markDialog);
    }
    markDialog.innerHTML = `<form>
      <h2 id="ew-panel-mark-title">${key ? '编辑划注' : '添加划注'}</h2>
      <div class="ew-panel-mark-context"><span class="code">${esc(item.id)}</span>
        <blockquote>${esc(source.text)}</blockquote></div>
      <label>划注意见
        <textarea data-field="${esc(name)}" data-scope="${esc(scope)}" data-role="${esc(role)}"
          rows="5" maxlength="10000" required autofocus></textarea>
      </label>
      <p class="ew-panel-field-status" data-panel-mark-status role="status" hidden></p>
      <div class="ew-panel-mark-footer">
        ${key ? '<button type="button" class="link" data-panel-mark-action="clear">清除划注</button>' : ''}
        <button type="button" class="btn" data-panel-mark-action="cancel">取消</button>
        <button type="submit" class="btn primary">保存划注</button>
      </div></form>`;
    const textarea = markDialog.querySelector('textarea');
    textarea.value = note;
    markEdit.note = textarea.value;
    markEdit.remembered = textarea.value;
    markDialog.showModal();
    return true;
  }

  function annotate() {
    captureSelection();
    const mark = selected;
    if (!mark) {
      ctx.toast('请先选中一条原句或译文中的文字。');
      return;
    }
    if (mark.id !== ctx.current?.id) ctx.go(mark.id, 'words');
    selected = null;
    if (ctx.current?.id === mark.id && openMark(ctx.current, mark)) {
      document.getSelection()?.removeAllRanges();
    }
  }

  async function action(node) {
    const {panelAction: name, panelTab, scope, doc, page, mark, item, role} = node.dataset;
    const current = ctx.current;
    switch (name) {
      case 'tab':
        ctx.setTab(panelTab);
        root.querySelector(`[data-panel-tab="${panelTab}"][aria-current]`)?.focus({preventScroll: true});
        break;
      case 'previous':
      case 'next':
        ctx.step(name === 'next' ? 1 : -1);
        root.querySelector(`[data-panel-action="${name}"]`)?.focus({preventScroll: true});
        break;
      case 'close': ctx.closePanel(); break;
      case 'flag':
        if (!isAdvisory()) {
          const value = store.val(role, scope, 'flag') === '待讨论' ? '已处理' : '待讨论';
          store.stage(role, scope, 'flag', value, store.revision(role, scope, 'flag'));
          refresh();
        }
        break;
      case 'link': await ctx.copyLink(); break;
      case 'ledger': await ctx.copyLedger(item); break;
      case 'library': ctx.openLibrary(doc, Number(page)); break;
      case 'history': await ctx.history(scope); break;
      case 'go': ctx.go(item, 'logic'); break;
      case 'annotate':
        if (!isAdvisory()) annotate();
        break;
      case 'edit-mark':
        if (!isAdvisory() && current) {
          const value = parseMark(store.val(ctx.role, sentence(current), mark));
          if (value) openMark(current, value, mark);
        }
        break;
    }
  }

  document.addEventListener('selectionchange', captureSelection);
  document.addEventListener('pointerdown', event => {
    if (event.target.closest?.('#article')) selected = null;
    if (event.target.closest?.('[data-panel-action="annotate"]')) captureSelection();
  }, true);
  root.addEventListener('focusin', event => {
    const control = fieldControl(event.target);
    if (control) reviseControl(control);
  });
  root.addEventListener('focusout', event => {
    const control = fieldControl(event.target);
    if (control) commitControl(control);
    if (event.target.closest('[data-panel-marks]')) queueMicrotask(refresh);
  });
  for (const type of ['input', 'change']) {
    root.addEventListener(type, event => {
      const control = fieldControl(event.target);
      if (control && !event.isComposing) commitControl(control);
    });
  }
  root.addEventListener('compositionstart', event => {
    const control = fieldControl(event.target);
    if (control) reviseControl(control).composing = true;
  });
  root.addEventListener('compositionend', event => {
    const control = fieldControl(event.target);
    if (!control) return;
    const state = controls.get(control);
    if (state) state.composing = false;
    commitControl(control);
  });
  root.addEventListener('click', event => {
    const node = event.target.closest('[data-panel-action]');
    if (!node || node.disabled || store.state().composing) return;
    sync();
    void action(node).catch(error => ctx.toast(error.message || '操作未能完成。'));
  });
  return {render, refresh, sync};
}

export {createPanel};
