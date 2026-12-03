"""Bounded document extraction and deterministic normalization; never auto-verifies."""
from datetime import date
from decimal import Decimal, InvalidOperation
import csv
import io
import json
import re
import unicodedata
from zipfile import ZipFile, BadZipFile

from pydantic import BaseModel, ConfigDict, Field, model_validator

from homenest.paths import PROJECT_ROOT
from homenest.listings.listing_address import resolve_province, resolve_ward
from homenest.publication.reference_store import verified_source_url

MAX_DOCUMENT_BYTES = 16 * 1024 * 1024
MAX_DOCUMENT_PAGES = 250
MAX_DOCUMENT_ROWS = 20000
EXTRACTION_TIMEOUT_SECONDS = 32
LAND_TYPES = {'residential': 'Đất ở', 'commercial': 'Đất thương mại, dịch vụ',
    'industrial': 'Đất sản xuất kinh doanh phi nông nghiệp', 'annual_crops': 'Đất trồng cây hàng năm',
    'perennial': 'Đất trồng cây lâu năm', 'production_forest': 'Đất rừng sản xuất',
    'protective_forest': 'Đất rừng phòng hộ', 'special_use_forest': 'Đất rừng đặc dụng',
    'aquaculture': 'Đất nuôi trồng thủy sản', 'salt': 'Đất làm muối'}
ROW_FIELDS = ('province_code', 'ward_code', 'street', 'segment_from', 'segment_to', 'land_type',
    'position_code', 'price', 'unit', 'source_page', 'administrative_system', 'legacy_province',
    'legacy_ward', 'mapping_source_url', 'mapping_note', 'conditions',
    'source_annex', 'source_gazette_issue', 'source_gazette_page',
    'source_pdf_page', 'source_sha256', 'dataset_version')
ROW_REQUIRED = {'ward_code', 'street', 'segment_from', 'segment_to', 'land_type', 'position_code', 'price', 'unit', 'source_page'}


