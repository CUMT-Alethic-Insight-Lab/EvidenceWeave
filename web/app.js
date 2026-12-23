import {esc, icon, docUrl} from './common.js';
import {createReviewStore} from './store.js';
import {createPanel} from './panel.js';
import {createLibrary} from './library.js';
import {createJournal} from './journal.js';

const $ = id => document.getElementById(id);
const tabs = ['words', 'evidence', 'compare', 'rewrite', 'logic'];
const filters = [
  ['all', '全部位置'],
  ['priority', '重点位置'],
  ['evidence', '有证据线索'],
  ['compare', '有旧版定位'],
  ['candidate', '仅文字相似候选'],
  ['unpaired', '未配对'],
  ['filled', '本人已填'],
  ['unfilled', '本人未填'],
  ['flag', '待讨论'],
];
const labels = {table: '表格', caption: '图表说明'};

function groupBy(rows, by) {
  const groups = new Map();
  for (const row of rows) {
    const key = by(row);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(row);
  }
  return groups;
}

function ledgerUrl(options) {
  return '/api/ledger?' + new URLSearchParams({...options, share: '1'});
}

function tableText(text) {
  const rows = text.split(/\r?\n/u).map(row => {
    return row.trim().replace(/^\||(?<!\\)\|$/gu, '').split(/(?<!\\)\|/u)
      .map(cell => cell.trim().replaceAll('\\|', '|'));
  });
  const hasHeader = rows[1]?.every(cell => /^:?-{3,}:?$/u.test(cell));
  const body = rows.slice(hasHeader ? 2 : 0);
  return '<div class="lineTable"><table>' +
    (hasHeader ? '<thead><tr>' + rows[0].map(cell => '<th scope="col">' + esc(cell) + '</th>').join('') + '</tr></thead>' : '') +
    '<tbody>' + body.map(row => '<tr>' + row.map(cell => '<td>' + esc(cell) + '</td>').join('') + '</tr>').join('') +
    '</tbody></table></div>';
}

function escapeLaneText(text) {
  return esc(text).replaceAll('\r', '&#13;');
}

function markText(text, marks) {
  const boundaries = new Set([0, text.length]);
  for (const {start, text: excerpt} of marks) {
    boundaries.add(start);
    boundaries.add(start + excerpt.length);
  }
  const offsets = [...boundaries].sort((a, b) => a - b);
  let html = '';
  for (let n = 1; n < offsets.length; n++) {
    const start = offsets[n - 1], end = offsets[n];
    const content = escapeLaneText(text.slice(start, end));
    const matched = marks.filter(mark => mark.start <= start && end <= mark.start + mark.text.length);
    html += matched.length ? '<mark title="' + esc(matched.map(mark => mark.note).filter(Boolean).join('\n')) + '">' + content + '</mark>' : content;
  }
  return html;
}

