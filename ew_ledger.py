"""Render the review manifest as a bilingual Markdown evidence ledger."""

from argparse import ArgumentParser
from collections import defaultdict
from itertools import groupby
from pathlib import Path
import re
from urllib.parse import quote, urlsplit, urlunsplit


_VIA = {
    'cite': '本句显引',
    'paragraph': '同段线索',
    'previous': '旧版线索',
    'guide': '整理线索',
}
_SOURCE_FIELDS = ('doc', 'label', 'note', 'anchor', 'link', 'origin')


def _md(value):
    return re.sub(r'([\\\x60*_\[\]<>~|#])', r'\\\1', value)


def _link(label, url):
    address = quote(url, safe=":/?#[]@!$&'*+,;=%-._~")
    return f'[{_md(label)}]({address})'



def _page_url(url, page):
    return f'{url}#page={page}' if page else url


def _data_key(source):
    return (*(source.get(field, '') for field in _SOURCE_FIELDS),
            tuple(dict.fromkeys(source.get('pages', ()))))


def _signature(entry):
    return frozenset(_data_key(source) for source in entry.get('sources', ()))


def _chapter_title(tag, entries):
    section = next((entry['section'] for entry in entries if entry.get('section')), '')
    return f'{tag} · {section}' if section else tag


class _Ledger:
    def __init__(self, project, *, share, base):
        self.data = project.data
        self.paths = {} if share else project.paths
        self.docs = {doc['id']: doc for doc in self.data.get('documents', ())}
        self.share = share
        self.base = '' if share else base.rstrip('/')
        self.reader = self.base
        self.title = ' '.join(
            part for part in (self.data['name'], self.data.get('version')) if part
        )
        self.entries = self.data['items']
        self.chapters = {}
        for entry in self.entries:
            self.chapters.setdefault(entry['tag'], []).append(entry)

    def _pdf(self, doc_id, page=0):
        if doc_id not in self.paths:
            return ''
        if self.base:
            url = f'{self.base}/pdf/{quote(doc_id, safe="")}'
        else:
            url = self.paths[doc_id].as_uri()
        return _page_url(url, page)

    def _manuscript(self, entry):
        page = entry.get('page', 0)
        doc_id = self.data.get('doc', '')
        label = f'稿件第 {page} 页' if page else '稿件 PDF'
        if not self.share:
            if self.docs.get(doc_id, {}).get('format') == 'pdf':
                url = self._pdf(doc_id, page)
                if url:
                    return _link(label, url)
            if url := entry.get('link'):
                return _link(label if page else '稿件', url)
        return label if page else ''

    def _entry(self, entry, title='', *, audit=False):
        entry_id = entry['id']
        heading = f'**{_md(entry_id)}**'
        if title:
            heading = f'**{title} · {_md(entry_id)}**'
        fields = [heading]
        if manuscript := self._manuscript(entry):
            fields.append(manuscript)
        if audit and self.reader:
            url = f'{self.reader}/#s={quote(entry_id, safe="")}&tab=evidence'
            fields.append(_link('打开审阅', url))
        lines = [' · '.join(fields), '']
        for lane in ('en', 'zh'):
            if content := entry.get(lane):
                lines.extend((_md(content), ''))
        return lines

    @staticmethod
    def _public_links(source, doc, pages):
        result = []
        urls = dict.fromkeys((
            source.get('link'), source.get('origin') or doc.get('origin'),
        ))
        for url in filter(None, urls):
            parts = urlsplit(url)
            path = parts.path.lower()
            direct_pdf = (path.endswith(('.pdf', '/pdf')) or '/pdf/' in path
                          or parts.fragment.startswith('page='))
            if pages and direct_pdf and doc.get('format') != 'text':
                head = urlunsplit(parts._replace(fragment=''))
                links = '、'.join(_link(str(page), _page_url(head, page)) for page in pages)
                result.append(f'公开 PDF 第 {links} 页')
            else:
                label = '公开 PDF' if direct_pdf else '公开来源'
                result.append(_link(label, url))
        return list(dict.fromkeys(result))

    def _source(self, source, uses, entry_ids):
        doc_id = source.get('doc', '')
        doc = self.docs.get(doc_id, {})
        title = doc.get('title') or doc_id or '来源'
        if doc.get('short'):
            title = doc['short'] if doc_id in self.named else doc['short'] + ' · ' + title
            self.named.add(doc_id)
        node = f'**{_md(title)}**'
        if doc_id and doc_id != title:
            node += f'（{_md(doc_id)}）'
        fields = [node]
        if label := source.get('label'):
            fields.append(_md(label))

        pages = tuple(dict.fromkeys(source.get('pages', ())))
        text = doc.get('format') == 'text'
        if pages:
            numbers = '、'.join(map(str, pages))
            fields.append(f'网页第 {numbers} 段' if text else f'PDF 第 {numbers} 页')
        if note := source.get('note'):
            fields.append(_md(note))
        if anchor := source.get('anchor'):
            fields.append(f'检索词「{_md(anchor)}」')

        vias = []
        for via, phrase in _VIA.items():
            if ids := uses.get(via):
                if len(uses) > 1 or ids != entry_ids.keys():
                    phrase += ' ' + '、'.join(_md(entry_id) for entry_id in entry_ids if entry_id in ids)
                vias.append(phrase)
        fields.append('，'.join(vias))

        if not self.share and not text:
            if url := self._pdf(doc_id):
                if pages:
                    links = '、'.join(_link(str(page), _page_url(url, page)) for page in pages)
                    fields.append(f'本机 PDF 第 {links} 页')
                else:
                    fields.append(_link('本机 PDF', url))
        fields.extend(self._public_links(source, doc, pages))
        return '- ' + ' · '.join(fields)

    def _sources(self, entries):
        order = {}
        all_uses = defaultdict(lambda: defaultdict(set))
        entry_ids = {entry['id']: None for entry in entries}
        for entry in entries:
            for source in entry.get('sources', ()):
                key = _data_key(source)
                order.setdefault(key, source)
                via = source.get('via', 'guide')
                all_uses[key][via].add(entry['id'])
        if not order:
            return []
        return ['**文献定位**', '',
                *(self._source(source, all_uses[key], entry_ids) for key, source in order.items()), '']

    def _chapter(self, tag, entries):
        output = [f'## {_md(_chapter_title(tag, entries))}', '']
        for signature, grouped in groupby(entries, key=_signature):
            run = list(grouped)
            if signature and len(run) > 1:
                first, last = (_md(run[index]['id']) for index in (0, -1))
                output.extend((f'### {first}–{last}', ''))
            for entry in run:
                output.extend(self._entry(entry, audit=bool(signature)))
            if signature:
                output.extend(self._sources(run))
        return output

    def render(self, *, tag='', item='', group=''):
        self.named = set()
        if sum(bool(value) for value in (tag, item, group)) > 1:
            raise ValueError('请选择单条、单段或单章')
        label = f'证据台账 · {_md(item)}' if item else '证据台账'
        if group:
            label += f' · 段落 {_md(group)}'
        output = [
            f'# {_md(self.title)} · {label}', '',
            '> 页码按所列 PDF 文件计，网页段号对应本地抽取。列出文献仅供核查，未预判支持程度。', '',
        ]
        if item:
            position = next((i for i, entry in enumerate(self.entries) if entry['id'] == item), None)
            if position is None:
                raise ValueError(f'找不到条目 {item}')
            if position:
                output.extend(self._entry(self.entries[position - 1], '上文'))
            selected = self.entries[position]
            output.extend(self._entry(selected, '本句', audit=True))
            output.extend(self._sources([selected]))
            if position + 1 < len(self.entries):
                output.extend(self._entry(self.entries[position + 1], '下文'))
        elif group:
            entries = [entry for entry in self.entries if entry['group'] == group]
            if not entries:
                raise ValueError(f'找不到段落 {group}')
            output.extend(self._chapter(entries[0]['tag'], entries))
        elif tag:
            if tag not in self.chapters:
                raise ValueError(f'找不到章 {tag}')
            output.extend(self._chapter(tag, self.chapters[tag]))
        elif self.chapters:
            for chapter_tag, entries in self.chapters.items():
                output.extend(self._chapter(chapter_tag, entries))
        else:
            output.append('稿件暂无条目。')
        return '\n'.join(output).rstrip() + '\n'

    def lookup(self, chapters):
        """Consecutive identical pointers share a row. Keep URLs out of the reading flow."""
        urls = {}

        def link(text, url):
            if not url:
                return _md(text)
            name = urls.setdefault(url, f'loc-{len(urls) + 1}')
            return f'[{_md(text)}][{name}]'

        lines = [f'# {_md(self.title)} · 原文速查', '',
                 '点击稿件编号回到中英原句。点击页码打开相应版本的整页，有多页时先看第一处。',
                 '检索词用来找原文，核对要点由审查工具整理。是否支持稿件中的判断仍需读原文。', '']
        if self.base:
            lines.extend(['本机页码需启动审阅台。原站链接可以单独打开。', ''])
        for tag, entries in self.chapters.items():
            if not any(entry.get('sources') for entry in entries):
                continue
            lines += ['## ' + _md(_chapter_title(tag, entries)), '',
                      '| 稿件位置 | 工作及版本 | 位置与核对要点 | 本机 | 原站 |',
                      '|---|---|---|---|---|']
            for signature, rows in groupby(entries, key=_signature):
                if not signature:
                    continue
                rows = list(rows)
                first, last = rows[0]['id'], rows[-1]['id']
                name = first if first == last else f'{first}–{last}'
                target = link(name, chapters[tag] + '#ew-' + first.lower())
                for source in rows[0]['sources']:
                    doc_id = source.get('doc', '')
                    doc = self.docs.get(doc_id, {})
                    title = doc.get('short') or doc.get('title') or doc_id or '来源'
                    local = self._pdf(doc_id) if doc.get('format') == 'pdf' else ''
                    site = source.get('origin') or source.get('link') or doc.get('origin', '')
                    pages = source.get('pages', [])
                    section = _md(source.get('label', ''))
                    cue = _md(source.get('note', ''))
                    search = _md(source.get('anchor', ''))
                    ref = ' · '.join(filter(None, (section, cue, '查「' + search + '」' if search else '')))

                    def pages_at(url, physical):
                        if not url:
                            return '—'
                        if physical and pages:
                            return '、'.join(link(f'p.{n}', _page_url(url.split('#')[0], n)) for n in pages)
                        return link('原文', url)

                    is_pdf = doc.get('format') == 'pdf' and bool(re.search(
                        r'(?:\.pdf$|/pdf(?:/|$))', urlsplit(site).path, re.I))
                    cells = [target, _md(title), ref, pages_at(local, True), pages_at(site, is_pdf)]
                    lines.append('| ' + ' | '.join(' '.join(c.splitlines()) for c in cells) + ' |')
            lines.append('')
        for url, name in urls.items():
            # Some readers disable file: URIs. Keep the other links independent.
            lines.extend([f'[{name}]: <{quote(url, safe=":/?#[]@!$&+,;=%-._~")}>', ''])
        return '\n'.join(lines) + '\n'


