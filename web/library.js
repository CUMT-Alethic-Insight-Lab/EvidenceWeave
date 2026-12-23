import { docUrl, esc, numberLabel } from "./common.js";

const kinds = {
  citation: "书目文献",
  attachment: "补充材料",
  candidate: "候选来源",
  legacy: "历史资料",
  manuscript: "当前稿件",
  previous: "旧版稿件",
};

const provenance = {
  cite: "本句显式引用",
  paragraph: "同段线索",
  previous: "旧版线索",
  guide: "整理定位",
};

function https(value) {
  try {
    const url = new URL(value);
    return url.protocol === "https:" ? url.href : "";
  } catch {
    return "";
  }
}

function link(url, text, className = "link") {
  return url
    ? `<a class="${className}" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(text)} ↗</a>`
    : "";
}

function option(value, label) {
  return `<option value="${esc(value)}">${esc(label)}</option>`;
}

function pageCount(doc) {
  const count = Number(doc.pages);
  return Number.isSafeInteger(count) && count > 0 ? count : 0;
}

function validPage(doc, value) {
  const page = Number(value);
  const limit = pageCount(doc);
  return Number.isSafeInteger(page) && page > 0 && (!limit || page <= limit) ? page : 0;
}

function locateButton(doc, page, label, className = "btn") {
  return `<button type="button" class="${className}" data-library-action="locate" data-doc="${esc(doc.id)}" data-page="${page}">${esc(label)}</button>`;
}

function searchButton(anchor) {
  return `<button type="button" class="link ew-library-keyword" data-library-action="anchor" data-query="${esc(anchor)}" title="在本篇检索">${esc(anchor)}</button>`;
}

function sourceSites(doc, source) {
  return [...new Set([https(source.link), https(source.origin)])]
    .filter((url) => url && url !== https(doc.origin));
}