function start(D) {
  const items = new Map(D.items.map(item => [item.id, item]));
  const docs = new Map(D.documents.map(doc => [doc.id, doc]));
  const prev = new Map(D.previousItems.map(item => [item.id, item]));
  const groups = groupBy(D.items.filter(item => item.group), item => item.group);
  const chapters = groupBy(D.items, item => item.tag);
  const titles = new Map([...chapters].map(([tag, rows]) => {
    return [tag, rows.find(item => item.section)?.section || (tag ? '章节 ' + tag : '正文')];
  }));
  const advisory = new URLSearchParams(location.search).get('role') === 'assistant';
  const store = createReviewStore(D);
  const prefix = 'ew-desk:' + D.dataset + ':';
  const toc = new Map();
  const lineNodes = new Map();
  const chapterNodes = new Map();
  const originalSearchText = new Map(D.items.map(item => {
    const old = prev.get(item.oldId);
    const terms = [item.id, item.tag, item.section, item.loc, item.en, item.zh, item.oldId, old?.en, old?.zh, old?.loc];
    for (const source of item.sources) terms.push(source.doc, docs.get(source.doc)?.short, docs.get(source.doc)?.title, source.label, source.note, source.anchor);
    return [item.id, terms.filter(Boolean).join(' ').toLowerCase()];
  }));
  const narrow = matchMedia('(max-width: 800px)');
  const narrowToc = matchMedia('(max-width: 1080px)');
  const defaultRole = store.roles[0];
  let role = advisory ? store.roles[2] : preference('role', defaultRole);
  if (!store.roles.includes(role)) role = defaultRole;
  let language = preference('language', 'both');
  if (!['both', 'en', 'zh'].includes(language)) language = 'both';
  let screen = 'read', tab = 'words', current = D.items[0], filter = 'all', query = '';
  let sidebarOpen = false, sidebarCollapsed = false, panelOpen = false;
  let displayed = [], matchedIds = new Set(), counts = new Map(), pinCurrent = false;
  let records = new Map(), filled = new Set(), flagged = new Set();
  let articleKey = null, emptyMessage, syncTimer, toastTimer, composingFind = false, lastPanelItem;
  let displayedBeforeFilter = current;

  const ctx = {
    D, store, docs, prev, groups, advisory,
    get role() { return role; },
    get current() { return current; },
    get tab() { return tab; },
    get screen() { return screen; },
    go, step, setTab, closePanel, openLibrary, toast, copy, copyLedger, copyLink, refresh,
    history(scope) { if (captureInput()) journal.history(scope); },
  };
  const panel = createPanel(ctx);
  const library = createLibrary(ctx);
  const journal = createJournal(ctx);

  function preference(name, fallback) {
    try { return localStorage.getItem(prefix + name) ?? fallback; }
    catch { return fallback; }
  }

  function remember(name, value) {
    try { localStorage.setItem(prefix + name, value); }
    catch { /* Browser preferences are optional. */ }
  }

  function toast(message) {
    $('toast').textContent = message;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { $('toast').textContent = ''; }, 2800);
  }

  async function copy(text, successMsg = '已复制') {
    try {
      await navigator.clipboard.writeText(text);
      toast(successMsg);
    } catch {
      const fallback = document.createElement('dialog');
      fallback.className = 'copyFallback';
      fallback.innerHTML = '<h2>手动复制</h2><p>浏览器未授权写入剪贴板，可按 Ctrl+C 复制下方内容。</p><textarea readonly rows="9" aria-label="待复制内容"></textarea><button class="btn">关闭</button>';
      const box = fallback.querySelector('textarea');
      box.value = text;
      fallback.querySelector('button').onclick = () => fallback.close();
      fallback.onclose = () => fallback.remove();
      document.body.append(fallback);
      fallback.showModal();
      box.select();
    }
  }

  async function copyMarkdown(options, successMsg) {
    try {
      const response = await fetch(ledgerUrl(options));
      if (!response.ok) throw Error('ledger');
      await copy(await response.text(), successMsg);
    } catch {
      toast('无法读取证据台账');
    }
  }

  function copyLedger(itemId) {
    return copyMarkdown({item: itemId}, '已复制本句 Markdown');
  }

  function sentenceHash() {
    return current ? '#s=' + encodeURIComponent(current.id) + (tab === 'words' ? '' : '&tab=' + tab) : '';
  }

  function copyLink() {
    const url = new URL(location.href);
    url.hash = sentenceHash();
    return copy(url.href, '已复制句子链接');
  }

  function updateHash(push = false) {
    const hash = sentenceHash();
    if (hash) remember('position:' + role, hash);
    if (location.hash !== hash) {
      history[push ? 'pushState' : 'replaceState'](null, '', location.pathname + location.search + hash);
    }
  }

  function readHash(value = location.hash) {
    const hash = value.slice(1);
    try {
      if (!hash.includes('=')) return [decodeURIComponent(hash), 'words'];
      const params = new URLSearchParams(hash);
      return [params.get('s'), tabs.includes(params.get('tab')) ? params.get('tab') : 'words'];
    } catch { return ['', 'words']; }
  }

  function captureInput() {
    if (store.state().composing) {
      toast('请先完成当前文字输入');
      return false;
    }
    if (screen === 'read' && lastPanelItem) {
      try { panel.sync(); }
      catch (error) {
        toast(error.message || '请检查当前输入');
        return false;
      }
    }
    return true;
  }

  function saveStatus() {
    const state = store.state();
    const pending = state.pending;
    const blocked = state.blocked;
    const mayHaveFailed = state.error && (pending || !state.ok);
    const status = blocked ? 'conflict' : mayHaveFailed ? 'error' : pending ? 'pending' : state.ok ? 'ok' : 'loading';
    const message = {
      conflict: '冲突 ' + blocked,
      error: pending ? '保存失败' : '连接失败',
      pending: '待保存 ' + pending,
      ok: '本机已同步',
      loading: '连接中',
    };
    $('save').dataset.state = status;
    $('saveLabel').textContent = message[status];
    $('save').title = ['当前窗口', message[status], mayHaveFailed ? state.error : ''].filter(Boolean).join(' · ');
    $('save').setAttribute('aria-label', '当前窗口 · ' + message[status] + '，打开保存状态');
  }

  function indexRecords() {
    records = groupBy(store.current().filter(row => row.role === role), row => row.scope);
    filled = new Set();
    flagged = new Set();
    for (const item of D.items) {
      const sentence = records.get('s:' + item.id) || [];
      if (sentence.length || item.sources.some(source => records.has('e:' + source.id))) filled.add(item.id);
      if (sentence.some(row => row.field === 'flag' && row.value === '待讨论')) flagged.add(item.id);
    }
  }

  const filtering = () => Boolean(query.trim() || filter !== 'all');

  function clearFilters() {
    filter = 'all';
    query = '';
    $('filter').value = filter;
    $('find').value = '';
  }

  function refreshMatches(keepCurrent) {
    const tokens = query.toLowerCase().trim().split(/\s+/u).filter(Boolean);
    const passes = {
      all: () => true,
      priority: item => item.priority,
      evidence: item => item.sources.length > 0,
      compare: item => Boolean(item.oldId),
      candidate: item => item.match === 'candidate',
      unpaired: item => !item.oldId || item.match === 'unpaired',
      filled: item => filled.has(item.id),
      unfilled: item => !filled.has(item.id),
      flag: item => flagged.has(item.id),
    }[filter];
    displayed = D.items.filter(item => {
      if (!passes(item)) return false;
      if (!tokens.length) return true;
      const value = originalSearchText.get(item.id) + ' ' +
        (records.get('s:' + item.id) || []).map(row => row.value).join(' ').toLowerCase();
      return tokens.every(token => value.includes(token));
    });
    matchedIds = new Set(displayed.map(item => item.id));
    counts = groupBy(displayed, item => item.tag);
    pinCurrent = Boolean(keepCurrent && current && !matchedIds.has(current.id));
  }

  function renderToc() {
    const filtered = filtering();
    $('tocLabel').textContent = filtered ? '匹配章节' : '全文目录';
    $('tocTotal').hidden = filtered;
    $('tocTotal').textContent = String(D.items.length);
    $('clearFilters').hidden = !filtered;
    for (const [tag, button] of toc) {
      const count = counts.get(tag)?.length || 0;
      button.disabled = !count;
      button.lastElementChild.textContent = String(count);
      if (current && tag === current.tag) button.setAttribute('aria-current', 'true');
      else button.removeAttribute('aria-current');
    }
    const chapter = current ? chapters.get(current.tag) : undefined;
    $('progress').hidden = !chapter?.length;
    if (chapter?.length) {
      const done = chapter.filter(item => filled.has(item.id)).length;
      $('progressCount').textContent = done + ' / ' + chapter.length;
      $('progressBar').max = chapter.length;
      $('progressBar').value = done;
    }
  }

  function lane(item, lang) {
    if (!item[lang]) return '';
    const content = item.kind === 'table' ? tableText(item[lang]) : escapeLaneText(item[lang]);
    return '<div class="readingLane" lang="' + (lang === 'en' ? 'en' : 'zh-CN') + '" data-lane="' + lang + '">' + content + '</div>';
  }

  function itemMarkup(item) {
    return '<article class="readingLine" data-id="' + esc(item.id) + '" data-kind="' + esc(item.kind) + '" tabindex="-1">' +
      '<div class="lineMeta"><span class="lineId code">' + esc(item.id) + '</span>' +
      (labels[item.kind] ? '<span class="lineKind">' + esc(labels[item.kind]) + '</span>' : '') +
      (item.priority ? '<span class="linePriority">重点</span>' : '') +
      '<span class="lineProgress" hidden></span>' +
      (item.sources.length ? '<button type="button" class="lineEvidence" data-evidence aria-label="' +
        esc(item.id) + ' 的证据线索">证据 <span>' + item.sources.length + '</span></button>' : '') +
      '</div>' + lane(item, 'en') + lane(item, 'zh') + '</article>';
  }

  function buildArticle() {
    const key = filtering() ? 'results' : 'chapter:' + (current?.tag || '');
    if (key === articleKey) return false;
    articleKey = key;
    lineNodes.clear();
    chapterNodes.clear();
    const sections = filtering() ? [...chapters] : current ? [[current.tag, chapters.get(current.tag)]] : [];
    const heading = !filtering() && D.title && D.title !== D.items[0]?.en && D.items[0]?.tag === current?.tag
      ? '<h2 class="paperTitle">' + esc(D.title) + '</h2>' : '';
    $('article').innerHTML = '<div class="paperFlow">' + heading +
      sections.map(([tag, lines]) => {
        return '<section data-chapter="' + esc(tag) + '" aria-label="' + esc(titles.get(tag)) + '">' +
          (filtering() ? '<h2 class="resultChapter">' + esc(titles.get(tag)) + '</h2>' : '') +
          lines.map(itemMarkup).join('') + '</section>';
      }).join('') +
      '<p class="readerEmpty" hidden></p></div>';
    for (const el of $('article').querySelectorAll('[data-chapter]')) chapterNodes.set(el.dataset.chapter, el);
    for (const el of $('article').querySelectorAll('[data-id]')) lineNodes.set(el.dataset.id, el);
    emptyMessage = $('article').querySelector('.readerEmpty');
    return true;
  }

  function updateMarks(item, el, rows, selection) {
    if (item.kind === 'table' || (selection && el.contains(selection.anchorNode))) return;
    for (const span of el.querySelectorAll('[data-lane]')) {
      const lang = span.dataset.lane;
      const marks = [];
      for (const row of rows) {
        if (!row.field.startsWith('mark_')) continue;
        try {
          const saved = JSON.parse(row.value);
          if (saved.lane === lang && Number.isInteger(saved.start) && typeof saved.text === 'string' &&
              item[lang].slice(saved.start, saved.start + saved.text.length) === saved.text) marks.push(saved);
        } catch { /* Ignore malformed legacy annotation display. */ }
      }
      const key = JSON.stringify(marks);
      if (span.ewMarks !== key) {
        span.ewMarks = key;
        if (marks.length || span.querySelector('mark')) span.innerHTML = markText(item[lang], marks);
      }
    }
  }

  function syncArticle(drawMarks) {
    const selection = getSelection();
    const activeSelection = selection && !selection.isCollapsed ? selection : null;
    const visibleChapters = new Set();
    let visible = 0;
    for (const [id, el] of lineNodes) {
      const item = items.get(id);
      const active = id === current?.id;
      const hide = !matchedIds.has(id) && !(active && pinCurrent);
      el.hidden = hide;
      if (hide) continue;
      visible++;
      visibleChapters.add(item.tag);
      el.classList.toggle('active', active);
      el.tabIndex = active ? 0 : -1;
      if (active) el.setAttribute('aria-current', 'true');
      else el.removeAttribute('aria-current');
      const state = el.querySelector('.lineProgress');
      state.hidden = !filled.has(id);
      state.textContent = flagged.has(id) ? '待讨论' : '已填';
      state.classList.toggle('isFlagged', flagged.has(id));
      if (drawMarks) updateMarks(item, el, records.get('s:' + id) || [], activeSelection);
    }
    for (const [tag, section] of chapterNodes) section.hidden = !visibleChapters.has(tag);
    emptyMessage.hidden = visible > 0;
    emptyMessage.textContent = D.items.length ? '未找到符合条件的位置' : '此稿件还没有可阅读的内容';
  }

  function readingBar() {
    $('articleTitle').textContent = filtering() ? '匹配 ' + displayed.length + ' 处' : titles.get(current?.tag) || D.name;
    $('article').dataset.language = language;
    for (const button of $('language').children) {
      button.setAttribute('aria-pressed', String(button.dataset.language === language));
    }
    const itemVisible = current && (matchedIds.has(current.id) || pinCurrent);
    const url = docUrl(docs.get(D.doc), current?.page);
    $('openDraft').hidden = !url;
    if (url) $('openDraft').href = url;
    $('copyGroup').hidden = !itemVisible || !current?.group;
    $('downloadChapter').hidden = !itemVisible || !current?.tag;
    if (current?.tag) {
      $('downloadChapter').href = ledgerUrl({tag: current.tag});
      $('downloadChapter').download = D.name + '-' + current.tag + '-证据台账.md';
    }
    $('mobileReview').textContent = current ? '审阅 ' + current.id : '打开审阅';
  }

  function viewChrome() {
    const read = screen === 'read';
    const itemVisible = current && (matchedIds.has(current.id) || pinCurrent);
    $('work').hidden = !read;
    $('wide').hidden = read;
    $('sidebarToggle').hidden = !read;
    $('sidebar').hidden = !read || (narrowToc.matches ? !sidebarOpen : sidebarCollapsed);
    $('sidebarToggle').setAttribute('aria-expanded', String(!$('sidebar').hidden));
    $('review').hidden = !read || !itemVisible || (narrow.matches && !panelOpen);
    $('mobileBar').hidden = !read || !itemVisible || !narrow.matches;
    $('mobileReview').setAttribute('aria-expanded', String(narrow.matches && panelOpen));
    $('deskVeil').hidden = !read || !(narrowToc.matches && sidebarOpen || narrow.matches && panelOpen && itemVisible);
    $('deskVeil').classList.toggle('panelVeil', narrow.matches && panelOpen && !sidebarOpen);
    for (const item of $('nav').children) {
      if (item.dataset.screen === screen) item.setAttribute('aria-current', 'page');
      else item.removeAttribute('aria-current');
    }
  }

  function renderRead(forcePanel = false) {
    const rebuilt = buildArticle();
    syncArticle(true);
    readingBar();
    renderToc();
    viewChrome();
    if (current && (forcePanel || lastPanelItem !== current)) {
      lastPanelItem = current;
      panel.render();
    }
    return rebuilt;
  }

  function alignCurrent(block = 'nearest') {
    if (!filtering() && current === D.items[0] && block === 'start') {
      $('article').scrollTop = 0;
      return;
    }
    lineNodes.get(current?.id)?.scrollIntoView({block, inline: 'nearest'});
  }

  function showPanel() {
    if (!narrow.matches || $('mobileBar').hidden || panelOpen) return;
    sidebarOpen = false;
    panelOpen = true;
    viewChrome();
    $('review').querySelector('.ew-panel-close')?.focus({preventScroll: true});
  }

  function closePanel() {
    if (!panelOpen || !captureInput()) return;
    const restoreFocus = $('review').contains(document.activeElement) || document.activeElement === document.body;
    panelOpen = false;
    viewChrome();
    if (!$('mobileBar').hidden && restoreFocus) $('mobileReview').focus();
  }

  function setSidebar(open, focusSearch = false) {
    if (screen !== 'read') {
      if (!open || !selectScreen('read')) return;
    }
    if (open && panelOpen && !captureInput()) return;
    if (open) panelOpen = false;
    sidebarOpen = open && narrowToc.matches;
    sidebarCollapsed = !open && !narrowToc.matches;
    viewChrome();
    if (open && focusSearch) $('find').focus();
    else if (!open && $('sidebar').contains(document.activeElement)) $('sidebarToggle').focus();
  }

  function selectItem(id, nextTab, {open = true, allowClear = true, push = false} = {}) {
    const item = items.get(id);
    if (!item || !captureInput()) return false;
    if (filtering() && !matchedIds.has(id) && allowClear) {
      clearFilters();
      refreshMatches(false);
    }
    const rerender = tab !== nextTab || screen !== 'read';
    current = item;
    tab = nextTab;
    screen = 'read';
    sidebarOpen = false;
    if (matchedIds.has(id)) pinCurrent = false;
    const rebuilt = renderRead(rerender);
    alignCurrent(rebuilt ? 'start' : 'nearest');
    if (open) showPanel();
    updateHash(push);
    return true;
  }

  function go(id, nextTab = 'words') {
    return selectItem(id, tabs.includes(nextTab) ? nextTab : 'words', {push: true});
  }

  function step(direction, focusWithoutPanel = false) {
    const index = displayed.findIndex(item => item.id === current?.id);
    let next = index < 0 ? null : displayed[index + direction];
    if (index < 0) {
      const currentIndex = D.items.indexOf(current);
      const pool = direction < 0 ? [...displayed].reverse() : displayed;
      next = pool.find(item => (D.items.indexOf(item) - currentIndex) * direction > 0);
    }
    if (next && selectItem(next.id, tab, {open: panelOpen, allowClear: false}) && focusWithoutPanel) {
      lineNodes.get(next.id)?.focus({preventScroll: true});
    }
  }

  function setTab(next) {
    if (!tabs.includes(next) || tab === next || !captureInput()) return;
    tab = next;
    panel.render();
    updateHash();
  }

  function selectScreen(next) {
    if (screen === next) return true;
    if (!captureInput()) return false;
    screen = next;
    sidebarOpen = false;
    panelOpen = false;
    viewChrome();
    if (next === 'read') {
      renderRead(true);
      alignCurrent();
    } else if (next === 'library') library.render();
    else journal.render();
    return true;
  }

  function openLibrary(doc = '', page = 0) {
    if (selectScreen('library')) library.open(doc, page);
  }

  function changeFilters() {
    if (!captureInput()) return;
    if (!filtering()) {
      displayedBeforeFilter = current;
    }
    query = $('find').value;
    filter = $('filter').value;
    refreshMatches(false);
    if (!filtering() && displayedBeforeFilter) current = displayedBeforeFilter;
    else if (displayed.length && !matchedIds.has(current?.id)) current = displayed[0];
    const rebuilt = renderRead();
    alignCurrent(rebuilt ? 'start' : 'nearest');
    updateHash();
  }

  function changeRole() {
    const next = $('role').value;
    if (advisory || !store.roles.includes(next) || !captureInput()) {
      $('role').value = role;
      return;
    }
    role = next;
    remember('role', role);
    refresh();
  }

  function refresh() {
    saveStatus();
    indexRecords();
    refreshMatches(true);
    if (screen === 'read') {
      if (store.state().composing) return;
      renderRead(true);
    } else if (screen !== 'library') journal.render();
  }

  async function sync() {
    if (!captureInput()) return;
    try {
      const done = await store.flush();
      await store.refresh(true);
      if (done && ![...store.queue.values()].some(row => row.role === role)) {
        toast('已同步到本机');
      } else journal.status();
    } catch {
      journal.status();
    }
  }

  function updateFromStore(event) {
    saveStatus();
    if (store.state().composing) return;
    if (event.detail.mode !== 'input' && screen === 'read' && lastPanelItem) panel.refresh();
    clearTimeout(syncTimer);
    syncTimer = setTimeout(() => {
      if (store.state().composing) return;
      indexRecords();
      refreshMatches(pinCurrent || matchedIds.has(current?.id));
      if (screen === 'read') {
        syncArticle(true);
        readingBar();
        renderToc();
        viewChrome();
      }
    }, 16);
  }

  function addHandlers() {
    $('nav').addEventListener('click', event => {
      const button = event.target.closest('[data-screen]');
      if (button) selectScreen(button.dataset.screen);
    });
    $('sidebarToggle').addEventListener('click', () => setSidebar($('sidebar').hidden));
    $('sidebarClose').addEventListener('click', () => setSidebar(false));
    $('mobileReview').addEventListener('click', showPanel);
    $('deskVeil').addEventListener('click', () => sidebarOpen ? setSidebar(false) : closePanel());
    $('save').addEventListener('click', () => { if (captureInput()) journal.status(); });
    $('io').addEventListener('click', () => { if (captureInput()) journal.io(); });
    $('role').addEventListener('change', changeRole);
    $('toc').addEventListener('click', event => {
      const button = event.target.closest('[data-tag]');
      if (!button) return;
      const section = counts.get(button.dataset.tag);
      if (section?.length && selectItem(section[0].id, tab, {open: false, push: true})) alignCurrent('start');
    });
    $('clearFilters').addEventListener('click', () => {
      if (!captureInput()) return;
      $('filter').value = 'all';
      $('find').value = '';
      changeFilters();
    });
    $('find').addEventListener('compositionstart', () => { composingFind = true; });
    $('find').addEventListener('compositionend', () => { composingFind = false; changeFilters(); });
    $('find').addEventListener('input', event => {
      if (!event.isComposing && !composingFind) changeFilters();
    });
    $('filter').addEventListener('change', changeFilters);
    $('language').addEventListener('click', event => {
      const button = event.target.closest('[data-language]');
      if (!button) return;
      language = button.dataset.language;
      remember('language', language);
      readingBar();
      alignCurrent();
    });
    $('copyGroup').addEventListener('click', () => {
      if (current?.group) void copyMarkdown({group: current.group}, '已复制本段 Markdown');
    });
    $('article').addEventListener('click', event => {
      const line = event.target.closest('[data-id]');
      if (!line) return;
      if (event.target.closest('[data-evidence]')) {
        selectItem(line.dataset.id, 'evidence', {allowClear: false, push: true});
        return;
      }
      const selection = getSelection();
      if (selection && !selection.isCollapsed && line.contains(selection.anchorNode)) {
        if (line.dataset.id !== current?.id) selectItem(line.dataset.id, 'words', {open: false, allowClear: false});
        return;
      }
      selectItem(line.dataset.id, tab, {allowClear: false, push: true});
    });
    $('article').addEventListener('keydown', event => {
      if (event.key === 'Enter' && event.target.matches('[data-id]')) {
        event.preventDefault();
        selectItem(event.target.dataset.id, tab, {allowClear: false});
      }
    });
    document.addEventListener('selectionchange', () => {
      if (screen === 'read' && getSelection()?.isCollapsed && !store.state().composing) {
        const el = lineNodes.get(current?.id);
        if (el) updateMarks(current, el, records.get('s:' + current.id) || [], null);
      }
    });
    document.addEventListener('keydown', event => {
      if (event.isComposing || event.keyCode === 229 || document.querySelector('dialog[open]')) return;
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
        event.preventDefault();
        void sync();
        return;
      }
      if (event.key === 'Escape' && sidebarOpen) setSidebar(false);
      else if (event.key === 'Escape' && panelOpen) closePanel();
      if (event.altKey || event.ctrlKey || event.metaKey || event.target.closest?.('input, textarea, select, [contenteditable]')) return;
      if (event.key === '/') {
        event.preventDefault();
        setSidebar(true, true);
      } else if (screen === 'read' && (event.key === 'j' || event.key === 'k')) {
        event.preventDefault();
        step(event.key === 'j' ? 1 : -1, !panelOpen);
      }
    });
    window.addEventListener('hashchange', () => {
      const [id, nextTab] = readHash();
      const target = items.get(id) || D.items[0];
      if (!target) return;
      const targetTab = items.has(id) ? nextTab : 'words';
      if (!selectItem(target.id, targetTab, {open: targetTab !== 'words'})) updateHash();
    });
    window.addEventListener('review-store', updateFromStore);
    narrowToc.addEventListener('change', () => { sidebarOpen = false; viewChrome(); });
    narrow.addEventListener('change', () => { panelOpen = false; viewChrome(); });
  }

  $('paperName').textContent = D.name || 'EvidenceWeave';
  $('paperName').title = D.title || D.name;
  $('paperVersion').textContent = 'EvidenceWeave' + (D.version ? ' · ' + D.version : '');
  document.title = (D.name || 'EvidenceWeave') + ' · 作者审阅台';
  $('sidebarToggle').innerHTML = icon('sidebar');
  $('sidebarClose').innerHTML = icon('close');
  $('ioIcon').innerHTML = icon('download');
  $('searchIcon').innerHTML = icon('search');
  $('filterIcon').innerHTML = icon('filter');
  for (const [value, label] of filters) $('filter').add(new Option(label, value));
  for (const name of advisory ? [role] : store.roles) $('role').add(new Option(name, name));
  $('role').value = role;
  $('role').disabled = advisory;
  for (const [tag, title] of titles) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'tocChapter';
    button.dataset.tag = tag;
    button.title = title;
    button.innerHTML = '<span class="tocNumber code">' + esc(tag) + '</span><span class="tocName">' + esc(title) +
      '</span><span class="tocCount code"></span>';
    $('toc').append(button);
    toc.set(tag, button);
  }

  const explicitHash = location.hash || (location.href.endsWith('#') ? '#' : '');
  const [id, initialTab] = readHash(explicitHash || preference('position:' + role, ''));
  if (items.has(id)) {
    current = items.get(id);
    tab = initialTab;
    panelOpen = narrow.matches && initialTab !== 'words';
  }
  $('boot').hidden = true;
  $('nav').hidden = false;
  $('deskActions').hidden = false;
  addHandlers();
  saveStatus();
  indexRecords();
  refreshMatches(false);
  renderRead(true);
  alignCurrent('start');
  updateHash();
  void store.refresh();
}

try {
  const response = await fetch('/api/project');
  if (!response.ok) throw Error('project');
  start(await response.json());
} catch (error) {
  $('boot').hidden = false;
  $('boot').textContent = '无法载入稿件，请确认本机审阅服务已启动。';
  console.error('EvidenceWeave:', error);
}