class DocumentMetadata(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    document_number: str = Field(min_length=3, max_length=120)
    title: str = Field(min_length=5, max_length=300)
    province_code: str = Field(min_length=2, max_length=2)
    issued_on: date
    effective_from: date
    effective_to: date | None = None
    source_url: str = Field(max_length=2000)
    ruleset: str = 'explicit_positions'
    coverage_note: str = Field(default='Chỉ phạm vi các dòng đã đối chiếu, chưa phải toàn bộ địa phương.', max_length=2000)

    @model_validator(mode='after')
    def valid(self):
        if not resolve_province(self.province_code):
            raise ValueError('Mã tỉnh/thành không thuộc catalog hiện có.')
        self.source_url = verified_source_url(self.source_url, government=True)
        if self.effective_to and self.effective_to < self.effective_from:
            raise ValueError('Ngày hết hiệu lực không được trước ngày có hiệu lực.')
        if self.ruleset not in {'explicit_positions', 'hcm87_standard_nonagricultural_v1'}:
            raise ValueError('Bộ quy tắc chưa được hỗ trợ.')
        if self.ruleset == 'hcm87_standard_nonagricultural_v1' and (
                self.province_code != '79' or self.document_number != '87/2025/NQ-HĐND'
                or self.effective_from != date(2026, 1, 1)):
            raise ValueError('Quy tắc HCM87 chỉ gắn với đúng văn bản, địa phương và ngày hiệu lực.')
        return self


def normalized_text(value):
    value = unicodedata.normalize('NFC', str(value or '')).casefold()
    value = re.sub(r'^(?:đường|phố)\s+', '', value.strip())
    return ' '.join(value.split())


def _without_accents(value):
    text = unicodedata.normalize('NFKD', value.replace('đ', 'd'))
    return ''.join(c for c in text if not unicodedata.combining(c))


def street_matches(listing_street, table_street):
    """Same street in a listing and a price table row.

    Exact after normalisation, or with the ward suffix some rows carry ("LÊ ĐÌNH QUẢN, PHƯỜNG
    CÁT LÁI"), or equal once accents are removed: members often type "Ba Trieu" for "Bà Triệu".
    """
    a, b = normalized_text(listing_street), normalized_text(table_street)
    if not a or not b:
        return False
    head = b.split(',')[0].strip()
    return a in (b, head) or _without_accents(a) in (_without_accents(b), _without_accents(head))


def _text(value, label, maximum=300, required=False):
    if value is None:
        value = ''
    if not isinstance(value, str) or len(value) > maximum or any(ord(c) < 32 and c not in '\n\t' for c in value):
        raise ValueError(label + ': văn bản không hợp lệ.')
    value = ' '.join(value.split())
    if required and not value:
        raise ValueError(label + ': cần cung cấp thông tin.')
    return value


def price_in_vnd(value, unit):
    """Explicit Vietnamese grouped numbers; unit is required, never guessed."""
    if unit not in {'VND/m2', '1000VND/m2'} or isinstance(value, bool):
        raise ValueError('Cần đơn vị VND/m2 hoặc 1000VND/m2 rõ ràng.')
    if isinstance(value, str):
        value = value.strip()
        if not re.fullmatch(r'(?:\d+|\d{1,3}(?:\.\d{3})+)(?:,\d+)?', value):
            raise ValueError('Giá chuỗi phải dùng định dạng Việt Nam; không đoán dấu chấm thập phân.')
        value = value.replace('.', '').replace(',', '.')
    elif type(value) not in (int, float, Decimal):
        raise ValueError('Đơn giá phải là số hợp lệ.')
    try:
        amount = Decimal(str(value)) * (1000 if unit == '1000VND/m2' else 1)
    except InvalidOperation as error:
        raise ValueError('Đơn giá chưa hợp lệ.') from error
    if not amount.is_finite() or not 0 < amount <= Decimal('1e15') or amount != amount.to_integral_value():
        raise ValueError('Đơn giá VNĐ cần là số nguyên dương hữu hạn trong phạm vi cho phép.')
    return int(amount)


def normalize_government_rows(rows, metadata):
    if not isinstance(rows, list) or len(rows) > MAX_DOCUMENT_ROWS:
        raise ValueError('Tối đa 20.000 dòng trong một phiên bản tài liệu.')
    result, seen = [], set()
    province = resolve_province(metadata.province_code)
    for index, raw in enumerate(rows, 1):
        try:
            if not isinstance(raw, dict) or set(raw) - set(ROW_FIELDS):
                raise ValueError('Có trường lạ hoặc metadata xác minh do server quản lý.')
            row = {key: _text(raw.get(key), key, 2000 if key in {'mapping_source_url', 'mapping_note', 'conditions'} else 300,
                required=key in ROW_REQUIRED - {'price'}) for key in ROW_FIELDS if key != 'price'}
            row['province_code'] = row['province_code'] or metadata.province_code
            if row['province_code'] != metadata.province_code:
                raise ValueError('Mã tỉnh không khớp tài liệu.')
            ward = resolve_ward(province.code, row['ward_code'])
            if not ward or ward.code != row['ward_code']:
                raise ValueError('Phường/xã cần mã catalog hiện tại, không tự ánh xạ từ tên cũ.')
            row['administrative_system'] = row['administrative_system'] or 'current_2025'
            if row['administrative_system'] not in {'current_2025', 'legacy_mapped'}:
                raise ValueError('Cần phân biệt địa giới hiện tại và địa giới cũ có ánh xạ đã đối chiếu.')
            if row['administrative_system'] == 'legacy_mapped':
                if not all(row.get(key) for key in ('legacy_province', 'legacy_ward', 'mapping_source_url', 'mapping_note')):
                    raise ValueError('Địa giới cũ cần địa danh gốc và căn cứ ánh xạ riêng cho dòng này.')
                row['mapping_source_url'] = verified_source_url(row['mapping_source_url'], government=True)
            elif row['legacy_province'] or row['legacy_ward'] or row['mapping_source_url']:
                raise ValueError('Địa danh cũ phải khai theo legacy_mapped, không tự coi là địa giới mới.')
            if row['land_type'] not in LAND_TYPES or row['position_code'] not in {'VT1', 'VT2', 'VT3', 'VT4'}:
                raise ValueError('Loại đất hoặc vị trí chưa hỗ trợ.')
            row['price_vnd_per_m2'] = price_in_vnd(raw.get('price'), row['unit'])
            if row['source_sha256'] and not re.fullmatch(r'[0-9a-f]{64}',row['source_sha256']):
                raise ValueError('SHA-256 nguồn chưa hợp lệ.')
            if row['source_annex'] and row['source_annex'] not in {'I','II','III','IV','V'}:
                raise ValueError('Mã phụ lục chưa hỗ trợ; cần đối chiếu phiên bản văn bản.')
            for page_field in ('source_pdf_page','source_gazette_page'):
                if row[page_field] and not re.fullmatch(r'[1-9]\d{0,4}',row[page_field]):
                    raise ValueError('Trang nguồn phải là số nguyên dương.')
            row.update(province=province.name, ward=ward.name)
            if metadata.ruleset == 'hcm87_standard_nonagricultural_v1' and (
                    row['position_code'] != 'VT1' or row['land_type'] not in {'residential', 'commercial', 'industrial'}):
                raise ValueError('Bộ quy tắc HCM87 cần giá VT1 của loại đất phi nông nghiệp tiêu chuẩn.')
            signature = tuple(row[key] for key in ('province_code', 'ward_code', 'street', 'segment_from', 'segment_to', 'land_type', 'position_code'))
            signature = tuple(normalized_text(value) for value in signature)
            if signature in seen:
                raise ValueError('Trùng địa chỉ/đoạn/loại đất/vị trí trong cùng phiên bản.')
            seen.add(signature)
            result.append(row)
        except (ValueError, TypeError) as error:
            raise ValueError(f'Dòng {index}: {error}') from error
    return result


def _tabular_rows(matrix):
    if not matrix:
        return None
    names = [str(cell or '').strip() for cell in matrix[0]]
    if not ROW_REQUIRED.issubset(names) or len(names) != len(set(names)) or set(names) - set(ROW_FIELDS):
        return None
    result = []
    for row in matrix[1:]:
        if not any(value not in (None, '') for value in row):
            continue
        if len(row) > len(names) and any(value not in (None, '') for value in row[len(names):]):
            raise ValueError('Số cột bảng không khớp tiêu đề.')
        result.append(dict(zip(names, list(row) + [None] * max(0, len(names)-len(row)))))
        if len(result) > MAX_DOCUMENT_ROWS:
            raise ValueError('Bảng vượt giới hạn dòng.')
    return result


def extract_document(content, filename, metadata):
    if not isinstance(content, bytes) or not 0 < len(content) <= MAX_DOCUMENT_BYTES:
        raise ValueError('Tài liệu phải từ 1 byte đến 16 MB.')
    suffix = str(filename).rsplit('.', 1)[-1].casefold()
    extracted, pages, errors, candidates = [], [], [], []
    if suffix == 'csv':
        reader = csv.reader(io.StringIO(content.decode('utf-8-sig'), newline=''), strict=True)
        matrix = []
        for row in reader:
            matrix.append(row)
            if len(matrix) > MAX_DOCUMENT_ROWS + 1:
                raise ValueError('CSV vượt giới hạn dòng.')
        candidates = _tabular_rows(matrix)
        if candidates is None:
            raise ValueError('CSV cần các cột trong mẫu bảng giá; không tự đoán ánh xạ cột.')
    elif suffix == 'json':
        from homenest.national_price.national_price_import import _pairs
        def invalid_constant(_):
            raise ValueError('JSON không được chứa số không hữu hạn.')
        candidates = json.loads(content.decode('utf-8-sig'),object_pairs_hook=_pairs,parse_constant=invalid_constant)
        if not isinstance(candidates,list) or len(candidates)>MAX_DOCUMENT_ROWS:
            raise ValueError('JSON cần mảng tối đa 20.000 dòng.')
    elif suffix == 'xlsx':
        from openpyxl import load_workbook
        try:
            with ZipFile(io.BytesIO(content)) as archive:
                if len(archive.infolist()) > 2000 or sum(item.file_size for item in archive.infolist()) > 80 * 1024 * 1024:
                    raise ValueError('Excel giải nén vượt giới hạn an toàn.')
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=False, keep_links=False)
            if len(workbook.worksheets) > 30:
                raise ValueError('Excel có quá nhiều sheet.')
            found = False
            for sheet in workbook.worksheets:
                if sheet.max_row and sheet.max_row > MAX_DOCUMENT_ROWS + 1 or sheet.max_column and sheet.max_column > 40:
                    raise ValueError('Excel vượt giới hạn hàng/cột.')
                matrix = []
                for cells in sheet.iter_rows(values_only=False):
                    if any(cell.data_type == 'f' for cell in cells):
                        raise ValueError('Không tính công thức Excel; cần đơn giá giá trị cố định đã đối chiếu.')
                    values=[cell.value for cell in cells]
                    matrix.append(list(values))
                    if len(matrix) > MAX_DOCUMENT_ROWS + 1:
                        raise ValueError('Excel vượt giới hạn hàng.')
                rows = _tabular_rows(matrix)
                if rows is not None:
                    found = True
                    candidates.extend(rows)
                    if len(candidates) > MAX_DOCUMENT_ROWS:
                        raise ValueError('Tổng số dòng trong workbook vượt 20.000.')
                else:
                    extracted.append({'sheet':sheet.title, 'cells':matrix[:200]})
            workbook.close()
            if not found:
                errors.append('Sheet chưa đúng cột chuẩn; tải bảng trích xuất và chuẩn hóa để Admin đối chiếu.')
        except BadZipFile as error:
            raise ValueError('Tệp không phải Excel XLSX hợp lệ.') from error
    elif suffix == 'pdf':
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
        try:
            reader = PdfReader(io.BytesIO(content))
            if reader.is_encrypted or not 1 <= len(reader.pages) <= MAX_DOCUMENT_PAGES:
                raise ValueError('PDF mã hóa hoặc quá 250 trang; tách theo phụ lục trước khi nhập.')
            for index, page in enumerate(reader.pages, 1):
                text = page.extract_text(extraction_mode='layout') or ''
                pages.append({'page': index, 'text': text[:30000]})
            # Tables with explicit schema can be normalized; other PDFs remain
            # extracted evidence until a human maps rows. No numeric regex prices.
            import pdfplumber
            with pdfplumber.open(io.BytesIO(content)) as pdf:
                for index, page in enumerate(pdf.pages, 1):
                    for table in page.extract_tables():
                        rows = _tabular_rows(table)
                        if rows is not None:
                            candidates.extend(rows)
                        elif len(extracted) < 100:
                            extracted.append({'page': index, 'cells': table[:200]})
            if not candidates:
                errors.append('PDF chưa có bảng khớp schema. Văn bản/OCR trích xuất chưa phải dòng giá đã xác minh; chuẩn hóa bằng workbook và đối chiếu trang gốc.')
            if not any(page['text'].strip() for page in pages):
                errors.append('PDF ảnh chưa có lớp chữ; cần OCR/đối chiếu thủ công. Không nhận diện giá bằng phỏng đoán.')
        except PdfReadError as error:
            raise ValueError('Không đọc được PDF hợp lệ.') from error
    else:
        raise ValueError('Chỉ hỗ trợ PDF, XLSX, CSV hoặc JSON; XLS cũ cần chuyển sang XLSX.')
    rows = []
    if candidates:
        try:
            rows = normalize_government_rows(candidates, metadata)
        except (ValueError, TypeError) as error:
            errors.append(str(error))
    return {'rows': rows, 'row_count': len(rows), 'pages': pages, 'tables': extracted,
        'issues': errors, 'extraction_status': 'ready_for_review' if rows else 'needs_mapping',
        'sources_verified': False, 'page_count': len(pages)}