export function createLibrary(ctx) {
  const { D, docs } = ctx;
  const references = new Map();
  const topics = new Map();
  const context = new Map();

  D.items.forEach((item) => {
    if (item.tag && (!topics.has(item.tag) || item.section)) topics.set(item.tag, item.section || item.tag);
    const group = ctx.groups.get(item.group) || [];
    const index = group.indexOf(item);
    if (index >= 0) context.set(item.id, [group[index - 1], group[index + 1]]);
    for (const source of item.sources) {
      if (!docs.has(source.doc)) continue;
      if (!references.has(source.doc)) references.set(source.doc, []);
      references.get(source.doc).push({ item, source });
    }
  });

  const directory = D.documents.map((doc) => {
    const refs = references.get(doc.id) || [];
    const tags = new Set(refs.map(({ item }) => item.tag));
    const terms = [doc.title, doc.short, doc.id, doc.origin];
    for (const { item, source } of refs) {
      terms.push(item.section, item.tag, item.en, item.zh, source.label, source.anchor, source.note);
    }
    return { doc, tags, searchable: terms.join(" ").toLowerCase() };
  });
  const hasCitations = directory.some(({ doc }) => doc.kind === "citation");
  const state = { doc: "", page: 0, view: hasCitations ? "citation" : "all", topic: "", filter: "" };

  let root;
  let wide;
  let searchRequest;
  let textRequest;

  const byRole = (name) => root.querySelector(`[data-library="${name}"]`);
  const active = () => ctx.screen === "library" && root?.isConnected && root.parentElement === wide;
  const selected = () => docs.get(state.doc);

  function matches(entry) {
    return (state.view === "all" || entry.doc.kind === "citation")
      && (!state.topic || entry.tags.has(state.topic))
      && state.filter.trim().toLowerCase().split(/\s+/u).every((term) => entry.searchable.includes(term));
  }

  function versionLine(doc) {
    return [doc.id, doc.short || kinds[doc.kind], doc.format === "pdf" ? "PDF" : "网页"].filter(Boolean).join(" · ");
  }

  function renderDirectory() {
    const filtered = directory.filter(matches);
    byRole("directory").innerHTML = filtered.length
      ? `<ul class="ew-library-list">${filtered.map(({ doc }) => `
        <li><button type="button" data-library-action="locate" data-doc="${esc(doc.id)}" data-page="0"
                    ${doc.id === state.doc ? 'aria-current="true"' : ""}>
          <span class="ew-library-title">${esc(doc.title)}</span>
          <span class="ew-library-meta">${esc(versionLine(doc))}</span>
        </button></li>`).join("")}</ul>`
      : '<p class="muted">没有匹配的资料。</p>';
  }

  function locationsFor(doc) {
    const locations = new Map();
    for (const { item, source } of references.get(doc.id) || []) {
      if (state.topic && item.tag !== state.topic) continue;
      const pages = [...new Set(source.pages.map((page) => validPage(doc, page)).filter(Boolean))];
      const label = source.label || "";
      const sites = sourceSites(doc, source);
      if (!pages.length && !label && !source.anchor && !source.note && !sites.length) continue;
      const key = JSON.stringify([label.trim().toLowerCase(), pages]);
      if (!locations.has(key)) {
        locations.set(key, { label, pages, anchors: new Set(), notes: new Set(), sites: new Set() });
      }
      const location = locations.get(key);
      if (source.anchor) location.anchors.add(source.anchor);
      if (source.note) location.notes.add(source.note);
      for (const site of sites) location.sites.add(site);
    }
    return [...locations.values()];
  }

  function renderLocations(doc) {
    const locations = locationsFor(doc);
    if (!locations.length) return "";
    return `<section class="ew-library-section" aria-label="章节、图表与页码">
      <h3>章节、图表与页码</h3>
      <ul class="ew-library-locations">${locations.map(({ label, pages, anchors, notes, sites }) => `<li>
        <div class="ew-library-location">
          ${label ? `<strong>${esc(label)}</strong>` : ""}
          ${pages.length ? pages.map((page) => doc.format === "pdf"
            ? link(docUrl(doc, page), numberLabel(doc, page))
            : locateButton(doc, page, numberLabel(doc, page), "link")).join("")
            : '<span class="muted">页段待定位</span>'}
          ${[...sites].map((site) => link(site, new URL(site).host)).join("")}
        </div>
        ${[...notes].map((note) => `<p class="ew-library-note">${esc(note)}</p>`).join("")}
        ${anchors.size ? `<div class="ew-library-keywords"><span class="muted">检索词</span>
          ${[...anchors].map((anchor) => D.hasCorpus ? searchButton(anchor) : `<span>${esc(anchor)}</span>`).join("")}
        </div>` : ""}
      </li>`).join("")}</ul>
    </section>`;
  }

  function renderReferences(doc) {
    const rows = new Map();
    for (const ref of references.get(doc.id) || []) {
      if (state.topic && ref.item.tag !== state.topic) continue;
      if (!rows.has(ref.item.id)) rows.set(ref.item.id, { item: ref.item, vias: new Set() });
      if (provenance[ref.source.via]) rows.get(ref.item.id).vias.add(provenance[ref.source.via]);
    }
    if (!rows.size) {
      return '<section class="ew-library-section"><h3>稿件引用句</h3><p class="muted">这个范围暂无关联稿句。</p></section>';
    }
    return `<section class="ew-library-section" aria-label="稿件引用句">
      <h3>稿件引用句</h3>
      <ul class="ew-library-references">${[...rows.values()].map(({ item, vias }) => {
        const [prev, next] = context.get(item.id) || [];
        const sentence = item.zh || item.en;
        const detail = [
          prev && `<p><span class="ew-library-meta">上文</span> ${esc(prev.zh || prev.en)}</p>`,
          item.zh && item.en && `<p lang="en">${esc(item.en)}</p>`,
          next && `<p><span class="ew-library-meta">下文</span> ${esc(next.zh || next.en)}</p>`,
        ].filter(Boolean).join("");
        return `<li>
          <div class="ew-library-reference-head">
            <button type="button" class="link" data-library-action="sentence" data-item="${esc(item.id)}">
              ${esc(item.id)} <span class="ew-library-sr">返回审查</span>
            </button>
            <span class="ew-library-meta">${esc([item.section, ...vias].filter(Boolean).join(" · "))}</span>
          </div>
          <p lang="${item.zh ? "zh" : "en"}">${esc(sentence)}</p>
          ${detail ? `<details><summary>上下文与原句</summary><div class="ew-library-context">${detail}</div></details>` : ""}
        </li>`;
      }).join("")}</ul>
    </section>`;
  }

  function renderPageControls(doc) {
    const { page } = state;
    const total = pageCount(doc);
    const pdf = doc.format === "pdf";
    const unit = pdf ? "页" : "段";
    const canBrowse = pdf || D.hasCorpus;
    if (!canBrowse && !page) return "";
    return `<div class="ew-library-page">
      ${canBrowse ? `<form class="ew-library-inline" data-library-form="page" aria-label="翻阅原文">
        ${page ? `<button type="button" class="btn" data-library-action="previous-page" ${page <= 1 ? "disabled" : ""}>上${unit}</button>` : ""}
        <label class="ew-library-page-number">${unit}号 <input name="page" type="number" required min="1" ${total ? `max="${total}"` : ""}
          value="${page || ""}" placeholder="${total ? `1–${total}` : "1"}"></label>
        <button type="submit" class="btn">${pdf ? "定位页码" : "阅读此段"}</button>
        ${page ? `<button type="button" class="btn" data-library-action="next-page" ${total && page >= total ? "disabled" : ""}>下${unit}</button>` : ""}
      </form>` : `<span class="muted">${esc(numberLabel(doc, page))} · 暂无提取文字</span>`}
      ${page ? `<button type="button" class="link" data-library-action="copy-page">复制${pdf ? "本机页链接" : "段落定位"}</button>` : ""}
    </div>`;
  }

  function renderText(doc, page, target) {
    if (!active() || !target || !root.contains(target) || !page) return;
    textRequest?.abort();
    const request = new AbortController();
    textRequest = request;
    target.textContent = "正在读取提取文字…";
    const params = new URLSearchParams({ doc: doc.id, page });
    fetch(`/api/text?${params}`, { signal: request.signal })
      .then((response) => {
        if (!response.ok) throw new Error("text");
        return response.json();
      })
      .then(({ body }) => {
        if (!active() || !root.contains(target) || request.signal.aborted) return;
        target.textContent = typeof body === "string" && body.trim() ? body : "此处没有提取文字。";
      })
      .catch(() => {
        if (!active() || !root.contains(target) || request.signal.aborted) return;
        target.textContent = "暂时无法读取此处的提取文字。";
      });
  }

  function renderDetail() {
    textRequest?.abort();
    const target = byRole("detail");
    const doc = selected();
    if (!doc) {
      target.innerHTML = directory.length
        ? '<p class="ew-library-empty muted">选择一份文献，查看所在章节、页码及关联稿句。</p>'
        : '<p class="ew-library-empty muted">当前稿件暂无登记资料。</p>';
      return;
    }
    const { page } = state;
    const pdf = doc.format === "pdf";
    const hasText = D.hasCorpus && page;
    const site = https(doc.origin);
    const primary = pdf
      ? link(docUrl(doc, page), page ? `打开 PDF 第 ${page} 页` : "打开 PDF 原件", "btn primary")
      : link(site, "打开原站", "btn primary");
    target.innerHTML = `
      <header class="ew-library-document-head">
        <p class="ew-library-meta">${esc(versionLine(doc))}${pageCount(doc) ? ` · ${pageCount(doc)} ${pdf ? "页" : "段"}` : ""}</p>
        <h2 class="ew-library-title" tabindex="-1">${esc(doc.title)}</h2>
        <div class="ew-library-inline">
          ${primary}
          ${pdf ? link(site, "公开来源") : ""}
          ${D.hasCorpus ? '<button type="button" class="link" data-library-action="search-doc">在本篇检索</button>' : ""}
        </div>
        ${doc.sha256 ? `<details class="ew-library-version"><summary>文件指纹</summary><p>SHA-256 <code>${esc(doc.sha256)}</code></p></details>` : ""}
      </header>
      ${renderLocations(doc)}
      ${renderPageControls(doc)}
      ${hasText ? (pdf
        ? `<details data-library="pdf-text" class="ew-library-transcript"><summary>查看${numberLabel(doc, page)}的提取文字</summary>
             <div class="ew-library-body" data-library="body" aria-live="polite"></div></details>`
        : `<section class="ew-library-transcript" aria-label="${esc(numberLabel(doc, page))}提取文字">
             <h3>${esc(numberLabel(doc, page))} · 网页提取文字</h3><div class="ew-library-body" data-library="body" aria-live="polite"></div></section>`)
        : ""}
      ${renderReferences(doc)}`;
    if (hasText && pdf) {
      const details = byRole("pdf-text");
      details.addEventListener("toggle", () => {
        const body = details.querySelector('[data-library="body"]');
        if (details.open && !body.textContent) renderText(doc, page, body);
      });
    } else if (hasText) {
      renderText(doc, page, byRole("body"));
    }
  }

  function searchOptions() {
    const doc = selected();
    const scope = byRole("search-form").elements.doc;
    const value = scope.value;
    scope.innerHTML = option("", "全部资料") + (doc ? option(doc.id, "当前文献") : "");
    if (doc && value === doc.id) scope.value = value;
  }

  function clearSearch() {
    searchRequest?.abort();
    byRole("search-results").replaceChildren();
  }

  async function search() {
    const form = byRole("search-form");
    const query = form.elements.q.value.trim();
    const target = byRole("search-results");
    clearSearch();
    if (!query) {
      target.textContent = "请输入检索词。";
      return;
    }
    const params = new URLSearchParams({ q: query, mode: form.elements.mode?.value || "keyword" });
    const docId = form.elements.doc.value;
    if (docId) params.set("doc", docId);
    const request = new AbortController();
    searchRequest = request;
    target.textContent = "正在检索…";
    try {
      const response = await fetch(`/api/search?${params}`, { signal: request.signal });
      if (!response.ok) throw new Error("search");
      const { hits, mode, warning } = await response.json();
      if (!active() || !root.contains(target) || request.signal.aborted) return;
      const seen = new Set();
      const rows = (Array.isArray(hits) ? hits : []).flatMap((hit) => {
        const doc = docs.get(hit.doc);
        const page = doc && validPage(doc, hit.page);
        const key = `${hit.doc}:${page}`;
        if (!page || seen.has(key)) return [];
        seen.add(key);
        return [`<li>
          <strong class="ew-library-title">${esc(doc.title)}</strong> <span class="ew-library-meta">${esc(doc.id)}</span>
          <div class="ew-library-inline">
            ${doc.format === "pdf"
              ? link(docUrl(doc, page), numberLabel(doc, page))
              : locateButton(doc, page, numberLabel(doc, page), "link")}
            ${doc.format === "pdf" ? locateButton(doc, page, "查看文献关联", "link") : ""}
          </div>
          ${hit.snippet ? `<p>${esc(hit.snippet)}</p>` : ""}
        </li>`];
      });
      target.innerHTML = `
        ${warning ? `<p class="ew-library-warning">${esc(warning)}</p>` : ""}
        <p class="ew-library-meta">${mode === "hybrid" ? "混合检索" : "关键词检索"} · ${rows.length ? `${rows.length} 处匹配` : "暂无匹配"}</p>
        ${rows.length ? `<ul class="ew-library-results">${rows.join("")}</ul>` : ""}`;
    } catch {
      if (active() && root.contains(target) && !request.signal.aborted) {
        target.textContent = "检索暂时不可用，请稍后重试。";
      }
    }
  }

  function focusSearch(query) {
    const form = byRole("search-form");
    form.elements.doc.value = state.doc;
    form.elements.q.focus();
    if (query !== undefined) {
      form.elements.q.value = query;
      search();
    }
  }

  function changePage(page, focusTarget) {
    const doc = selected();
    const next = validPage(doc, page);
    if (!next) return;
    state.page = next;
    renderDetail();
    const detail = byRole("detail");
    const button = detail.querySelector(`[data-library-action="${focusTarget}"]:not(:disabled)`);
    (button || detail.querySelector('[name="page"]'))?.focus({ preventScroll: true });
  }

  function copyPage() {
    const doc = selected();
    if (!doc || !state.page) return;
    const url = docUrl(doc, state.page);
    const label = `${doc.title} · ${numberLabel(doc, state.page)}`;
    const absolute = url && new URL(url, window.location.href).href;
    if (doc.format === "pdf" && absolute) {
      ctx.copy(absolute, "已复制本机 PDF 页链接");
      return;
    }
    ctx.copy([label, absolute].filter(Boolean).join("\n"), "已复制网页段落定位");
  }

  function render() {
    if (ctx.screen !== "library") return;
    wide = document.getElementById("wide");
    if (!wide || active()) return;
    searchRequest?.abort();
    textRequest?.abort();
    root = document.createElement("div");
    root.className = "ew-library";
    root.innerHTML = `
      <h1>文献</h1>
      <div class="ew-library-layout">
        <aside class="ew-library-sidebar" aria-label="来源目录">
          <h2>来源目录</h2>
          <div class="ew-library-filters">
            <label>资料范围 <select data-library="view">${option("citation", "书目文献")}${option("all", "全部资料")}</select></label>
            ${topics.size ? `<label>稿件主题 <select data-library="topic">${option("", "全部主题")}
              ${[...topics].map(([tag, section]) => option(tag, section === tag ? section : `${tag} · ${section}`)).join("")}</select></label>` : ""}
            <label>筛选目录 <input type="search" data-library="filter" placeholder="题名、稿句或定位词"></label>
          </div>
          <div data-library="directory"></div>
        </aside>
        <div class="ew-library-main">
          ${D.hasCorpus ? `<section class="ew-library-search" aria-label="全文检索">
            <form data-library="search-form" class="ew-library-search-form">
              <label>全文检索 <input name="q" type="search" placeholder="输入关键词、图表名或数值" required></label>
              <label>检索范围 <select name="doc"></select></label>
              ${D.hasSemantic ? `<label>检索模式 <select name="mode">${option("keyword", "关键词")}${option("hybrid", "混合检索")}</select></label>` : ""}
              <button type="submit" class="btn primary">检索</button>
            </form>
            <div data-library="search-results" aria-live="polite"></div>
          </section>` : ""}
          <article class="ew-library-detail" data-library="detail"></article>
        </div>
      </div>`;
    wide.replaceChildren(root);
    byRole("view").value = state.view;
    if (byRole("topic")) byRole("topic").value = state.topic;
    byRole("filter").value = state.filter;
    if (D.hasCorpus) searchOptions();
    root.addEventListener("input", (event) => {
      if (!active() || event.target !== byRole("filter")) return;
      state.filter = event.target.value;
      renderDirectory();
    });
    root.addEventListener("change", (event) => {
      if (!active()) return;
      if (event.target === byRole("view")) state.view = event.target.value;
      else if (event.target === byRole("topic")) {
        state.topic = event.target.value;
        renderDetail();
      } else return;
      renderDirectory();
    });
    root.addEventListener("submit", (event) => {
      if (!active()) return;
      const form = event.target;
      event.preventDefault();
      if (form === byRole("search-form")) search();
      else if (form.dataset.libraryForm === "page") changePage(form.elements.page.value);
    });
    root.addEventListener("click", (event) => {
      if (!active()) return;
      const control = event.target.closest("[data-library-action]");
      if (!control) return;
      const { libraryAction: action, doc, page, item, query } = control.dataset;
      switch (action) {
        case "locate":
          open(doc, page);
          byRole("detail").querySelector("h2")?.focus();
          break;
        case "previous-page":
          changePage(state.page - 1, action);
          break;
        case "next-page":
          changePage(state.page + 1, action);
          break;
        case "sentence":
          ctx.go(item, "evidence");
          break;
        case "search-doc":
          focusSearch();
          break;
        case "anchor":
          focusSearch(query);
          break;
        case "copy-page":
          copyPage();
          break;
      }
    });
    renderDirectory();
    renderDetail();
  }

  function open(docId = "", page = 0) {
    if (ctx.screen !== "library") return;
    render();
    if (!active()) return;
    const doc = docs.get(docId);
    if (D.hasCorpus && state.doc !== docId && byRole("search-form").elements.doc.value) clearSearch();
    state.doc = doc ? docId : "";
    state.page = doc ? validPage(doc, page) : 0;
    const entry = doc && directory.find((row) => row.doc.id === docId);
    if (entry && !matches(entry)) {
      if (state.view === "citation" && doc.kind !== "citation") state.view = "all";
      if (state.topic && !entry.tags.has(state.topic)) state.topic = "";
      if (!matches(entry)) state.filter = "";
      byRole("view").value = state.view;
      if (byRole("topic")) byRole("topic").value = state.topic;
      byRole("filter").value = state.filter;
    }
    if (D.hasCorpus) searchOptions();
    renderDirectory();
    renderDetail();
  }

  return { render, open };
}

