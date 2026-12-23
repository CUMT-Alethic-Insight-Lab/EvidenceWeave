"""Read a private EvidenceWeave manifest and build the public project data."""

from dataclasses import dataclass
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
from urllib.parse import unquote, urlsplit


ID_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,95}\Z')
HASH_RE = re.compile(r'[A-Fa-f0-9]{64}\Z')
DRIVE_RE = re.compile(r'^[A-Za-z]:/')
DEVICE_RE = re.compile(r'(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³])\Z', re.I)
DOMAIN_LABEL = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z')
DOCUMENT_KINDS = {'manuscript', 'previous', 'citation', 'attachment', 'candidate', 'legacy'}
ITEM_KINDS = {'text', 'section', 'sub', 'par', 'table', 'caption'}


def _object(value, field):
    if not isinstance(value, dict):
        raise ValueError(f'{field} must be an object')
    return value


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON field')
        result[key] = value
    return result


def _constant(_value):
    raise ValueError('Non-finite JSON number')


def _array(value, field):
    if not isinstance(value, list):
        raise ValueError(f'{field} must be an array')
    return value


def _string(value, field):
    if not isinstance(value, str):
        raise ValueError(f'{field} must be a string')
    try:
        value.encode('utf-8')
    except UnicodeError:
        raise ValueError(f'{field} is not valid Unicode') from None
    return value


def _id(value, field, *, optional=False):
    value = _string(value, field)
    if not (optional and value == '') and not ID_RE.fullmatch(value):
        raise ValueError(f'{field} is not a valid ID')
    return value


def _choice(value, allowed, field):
    if _string(value, field) not in allowed:
        raise ValueError(f'{field} has an invalid value')
    return value


def _page(value, field, *, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(f'{field} must be an integer ≥ {minimum}')
    return value


def _link(value):
    if not isinstance(value, str) or not value:
        return ''
    if any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in value) or '\\' in value:
        return ''
    try:
        parts = urlsplit(value)
        if parts.scheme != 'https' or parts.username is not None or not parts.hostname:
            return ''
        if parts.port == 0:
            return ''
        host = parts.hostname.rstrip('.').encode('idna').decode('ascii').lower()
    except (ValueError, UnicodeError):
        return ''
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        labels = host.split('.')
        if (len(labels) < 2 or len(host) > 253 or not labels[-1][0:1].isalpha()
                or not all(DOMAIN_LABEL.fullmatch(label) for label in labels)
                or labels[-1] in {'localhost', 'local', 'internal', 'lan', 'home', 'test', 'invalid', 'example'}):
            return ''
    else:
        if not address.is_global or address.is_multicast:
            return ''
    return value


def _local_spelling(normalized):
    drive = DRIVE_RE.match(normalized)
    tail = normalized[drive.end():] if drive else normalized
    return not (not normalized or normalized.startswith('//') or (drive and os.name != 'nt')
                or (os.name == 'nt' and normalized.startswith('/'))
                or any(char in '<>:"|?*' or ord(char) < 32 or ord(char) == 127 for char in tail)
                or any((part.endswith((' ', '.')) and part not in {'.', '..'})
                       or DEVICE_RE.fullmatch(part.partition('.')[0].rstrip()) for part in tail.split('/')))


def _local_path(value, base, field, suffixes=()):
    normalized = _string(value, field).replace('\\', '/')
    if not _local_spelling(normalized):
        raise ValueError(f'{field} must be a local filesystem path')
    try:
        path = Path(normalized)
        resolved = (base / path).resolve()
    except (OSError, RuntimeError, ValueError):
        raise ValueError(f'{field} cannot be resolved') from None
    if not _local_spelling(resolved.as_posix()):
        raise ValueError(f'{field} must resolve to a local filesystem path')
    if suffixes and (path.suffix.lower() not in suffixes or resolved.suffix.lower() not in suffixes):
        raise ValueError(f'{field} has an unsupported file type')
    return resolved


