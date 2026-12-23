"""Local page search and plain-text lookup for the project document catalog."""

import json
import re
import sqlite3
from threading import Lock


_POSITION = re.compile(r'(p\.|html-)([1-9][0-9]{0,8})')
_TOKEN = re.compile(
    r'(?P<number>(?<!\w)[+\-−]?(?:(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)'
    r'(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+\-−]?[0-9]+)?(?!\w|[.,][0-9])(?:[ \t]*[%％])?)'
    r'|(?P<word>[^\W_]+)'
)
_NUMBER_SYMBOLS = str.maketrans({'+': 'plus', '-': 'minus', '−': 'minus',
                                '.': 'dot', ',': '', '%': 'pct', '％': 'pct'})
_MAX_HITS = 30
_CJK = re.compile(r'[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7a3]')
_CAPTION = re.compile(r'(?<=[a-z])(?=(?:Figure|Table|Algorithm|Appendix|Section)\s+[A-Z0-9])')


def _terms(text):
    # A PDF extraction can join letters across columns ("shouldTable 2"),
    # or omit spaces around Japanese and Chinese text. Change only the index.
    if _CJK.search(text):
        text = _CJK.sub(r' \g<0> ', text)
    return [_token(m) for m in _TOKEN.finditer(_CAPTION.sub(' ', text))]


def _token(match):
    number = match.group('number')
    if number is not None:
        # FTS5 normally splits the components of decimals and percentages.
        number = ''.join(number.split()).casefold()
        unsigned = number.lstrip('+-−')
        if unsigned.startswith('.'):
            number = number[:-len(unsigned)] + '0' + unsigned
        return 'n' + number.translate(_NUMBER_SYMBOLS)
    return 'w' + match.group('word').casefold()


def _index_text(text):
    return ' '.join(_terms(text))


def _snippet(body, terms, query):
    body = ' '.join(body.split())
    direct = body.casefold().find(' '.join(query.split()).casefold())
    if direct != -1:
        start = max(0, direct - 80)
        end = start + max(280, len(query) + 160)
        return ('…' if start else '') + body[start:end] + ('…' if end < len(body) else '')
    matches = list(_TOKEN.finditer(body))
    tokens = [_token(match) for match in matches]
    target = next((i for i, token in enumerate(tokens)
                   if token == terms[0] and tokens[i:i + len(terms)] == terms), None)
    if target is None:
        for term in sorted(dict.fromkeys(terms), key=lambda term: (term[0] == 'n', len(term)), reverse=True):
            if term in tokens:
                target = tokens.index(term)
                break
    start = max(0, matches[target].start() - 80) if target is not None else 0
    if start and (space := body.find(' ', start, start + 25)) != -1:
        start = space + 1
    end = start + 280
    if end < len(body) and (space := body.rfind(' ', end - 25, end)) != -1:
        end = space
    return ('…' if start else '') + body[start:end] + ('…' if end < len(body) else '')


