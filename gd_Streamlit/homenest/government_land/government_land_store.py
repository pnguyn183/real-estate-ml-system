"""Versioned government documents in the existing publication-reference SQLite DB."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from uuid import uuid4

from homenest.publication.reference_store import PublicationReferenceStore, _moment, _actor, LOCAL_TIME
from homenest.government_land.government_land_import import (DocumentMetadata, extract_for_staging, normalize_government_rows,
                                    normalized_text, street_matches, MAX_DOCUMENT_ROWS)

LEGAL_CHECK_MAX_DAYS = 30


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',', ':'))


def _digest(value):
    return sha256(_json(value).encode('utf-8')).hexdigest()


def government_snapshot(connection, moment, context=None):
    """Read under the same transaction/revision as existing market evidence."""
    exists = connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='government_land_documents'").fetchone()
    if not exists:
        return {'documents': [], 'rows': []}
    documents, rows = [], []
    day = moment.astimezone(LOCAL_TIME).date().isoformat()
    for stored in connection.execute("SELECT id,metadata,verification,sha256 FROM government_land_documents WHERE status='active' ORDER BY created_at,id"):
        metadata = json.loads(stored['metadata'])
        if metadata['effective_from'] > day or metadata.get('effective_to') and metadata['effective_to'] < day:
            continue
        if context and context.get('province_code') and context['province_code'] != metadata['province_code']:
            continue
        verification = json.loads(stored['verification'])
        checked = datetime.fromisoformat(verification['checked_at'])
        usable = verification.get('legal_status') == 'current' and checked <= moment <= checked + timedelta(days=LEGAL_CHECK_MAX_DAYS)
        document = {'id':stored['id'], 'metadata':metadata, 'sha256':stored['sha256'],
            'usable':usable, 'legal_status':verification.get('legal_status'),
            'validity_checked_at':verification['checked_at'], 'validity_source_url':verification['source_url']}
        documents.append(document)
        if not usable:
            continue
        selected = connection.execute('SELECT payload FROM government_land_rows WHERE document_id=?', (stored['id'],))
        for row in selected:
            value = json.loads(row['payload'])
            if context:
                if context.get('ward_code') and context['ward_code'] != value['ward_code']:
                    continue
                if context.get('street') and not street_matches(context['street'], value['street']):
                    continue
            rows.append({**value, 'document_id':stored['id']})
            if len(rows) > MAX_DOCUMENT_ROWS:
                return {'documents':documents, 'rows':rows[:MAX_DOCUMENT_ROWS], 'truncated':True}
    return {'documents':documents, 'rows':rows, 'truncated':False}


def validity_alerts(store=None, *, now=None, within_days=7):
    """Active documents whose legal re-check is due within `within_days` (or already lapsed).

    After LEGAL_CHECK_MAX_DAYS the review agent stops using a table, silently from the
    member's point of view, so the administrator is warned beforehand.
    """
    moment = now or datetime.now(timezone.utc)
    alerts = []
    for document in (store or GovernmentLandStore()).list_documents():
        verification = document.get('verification') or {}
        if document.get('status') != 'active' or not verification.get('checked_at'):
            continue
        expires = datetime.fromisoformat(verification['checked_at']) + timedelta(days=LEGAL_CHECK_MAX_DAYS)
        days_left = (expires - moment).total_seconds() / 86400
        if verification.get('legal_status') != 'current' or days_left <= within_days:
            alerts.append({'id': document['id'], 'document_number': document['metadata'].get('document_number', ''),
                           'expires_at': expires, 'days_left': days_left,
                           'lapsed': days_left <= 0 or verification.get('legal_status') != 'current'})
    return sorted(alerts, key=lambda item: item['days_left'])


class GovernmentLandStore:
    def __init__(self, path=None):
        self.references = PublicationReferenceStore(path)
        self.path = self.references.path
        with self.references._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            connection.execute('CREATE TABLE IF NOT EXISTS government_land_schema (id INTEGER PRIMARY KEY CHECK(id=1),version INTEGER NOT NULL)')
            connection.execute('INSERT OR IGNORE INTO government_land_schema VALUES(1,1)')
            if connection.execute('SELECT version FROM government_land_schema WHERE id=1').fetchone()[0] != 1:
                raise ValueError('Phiên bản kho tài liệu Nhà nước chưa được hỗ trợ.')
            connection.execute('''CREATE TABLE IF NOT EXISTS government_land_documents (
                id TEXT PRIMARY KEY, metadata TEXT NOT NULL, filename TEXT NOT NULL,
                sha256 TEXT NOT NULL, source_blob BLOB NOT NULL, extraction TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'staged', verification TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL, created_by TEXT NOT NULL, updated_at TEXT NOT NULL,
                checksum TEXT NOT NULL)''')
            connection.execute('''CREATE TABLE IF NOT EXISTS government_land_rows (
                document_id TEXT NOT NULL, ordinal INTEGER NOT NULL, payload TEXT NOT NULL,
                PRIMARY KEY(document_id,ordinal))''')

    def stage(self, content, filename, metadata, *, actor, now=None):
        moment, actor = _moment(now), _actor(actor)
        metadata = DocumentMetadata.model_validate(metadata)
        extraction = extract_for_staging(content, filename, metadata)
        identifier, stamp = str(uuid4()), moment.isoformat()
        payload = metadata.model_dump(mode='json')
        digest = sha256(content).hexdigest()
        checksum = _digest([payload, digest, extraction['rows']])
        with self.references._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            connection.execute('INSERT INTO government_land_documents VALUES(?,?,?,?,?,?,\'staged\',\'{}\',?,?,?,?)',
                (identifier, _json(payload), str(filename)[:200], digest, content, _json(extraction), stamp, actor, stamp, checksum))
            self._replace_rows(connection, identifier, extraction['rows'])
            self.references._audit(connection, actor, 'stage_government_document', moment,
                {'document_id':identifier, 'sha256':digest, 'row_count':len(extraction['rows'])})
        return self.get(identifier)

    @staticmethod
    def _replace_rows(connection, identifier, rows):
        connection.execute('DELETE FROM government_land_rows WHERE document_id=?', (identifier,))
        connection.executemany('INSERT INTO government_land_rows VALUES(?,?,?)',
            [(identifier,index,_json(row)) for index,row in enumerate(rows,1)])

    @staticmethod
    def _get(connection, identifier):
        stored = connection.execute('SELECT id,metadata,filename,sha256,extraction,status,verification,created_at,created_by,updated_at,checksum FROM government_land_documents WHERE id=?', (str(identifier),)).fetchone()
        if stored is None:
            raise ValueError('Không tìm thấy phiên bản tài liệu.')
        return stored

    def get(self, identifier, *, include_extraction=True):
        with self.references._connection() as connection:
            row = self._get(connection, identifier)
            result = {key:row[key] for key in ('id','filename','sha256','status','created_at','updated_at','checksum')}
            result.update(metadata=json.loads(row['metadata']), verification=json.loads(row['verification']))
            if include_extraction:
                result['extraction'] = json.loads(row['extraction'])
            return result

    def list_documents(self):
        with self.references._connection() as connection:
            identifiers = [row[0] for row in connection.execute('SELECT id FROM government_land_documents ORDER BY created_at DESC LIMIT 100')]
        return [self.get(identifier, include_extraction=False) for identifier in identifiers]

    def source_bytes(self, identifier):
        with self.references._connection() as connection:
            row = connection.execute('SELECT source_blob,filename FROM government_land_documents WHERE id=?', (str(identifier),)).fetchone()
            if row is None:
                raise ValueError('Không tìm thấy phiên bản tài liệu.')
            return row['source_blob'], row['filename']

    def replace_staged_rows(self, identifier, rows, *, expected_checksum, actor, now=None):
        actor, moment = _actor(actor), _moment(now)
        with self.references._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            stored = self._get(connection, identifier)
            if stored['status'] != 'staged' or stored['checksum'] != expected_checksum:
                raise ValueError('Tài liệu đã thay đổi hoặc đang sử dụng; tạo phiên bản mới thay vì ghi đè.')
            metadata = DocumentMetadata.model_validate_json(stored['metadata'])
            canonical = normalize_government_rows(rows, metadata)
            extraction = json.loads(stored['extraction'])
            extraction.update(rows=canonical, row_count=len(canonical), extraction_status='ready_for_review' if canonical else 'needs_mapping', issues=[])
            checksum = _digest([json.loads(stored['metadata']),stored['sha256'],canonical])
            self._replace_rows(connection, identifier, canonical)
            connection.execute('UPDATE government_land_documents SET extraction=?,checksum=?,updated_at=? WHERE id=?',
                (_json(extraction),checksum,moment.isoformat(),str(identifier)))
            self.references._audit(connection,actor,'map_government_rows',moment,{'document_id':str(identifier),'row_count':len(canonical)})
        return self.get(identifier)

    def activate(self, identifier, *, actor, expected_checksum, expected_revision, confirmations,
                 validity_source_url, validity_note, legal_status='current', replace_ids=(), now=None):
        from homenest.publication.reference_store import verified_source_url
        actor, moment = _actor(actor), _moment(now)
        required = {'document_verified','rows_verified','rules_verified','administrative_mapping_verified','validity_verified'}
        if not isinstance(confirmations,dict) or set(confirmations) != required or not all(value is True for value in confirmations.values()):
            raise ValueError('Cần xác nhận tài liệu, từng dòng giá, quy tắc, ánh xạ địa giới và hiệu lực trước khi dùng.')
        if legal_status != 'current' or not isinstance(validity_note,str) or not 10 <= len(validity_note.strip()) <= 2000:
            raise ValueError('Cần nguồn và ghi chú kiểm tra hiệu lực hiện tại; văn bản sửa đổi/hết hiệu lực chưa được dùng.')
        url = verified_source_url(validity_source_url,government=True)
        if type(expected_revision) is not int or len(replace_ids)>20:
            raise ValueError('Phiên bản kho nguồn không hợp lệ.')
        with self.references._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            revision = connection.execute('SELECT revision FROM publication_reference_meta WHERE id=1').fetchone()[0]
            stored = self._get(connection,identifier)
            if revision != expected_revision or stored['checksum'] != expected_checksum or stored['status'] != 'staged':
                raise ValueError('Kho nguồn hoặc tài liệu đã thay đổi; tải lại trước khi kích hoạt.')
            metadata = json.loads(stored['metadata'])
            day = moment.astimezone(LOCAL_TIME).date().isoformat()
            if replace_ids and metadata['effective_from'] > day:
                raise ValueError('Chưa đến ngày hiệu lực; không thay thế bảng đang dùng bằng bảng tương lai.')
            count = connection.execute('SELECT count(*) FROM government_land_rows WHERE document_id=?',(str(identifier),)).fetchone()[0]
            if count == 0 or metadata.get('effective_to') and metadata['effective_to'] < moment.astimezone(LOCAL_TIME).date().isoformat():
                raise ValueError('Không kích hoạt bảng không có dòng giá hoặc đã hết hiệu lực.')
            for previous_id in replace_ids:
                previous = self._get(connection,previous_id)
                previous_meta = json.loads(previous['metadata'])
                if previous['status'] != 'active' or previous_meta['province_code'] != metadata['province_code']:
                    raise ValueError('Chỉ thay thế phiên bản đang dùng thuộc cùng địa phương, theo lựa chọn rõ ràng của Admin.')
                connection.execute("UPDATE government_land_documents SET status='superseded',updated_at=? WHERE id=?",
                    (moment.isoformat(),str(previous_id)))
            verification = {'legal_status':'current','checked_at':moment.isoformat(),'source_url':url,
                'note':validity_note.strip(),'verified_by':actor,'confirmations':confirmations}
            connection.execute("UPDATE government_land_documents SET status='active',verification=?,updated_at=? WHERE id=?",
                (_json(verification),moment.isoformat(),str(identifier)))
            connection.execute('UPDATE publication_reference_meta SET revision=revision+1 WHERE id=1')
            self.references._audit(connection,actor,'activate_government_document',moment,
                {'document_id':str(identifier),'replaces':list(map(str,replace_ids)),'verification':verification})
        return self.get(identifier,include_extraction=False)

    def review_validity(self, identifier, *, actor, expected_revision, legal_status, source_url, note, now=None):
        from homenest.publication.reference_store import verified_source_url
        actor, moment = _actor(actor), _moment(now)
        if legal_status not in {'current','amended','repealed','unknown'} or not isinstance(note,str) or not 10 <= len(note.strip()) <= 2000:
            raise ValueError('Trạng thái hiệu lực hoặc ghi chú kiểm tra chưa hợp lệ.')
        source_url = verified_source_url(source_url,government=True)
        with self.references._connection() as connection:
            connection.execute('BEGIN IMMEDIATE')
            if connection.execute('SELECT revision FROM publication_reference_meta WHERE id=1').fetchone()[0] != expected_revision:
                raise ValueError('Kho nguồn vừa thay đổi; tải lại trước khi xác nhận hiệu lực.')
            stored=self._get(connection,identifier)
            if stored['status'] != 'active':
                raise ValueError('Chỉ cập nhật kiểm tra hiệu lực cho phiên bản đang dùng.')
            verification=json.loads(stored['verification'])
            previous=dict(verification)
            verification.update(legal_status=legal_status,checked_at=moment.isoformat(),source_url=source_url,note=note.strip(),verified_by=actor)
            connection.execute('UPDATE government_land_documents SET verification=?,updated_at=? WHERE id=?',
                (_json(verification),moment.isoformat(),str(identifier)))
            connection.execute('UPDATE publication_reference_meta SET revision=revision+1 WHERE id=1')
            self.references._audit(connection,actor,'review_government_validity',moment,
                {'document_id':str(identifier),'previous':previous,'verification':verification})
        return self.get(identifier,include_extraction=False)