def extraction_workbook(extraction):
    from openpyxl import Workbook
    output, workbook = io.BytesIO(), Workbook()
    prices = workbook.active
    prices.title = 'prices'
    prices.append(list(ROW_FIELDS))
    for row in extraction.get('rows', []):
        # Preserve original explicit unit/price; normalized copies also carry
        # the computed VND amount but imports never guess a conversion.
        values = {**row, 'price':row['price_vnd_per_m2'], 'unit':'VND/m2'}
        prices.append([values.get(key, '') for key in ROW_FIELDS])
    pages = workbook.create_sheet('extracted_pages')
    pages.append(['source_page', 'unverified_extracted_text'])
    for page in extraction.get('pages', []):
        pages.append([str(page['page']), page['text'][:30000]])
    tables = workbook.create_sheet('extracted_tables')
    tables.append(['page_or_sheet', 'unverified_extracted_cells'])
    for table in extraction.get('tables', []):
        tables.append([str(table.get('page') or table.get('sheet')), json.dumps(table['cells'], ensure_ascii=False)[:30000]])
    # Keep literal text, including any leading '=' from untrusted extraction.
    for sheet in workbook:
        for row in sheet:
            for cell in row:
                if isinstance(cell.value, str):
                    cell.data_type = 's'
    workbook.save(output)
    return output.getvalue()