class Library:
    """Read each corpus once and build a private in-memory index on first search."""

    def __init__(self, project):
        self._documents = {doc['id']: doc for doc in project.data['documents']}
        self._corpus = project.corpus
        self._pages = None
        self._index = None
        self._lock = Lock()
        self._closed = False

    def _read_pages(self):
        if self._closed:
            raise ValueError('The document library is closed.')
        if self._pages is not None:
            return self._pages
        pages = {}
        if self._corpus is not None:
            try:
                with self._corpus.open(encoding='utf-8-sig') as source:
                    for line_number, line in enumerate(source, 1):
                        if not line.strip():
                            continue
                        try:
                            row = json.loads(line)
                        except (ValueError, RecursionError):
                            raise ValueError(f'Invalid corpus JSON on line {line_number}.') from None
                        self._add_page(pages, row, line_number)
            except (OSError, UnicodeError):
                raise ValueError('Could not read the local page text corpus.') from None
        self._pages = pages
        return pages

    def _add_page(self, pages, row, line_number):
        if not isinstance(row, dict) or not isinstance(row.get('docid'), str):
            raise ValueError(f'Invalid corpus document on line {line_number}.')
        doc_id = row['docid']
        doc = self._documents.get(doc_id)
        if doc is None:
            return
        position, body, title = (row.get(key) for key in ('position', 'body', 'title'))
        match = _POSITION.fullmatch(position) if isinstance(position, str) else None
        if match is None or not isinstance(body, str) or not isinstance(title, str):
            raise ValueError(f'Invalid corpus page on line {line_number}.')
        page = int(match.group(2))
        expected = 'p.' if doc['format'] == 'pdf' else 'html-'
        if expected != match.group(1) or (doc['pages'] and page > doc['pages']):
            return
        if (doc_id, page) in pages:
            raise ValueError(f'Duplicate corpus page on line {line_number}.')
        pages[doc_id, page] = (title, body)

    def _search_index(self, pages):
        if self._index is None:
            db = sqlite3.connect(':memory:', check_same_thread=False)
            try:
                db.execute('CREATE VIRTUAL TABLE page_index USING fts5('
                           'doc UNINDEXED, page UNINDEXED, title, body)')
                db.executemany(
                    'INSERT INTO page_index VALUES (?, ?, ?, ?)',
                    ((doc, page, _index_text(title), _index_text(body))
                     for (doc, page), (title, body) in pages.items()),
                )
                db.commit()
            except (sqlite3.Error, UnicodeError):
                db.close()
                raise ValueError('Could not initialize the local keyword index. SQLite FTS5 is required.') from None
            self._index = db
        return self._index

    def search(self, q, doc='', mode='keyword'):
        if not isinstance(q, str) or len(q) > 512:
            raise ValueError('Search queries can contain up to 512 characters.')
        if not isinstance(doc, str) or (doc and doc not in self._documents):
            raise ValueError('Unknown document.')
        if mode not in ('keyword', 'hybrid'):
            raise ValueError('Unknown search mode.')
        warning = 'Semantic search is available in the CLI. Showing keyword results.' if mode == 'hybrid' else ''
        terms = _terms(q)
        if not terms:
            return {'hits': [], 'mode': 'keyword', 'warning': warning}
        if self._corpus is None:
            return {'hits': [], 'mode': 'keyword', 'warning': 'This project has no page text corpus.'}

        phrase = '"' + ' '.join(terms) + '"'
        unique_terms = list(dict.fromkeys(terms))
        quoted = [f'"{term}"' for term in unique_terms]
        expressions = [phrase]
        if len(terms) > 1 and not _CJK.search(q):
            expressions.append(' AND '.join(quoted))
        if len(quoted) > 1 and not _CJK.search(q) and all(term.startswith('w') for term in unique_terms):
            expressions.append(' OR '.join(quoted))
        statement = 'SELECT doc, page FROM page_index WHERE page_index MATCH ?'
        if doc:
            statement += ' AND doc = ?'
        statement += ' ORDER BY rank, rowid LIMIT ?'

        with self._lock:
            pages = self._read_pages()
            db = self._search_index(pages)
            rows = []
            for expression in expressions:
                params = (expression, doc, _MAX_HITS) if doc else (expression, _MAX_HITS)
                rows = db.execute(statement, params).fetchall()
                if rows:
                    break
            hits = [{'doc': d, 'page': p, 'snippet': _snippet(pages[d, p][1], terms, q)} for d, p in rows]
        return {'hits': hits, 'mode': 'keyword', 'warning': warning}

    def text(self, doc, page):
        if not isinstance(doc, str) or doc not in self._documents:
            raise ValueError('Unknown document.')
        if type(page) is int:
            number = page
        elif isinstance(page, str) and re.fullmatch(r'[0-9]{1,9}', page):
            number = int(page)
        else:
            raise ValueError('Page numbers must be positive integers.')
        if not 1 <= number <= 999_999_999:
            raise ValueError('Page numbers must be positive integers.')
        if self._corpus is None:
            raise ValueError('This project has no page text corpus.')
        with self._lock:
            entry = self._read_pages().get((doc, number))
        if entry is None:
            raise ValueError('Text for this page is unavailable.')
        return {'doc': doc, 'page': number, 'body': entry[1]}

    def close(self):
        with self._lock:
            self._closed = True
            if self._index is not None:
                self._index.close()
            self._index = None
            self._pages = None