def _legacy_pdf(value, base):
    if not isinstance(value, str) or not value.lower().startswith('file:'):
        return None
    if any(ord(char) < 32 or ord(char) == 127 for char in value) or '\\' in value:
        return None
    try:
        link = urlsplit(value)
        if link.netloc or link.query or not link.path.startswith('/'):
            return None
        filename = unquote(link.path, errors='strict')
        if DRIVE_RE.match(filename[1:]):
            filename = filename[1:]
        path = _local_path(filename, base, 'Legacy link', {'.pdf'})
        if not path.is_file():
            return None
    except (OSError, ValueError):
        return None
    location = re.fullmatch(r'page=([1-9][0-9]{0,9})', link.fragment)
    return path, int(location[1]) if location else 0


def _signature(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _digest(file, *, pdf=False):
    before = os.fstat(file.fileno())
    if not stat.S_ISREG(before.st_mode):
        raise ValueError('Expected a regular file')
    if pdf and file.read(5) != b'%PDF-':
        raise ValueError('PDF header is invalid')
    file.seek(0)
    digest = hashlib.file_digest(file, 'sha256').hexdigest()
    if _signature(before) != _signature(os.fstat(file.fileno())):
        raise ValueError('File changed during verification')
    file.seek(0)
    return digest, _signature(before)


def _file_digest(path, field, *, pdf=False):
    try:
        if not path.is_file():
            raise ValueError('File is missing')
        with path.open('rb') as file:
            return _digest(file, pdf=pdf)
    except (OSError, ValueError):
        raise ValueError(f'{field} is missing, unreadable, or has an invalid file format') from None


@dataclass(frozen=True)
class _File:
    path: Path
    sha256: str
    signature: tuple
    declared: bool


class Project:
    """Normalized public project data with private paths held separately."""

    def __init__(self, path: Path):
        try:
            path = _local_path(str(path), Path.cwd(), 'Project manifest')
            manifest = json.loads(path.read_text(encoding='utf-8-sig'),
                                  object_pairs_hook=_unique_object, parse_constant=_constant)
        except (OSError, ValueError, RecursionError):
            raise ValueError('Could not read a valid project manifest') from None
        manifest = _object(manifest, 'Project')
        self._root = path.parent
        self.state = self._root / 'state'
        self.paths: dict[str, Path] = {}
        self.files: dict[str, Path] = {}
        self._pdfs: dict[str, _File] = {}
        digests = {}
        documents = {}
        for index, raw in enumerate(_array(manifest.get('documents', []), 'documents'), 1):
            field = f'documents[{index}]'
            raw = _object(raw, field)
            doc_id = _id(raw.get('id'), field + '.id')
            if doc_id in documents:
                raise ValueError(f'{field}.id is duplicated')
            filename = _local_path(raw.get('path'), self._root, field + '.path', {'.pdf', '.html', '.htm'})
            self._add_document(documents, digests, doc_id, filename, raw, field)

        name = _string(manifest.get('name'), 'name')
        if not name.strip():
            raise ValueError('name must not be empty')
        doc = self._document_id(manifest, 'doc', documents)
        previous_doc = self._document_id(manifest, 'previousDoc', documents)
        previous_items = self._previous_items(manifest)
        items, legacy_links = self._items(manifest, documents, previous_items)
        if not items:
            raise ValueError("A review must include at least one item")
        if legacy_links:
            doc = self._register_legacy(documents, digests, legacy_links, name)
        self._check_positions(documents, doc, items, previous_doc, previous_items)

        corpus = manifest.get('corpus')
        self.corpus = _local_path(corpus, self._root, 'corpus', {'.jsonl'}) if corpus not in (None, '') else None
        corpus_hash = _file_digest(self.corpus, 'corpus')[0] if self.corpus else ''
        self.semantic = self._semantic(manifest.get('semantic'))
        self.scopes = {
            's': {item['id'] for item in items},
            'e': {source['id'] for item in items for source in item['sources']},
            'p': {item['group'] for item in items},
        }
        self.data = {
            'name': name,
            **{key: _string(manifest.get(key, ''), key)
               for key in ('title', 'version', 'previousName', 'legacyEdition')},
            'doc': doc,
            'previousDoc': previous_doc,
            'documents': list(documents.values()),
            'items': items,
            'previousItems': previous_items,
        }
        identity = {'schema': 'ew-project-v1', 'data': self.data, 'corpus': corpus_hash}
        encoded = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
        self.dataset = hashlib.sha256(encoded).hexdigest()
        self.data.update(dataset=self.dataset, hasCorpus=self.corpus is not None,
                         hasSemantic=self.corpus is not None and self.semantic is not None)

    def _add_document(self, documents, digests, doc_id, path, raw, field):
        pdf = path.suffix.lower() == '.pdf'
        expected = _string(raw.get('sha256', ''), field + '.sha256')
        if expected and not HASH_RE.fullmatch(expected):
            raise ValueError(f'{field}.sha256 is not a SHA-256 digest')
        title = _string(raw.get('title', doc_id), field + '.title')
        kind = _choice(raw.get('kind', 'citation'), DOCUMENT_KINDS, field + '.kind')
        pages = _page(raw.get('pages', 0), field + '.pages')
        if path not in digests:
            digests[path] = _file_digest(path, field + '.path', pdf=pdf)
        sha256, signature = digests[path]
        if expected and expected.lower() != sha256:
            raise ValueError(f'{field}.sha256 does not match the file contents')
        self.paths[doc_id] = path
        if pdf:
            self.files[doc_id] = path
            self._pdfs[doc_id] = _File(path, sha256, signature, bool(expected))
        documents[doc_id] = {
            'id': doc_id, 'title': title, 'origin': _link(raw.get('origin')), 'kind': kind,
            'short': _string(raw.get('short', ''), field + '.short'),
            'pages': pages, 'sha256': sha256, 'format': 'pdf' if pdf else 'text',
        }

    @staticmethod
    def _check_positions(documents, doc, items, previous_doc, previous_items):
        def page(key, number):
            total = documents[key]['pages'] if key else 0
            if total and number > total:
                raise ValueError(f'{key}: page {number} exceeds {total}')

        old = {row['id']: row for row in previous_items}
        for row in previous_items:
            page(previous_doc, row['page'])
        for row in items:
            if not row['en'].strip() and not row['zh'].strip():
                raise ValueError(f"{row['id']}: empty text")
            page(doc, row['page'])
            if row['match'] == 'same':
                prior = old.get(row['oldId'])
                if not prior or not row['en'] or prior['en'] != row['en']:
                    raise ValueError(f"{row['id']}: old text does not match")
            for source in row['sources']:
                for n in source['pages']:
                    page(source['doc'], n)

    @staticmethod
    def _document_id(raw, key, documents, field=''):
        value = _id(raw.get(key, ''), field + key, optional=True)
        if value and value not in documents:
            raise ValueError(f'{field}{key} refers to an unregistered document')
        return value

    @staticmethod
    def _previous_items(manifest):
        items = []
        seen = set()
        for index, raw in enumerate(_array(manifest.get('previousItems', []), 'previousItems'), 1):
            field = f'previousItems[{index}]'
            raw = _object(raw, field)
            item_id = _id(raw.get('id'), field + '.id')
            if item_id in seen:
                raise ValueError(f'{field}.id is duplicated')
            seen.add(item_id)
            items.append({
                'id': item_id, 'tag': _id(raw.get('tag', '01'), field + '.tag'),
                'page': _page(raw.get('page', 0), field + '.page'),
                **{key: _string(raw.get(key, ''), field + '.' + key) for key in ('en', 'zh', 'loc')},
            })
        return items

    def _items(self, manifest, documents, previous_items):
        items = []
        seen = set()
        groups = {}
        old_ids = {item['id'] for item in previous_items}
        legacy = 'documents' not in manifest
        legacy_links = []
        for index, raw in enumerate(_array(manifest.get('items'), 'items'), 1):
            field = f'items[{index}]'
            raw = _object(raw, field)
            item_id = _id(raw.get('id'), field + '.id')
            if item_id in seen:
                raise ValueError(f'{field}.id is duplicated')
            seen.add(item_id)
            tag = _id(raw.get('tag', '01'), field + '.tag')
            group = _id(raw.get('group', item_id), field + '.group')
            if groups.setdefault(group, tag) != tag:
                raise ValueError(f'{field}.group is shared across multiple tags')
            old_id = _id(raw.get('oldId', ''), field + '.oldId', optional=True)
            if old_id and old_id not in old_ids:
                raise ValueError(f'{field}.oldId refers to an unknown previous item')
            priority = raw.get('priority', False)
            if not isinstance(priority, bool):
                raise ValueError(f'{field}.priority must be a boolean')
            item = {
                'id': item_id, 'tag': tag, 'group': group, 'oldId': old_id, 'priority': priority,
                'kind': _choice(raw.get('kind', 'text'), ITEM_KINDS, field + '.kind'),
                'match': _choice(raw.get('match', 'unpaired'), {'same', 'candidate', 'unpaired'}, field + '.match'),
                'page': _page(raw.get('page', 0), field + '.page'), 'link': _link(raw.get('link')),
                **{key: _string(raw.get(key, ''), field + '.' + key)
                   for key in ('section', 'en', 'zh', 'loc', 'hint')},
                'sources': [],
            }
            items.append(item)
            if legacy and (target := _legacy_pdf(raw.get('link'), self._root)):
                legacy_links.append((item, None, target))
            for number, value in enumerate(_array(raw.get('sources', []), field + '.sources'), 1):
                source_field = field + f'.sources[{number}]'
                value = _object(value, source_field)
                source = {
                    'id': f'{item_id}.{number}',
                    'doc': self._document_id(value, 'doc', documents, source_field + '.'),
                    'label': _string(value.get('label', ''), source_field + '.label'),
                    'pages': [_page(page, source_field + '.pages', minimum=1)
                              for page in _array(value.get('pages', []), source_field + '.pages')],
                    'via': _choice(value.get('via', 'guide'), {'cite', 'paragraph', 'previous', 'guide'},
                                   source_field + '.via'),
                    'note': _string(value.get('note', ''), source_field + '.note'),
                    'anchor': _string(value.get('anchor', ''), source_field + '.anchor'),
                    'origin': _link(value.get('origin')), 'link': _link(value.get('link')),
                }
                item['sources'].append(source)
                if legacy and (target := _legacy_pdf(value.get('link'), self._root)):
                    legacy_links.append((item, source, target))
        return items, legacy_links

    def _register_legacy(self, documents, digests, links, name):
        manuscript_paths = {path for _, source, (path, _) in links if source is None}
        manuscript = next(iter(manuscript_paths)) if len(manuscript_paths) == 1 else None
        known = {}
        for item, source, (path, page) in links:
            if path not in known:
                doc_id = f'legacy-{len(known) + 1}'
                kind = 'manuscript' if path == manuscript else 'legacy'
                title = name if path == manuscript else f'Legacy document {len(known) + 1}'
                self._add_document(documents, digests, doc_id, path, {'kind': kind, 'title': title}, doc_id)
                known[path] = doc_id
            doc_id = known[path]
            if source is None and path == manuscript:
                item['page'] = item['page'] or page
                continue
            if source is None:
                source = {
                    'id': f"{item['id']}.{len(item['sources']) + 1}", 'doc': '',
                    'label': name, 'pages': [], 'via': 'guide', 'note': '', 'anchor': '', 'origin': '', 'link': '',
                }
                item['sources'].append(source)
            source['doc'] = doc_id
            if page and not source['pages']:
                source['pages'] = [page]
        return known.get(manuscript, '')

    def _semantic(self, value):
        if value is None:
            return None
        value = _object(value, 'semantic')
        return {key: str(_local_path(value.get(key), self._root, 'semantic.' + key))
                for key in ('model', 'vectors', 'python')}

    def open_pdf(self, doc_id):
        """Open a registered PDF and require it to match the loaded dataset."""
        target = self._pdfs.get(doc_id)
        if target is None:
            raise ValueError('PDF is not registered')
        file = None
        try:
            if target.path.resolve() != target.path or not target.path.is_file():
                raise ValueError('Registered PDF changed')
            file = target.path.open('rb')
            signature = _signature(os.fstat(file.fileno()))
            if target.declared or signature != target.signature:
                if _digest(file, pdf=True)[0] != target.sha256:
                    raise ValueError('Registered PDF contents changed')
            return file
        except (OSError, RuntimeError, ValueError):
            if file is not None:
                file.close()
            raise ValueError('Registered PDF is unavailable or changed') from None