def extract_for_staging(content, filename, metadata):
    """Bound CPU-heavy PDF/XLSX parsing in a disposable child process.

    On timeout the original document remains staged, with no usable price rows.
    CSV/JSON are bounded by byte/row limits and do not need a parser process.
    """
    if str(filename).rsplit('.', 1)[-1].casefold() not in {'pdf', 'xlsx'}:
        return extract_document(content, filename, metadata)
    if not isinstance(content, bytes) or not 0 < len(content) <= MAX_DOCUMENT_BYTES:
        raise ValueError('Tài liệu phải từ 1 byte đến 16 MB.')
    import base64
    import subprocess
    import sys
    request = json.dumps({'content':base64.b64encode(content).decode('ascii'),
        'filename':filename,'metadata':metadata.model_dump(mode='json')}, ensure_ascii=True)
    try:
        completed = subprocess.run([sys.executable, '-m', 'homenest.government_land.government_land_import'],
            input=request, capture_output=True, encoding='utf-8',
            cwd=PROJECT_ROOT, timeout=EXTRACTION_TIMEOUT_SECONDS, check=True)
        output = json.loads(completed.stdout)
        if 'error' in output:
            raise ValueError(output['error'])
        return output['extraction']
    except subprocess.TimeoutExpired:
        return {'rows':[], 'row_count':0, 'pages':[], 'tables':[], 'page_count':0,
            'sources_verified':False, 'extraction_status':'needs_mapping',
            'issues':['Trích xuất quá 32 giây, đã dừng tiến trình. Bản gốc vẫn được lưu chờ đối chiếu; nạp bảng chuẩn hóa sau khi kiểm tra thủ công.']}
    except (subprocess.CalledProcessError, OSError, json.JSONDecodeError, KeyError) as error:
        raise ValueError('Chưa đọc được tài liệu trong giới hạn an toàn; kiểm tra tệp hoặc cung cấp bảng chuẩn hóa.') from error


if __name__ == '__main__':
    import base64
    import sys
    try:
        payload = json.load(sys.stdin)
        extracted = extract_document(base64.b64decode(payload['content'], validate=True),
            payload['filename'], DocumentMetadata(**payload['metadata']))
        response = {'extraction':extracted}
    except Exception:
        response = {'error':'Không đọc được tài liệu hợp lệ trong giới hạn nhập; hãy kiểm tra định dạng và cung cấp bảng chuẩn hóa.'}
    json.dump(response, sys.stdout, ensure_ascii=True, allow_nan=False)