def render(project, *, tag='', item='', group='', share=False, base='') -> str:
    """Export the manuscript, a chapter, a paragraph, or an item with neighbors."""
    return _Ledger(project, share=share, base=base).render(tag=tag, item=item, group=group)


def write_book(project, output: Path, *, base='') -> Path:
    """Write an index, a complete ledger, and standalone chapter ledgers."""
    ledger = _Ledger(project, share=False, base=base)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise FileExistsError(f'台账目录已有文件，请选择空目录：{output}')

    def write(filename, content):
        with (output / filename).open('x', encoding='utf-8', newline='\n') as file:
            file.write(content)

    chapter_links, chapters = [], {}
    for number, (tag, entries) in enumerate(ledger.chapters.items(), 1):
        filename = f'chapter-{number:02d}-{tag}.md'
        title = _chapter_title(tag, entries)
        chapters[tag] = filename
        with_sources = sum(bool(entry.get('sources')) for entry in entries)
        chapter_links.append(f'| {_link(title, filename)} | {len(entries)} | {with_sources} |')
        text = ledger.render(tag=tag)
        # Stable anchors for the fast lookup. Never infer section names from sentence IDs.
        anchors = {f"**{_md(e['id'])}**": e['id'].lower() for e in entries}
        lines = []
        for line in text.splitlines():
            key = line.partition(' · ')[0]
            if key in anchors:
                lines += [f'<a id="ew-{anchors[key]}"></a>', '']
            lines.append(line)
        write(filename, '\n'.join(lines) + '\n')
    write('quick.md', ledger.lookup(chapters))
    write('all.md', ledger.render())
    write('public-links.md', render(project, share=True))
    index = [
        f'# {_md(ledger.title)} · 证据台账目录', '',
        '查表图可直接用[原文速查](quick.md)。逐句读稿可打开[完整双语台账](all.md)或选择下方章节。', '',
        *([_link('进入本机审阅台', ledger.reader + '/') + '，可以对照旧稿、批注或改写。本机页码需启动审阅台，原站链接可单独打开。', ''] if ledger.reader else []),
        '[仅含公开文献链接的台账](public-links.md)保留稿件内容，去掉了本机路径和作者记录。', '',
        '页码随版本列出。正文中的引用、供核查的其他线索和作者的判断分开记录。', '',
        '| 章节 | 稿件条目 | 附定位的条目 |', '|---|---:|---:|', *chapter_links, '',
    ]
    write('index.md', '\n'.join(index))
    return output / 'index.md'


def main():
    from ew_project import Project

    parser = ArgumentParser(description='生成 Markdown 证据台账')
    parser.add_argument('manifest', type=Path, help='稿件配置 JSON')
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument('--tag', default='', help='输出一章')
    selection.add_argument('--item', default='', help='输出一条及其紧邻上下文')
    selection.add_argument('--group', default='', help='输出一段')
    selection.add_argument('--book', type=Path, help='写入目录、全文和分章台账')
    parser.add_argument('--share', action='store_true', help='单份输出仅附公开文献链接')
    parser.add_argument('--base', default='', help='本机作者审阅台地址')
    args = parser.parse_args()
    if args.share and args.book:
        parser.error('--share 适用于单份 Markdown 输出')
    try:
        project = Project(args.manifest)
        if args.book:
            print(write_book(project, args.book, base=args.base))
        else:
            print(render(project, tag=args.tag, item=args.item, group=args.group,
                         share=args.share, base=args.base), end='')
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()

