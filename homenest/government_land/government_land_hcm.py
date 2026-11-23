"""NQ87 table adapter and review packages. Extraction never grants verification."""
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
import csv
import io
import json
from pathlib import Path
import re
import unicodedata

from pypdf import PdfReader, PdfWriter

from homenest.government_land.government_land_collection import ATTRIBUTES, RELATIONS, save_evidence
from homenest.government_land.government_land_import import DocumentMetadata, ROW_FIELDS, normalize_government_rows, price_in_vnd
from homenest.government_land.government_land_store import GovernmentLandStore
from homenest.listings.listing_address import wards_for_province
from homenest.listings.publication_reference_store import LOCAL_TIME, database_path


def fold(value):
    text=unicodedata.normalize('NFKD',str(value or '').casefold().replace('đ','d'))
    return ' '.join(''.join(c for c in text if not unicodedata.combining(c)).split())


def compact(value):
    return re.sub(r'[^a-z0-9]','',fold(value))


def clean(value):
    return ' '.join(unicodedata.normalize('NFC',str(value or '')).split())


def artifact(root, info):
    path=(root/info['file']).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError('Tệp nguồn nằm ngoài gói hoặc không tồn tại.')
    if sha256(path.read_bytes()).hexdigest()!=info['sha256']:
        raise ValueError('SHA-256 nguồn không khớp manifest; không tiếp tục nhập.')
    return path


def header_context(text):
    """Exact administrative type/name from a repeated native appendix header."""
    start=clean(text[:1800])
    match=re.match(r'(?:\d+\s+)?Phụ\s+lục\s+([IVX]+)\b',start,re.I)
    annex=match[1].upper() if match else None
    name=re.search(r'BẢNG\s+GIÁ\s+ĐẤT\s+((?:PHƯỜNG|XÃ|ĐẶC\s+KHU)\s+.+?)\s*\(Ban\s+hành',start,re.I)
    ward=clean(name[1]) if name else None
    # Keep the prefix: a same-named phuong and xa must never be collapsed.
    units={fold(unit.name):unit for unit in wards_for_province('79')}
    selected=units.get(fold(ward)) if ward else None
    return {'annex':annex,'ward_name':ward,'ward_code':selected.code if selected else None,
        'unit_explicit':bool(re.search(r'1\.000\s*(?:đồng|dong)\s*/\s*m[²2]',start,re.I))}


def metadata_for(version, title, coverage):
    return {'document_number':'87/2025/NQ-HĐND','title':title,'province_code':'79',
        'issued_on':'2025-12-26','effective_from':'2026-01-01','source_url':ATTRIBUTES,
        'ruleset':'hcm87_standard_nonagricultural_v1','coverage_note':coverage+' · dataset '+version}


def parse_table(table, context, *, page_number, source_hash, version, gazette_match=None):
    """Only a proven 7-column header is eligible; no guessed price columns/fills."""
    candidates,issues=[],[]
    if len(table)<4 or any(len(row)!=7 for row in table):
        return [],[{'code':'unsupported_table_shape','page':page_number,'raw':table}]
    first,second,numbered=table[:3]
    signature=[fold(cell) for cell in first]
    if (signature[:3]!=['stt','ten duong','doan duong'] or signature[4]!='gia dat'
            or [compact(cell) for cell in numbered]!=[str(i) for i in range(1,8)]
            or fold(second[4])!='dat o' or 'thuong mai' not in fold(second[5])
            or 'san xuat' not in fold(second[6])):
        return [],[{'code':'unrecognized_columns','page':page_number,'raw':table[:3]}]
    for offset,raw in enumerate(table[3:],4):
        cells=[clean(value) for value in raw]
        if not any(cells): continue
        detail={'page':page_number,'table_row':offset,'annex':context['annex'],
            'ward':context.get('ward_name'),'raw':raw,'verification_status':'pending_verification'}
        problems=[]
        if context.get('annex') not in {'II','III','IV'}: problems.append('unsupported_annex')
        if not context.get('ward_code'): problems.append('unresolved_current_ward')
        if not context.get('unit_explicit'): problems.append('unit_not_explicit')
        ordinal,street,start,end,*prices=cells
        if not street: problems.append('missing_street_or_merged_continuation')
        if compact(start)=='tronduong' and not end:
            start=end='Trọn đường'  # Explicit whole-road scope, not inferred bounds.
        if not start or not end: problems.append('missing_segment_or_merged_continuation')
        if not ordinal or not ordinal.isdecimal(): problems.append('missing_row_number_or_continuation')
        try:
            converted=[price_in_vnd(price,'1000VND/m2') for price in prices]
        except ValueError:
            converted=[]; problems.append('missing_invalid_or_merged_price')
        if problems:
            issues.append({**detail,'codes':problems})
            continue
        for land_type,price,amount in zip(('residential','commercial','industrial'),prices,converted):
            matched=gazette_match(context,street,start,end,prices) if gazette_match else []
            source=matched[0] if len(matched)==1 else {}
            note=f'PL {context["annex"]}; HĐND PDF {page_number}; STT {ordinal}; row {offset}'
            if source: note+=f'; CB {source["issue"]} trang {source["page"]}'
            row={'province_code':'79','ward_code':context['ward_code'],'street':street,
                'segment_from':start,'segment_to':end,'land_type':land_type,'position_code':'VT1',
                'price':price,'unit':'1000VND/m2','source_page':note,
                'administrative_system':'current_2025','conditions':'standard',
                'source_annex':context['annex'],'source_pdf_page':str(page_number),
                'source_sha256':source_hash,'dataset_version':version,
                'source_gazette_issue':source.get('issue',''),'source_gazette_page':str(source.get('page',''))}
            candidates.append({'row':row,'price_vnd_per_m2':amount,'raw':raw,'table_row':offset,
                'source_page':page_number,'verification_status':'pending_verification',
                'gazette_matches':matched,'warnings':[] if source else ['gazette_row_not_uniquely_aligned']})
    return candidates,issues


def remove_duplicate_candidates(candidates):
    grouped=defaultdict(list)
    fields=('province_code','ward_code','street','segment_from','segment_to','land_type','position_code')
    for item in candidates:
        grouped[tuple(fold(item['row'][key]) for key in fields)].append(item)
    valid,duplicates=[],[]
    for items in grouped.values():
        if len(items)==1:valid.append(items[0])
        else:duplicates.append({'code':'duplicate_same_price' if len({item['price_vnd_per_m2'] for item in items})==1 else 'duplicate_conflicting_price',
            'verification_status':'pending_verification','records':items})
    return valid,duplicates


def gazette_index(manifest, root):
    """Page inventory and exact-text corroboration, never fuzzy administrative mapping."""
    pages=[]; audit=[]
    for part in manifest['issues']:
        if part.get('status')!='downloaded':
            audit.append({'issue':part['issue'],'status':'missing'});continue
        path=artifact(root,part)
        cache=root/'cache'/(part['sha256']+'.pages.json')
        if cache.is_file():
            cached=json.loads(cache.read_text(encoding='utf-8'))
            texts=cached['pages'] if cached.get('sha256')==part['sha256'] else None
        else:texts=None
        if texts is None:
            texts=[page.extract_text() or '' for page in PdfReader(path).pages]
            cache.parent.mkdir(exist_ok=True)
            cache.write_text(json.dumps({'sha256':part['sha256'],'pages':texts},ensure_ascii=False),encoding='utf-8')
        mismatch=[]; unknown=[]; annexes=set(); last_header=None
        a,b=part['issue'].split('+')
        cover_ok=bool(re.search(r'Số\s*'+a+r'\s*\+\s*'+b,texts[0],re.I))
        for number,text in enumerate(texts,1):
            simplified=fold(text)
            # The Gazette restarts page numbers for each issue, including cover.
            header=next((line.strip() for line in text.splitlines()[:15] if 'cong bao' in fold(line)),None)
            printed=None
            if header:
                p=re.search(r'^(\d{1,3})\s+.*cong bao',fold(header)) or re.search(r'2026\s+(\d{1,3})\s*$',fold(header))
                if p: printed=int(p[1])
            if printed is not None and printed!=number:mismatch.append({'pdf_page':number,'printed_page':printed})
            elif printed is None and number not in (1,len(texts)):unknown.append(number)
            annex=re.search(r'phu\s+luc\s+([ivx]+)\b',simplified)
            if annex:annexes.add(annex[1].upper())
            pages.append({'issue':part['issue'],'page':number,'printed_page':printed,
                'text':text,'compact':compact(text),'prices':set(re.findall(r'\d{1,3}(?:\.\d{3})+(?:,\d+)?',text)),
                'sha256':part['sha256']})
        if part['issue']!='84+85':
            next_a=int(a)+2
            continuation=any(re.search(r'xem\s+tiep.*?'+str(next_a)+r'\s*\+\s*'+str(next_a+1),fold(text),re.S) for text in texts[-3:])
        else:continuation=None
        audit.append({'issue':part['issue'],'pdf_pages':len(texts),'cover_issue_matches':cover_ok,
            'printed_page_mismatches':mismatch,'printed_pages_need_manual_check':unknown,
            'next_issue_reference_found':continuation,'annex_mentions':sorted(annexes)})
    by_price=defaultdict(set)
    for index,page in enumerate(pages):
        for price in page['prices']:by_price[price].add(index)
    def match(context, street, start, end, prices):
        # All three exact prices, exact ward type/name and street/segment text.
        sets=[by_price.get(price,set()) for price in prices]
        indices=set.intersection(*sets) if sets else set()
        terms=[compact(context.get('ward_name')),compact(street)]
        terms.extend(compact(value) for value in (start,end) if compact(value)!='tronduong')
        return [{'issue':pages[index]['issue'],'page':pages[index]['printed_page'] or pages[index]['page'],
                 'pdf_page':pages[index]['page'],'sha256':pages[index]['sha256']}
            for index in sorted(indices) if all(term and term in pages[index]['compact'] for term in terms)]
    return match,audit


def write_json(path,value):
    body=json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False).encode('utf-8')
    if path.exists() and path.read_bytes()!=body:
        raise ValueError('Gói kết quả đã tồn tại khác nội dung; chọn thư mục phiên bản mới.')
    path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(body)
    return sha256(body).hexdigest()


def prepare_package(manifest_path, output, *, manual_pdf=None):
    import pdfplumber
    manifest_path=Path(manifest_path).resolve(); source_root=manifest_path.parent.parent
    manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
    source=manifest.get('council_pdf')
    if manual_pdf:
        path=Path(manual_pdf).resolve()
        if not path.is_file() or path.stat().st_size>16*1024*1024:raise ValueError('PDF nhập thủ công cần tối đa 16 MB.')
        source={'file':str(path),'sha256':sha256(path.read_bytes()).hexdigest(),'url':None}
    elif source:path=artifact(source_root,source)
    else:raise ValueError('Thiếu PDF gốc có bảng chữ. Cung cấp --manual-pdf từ tài liệu chính thức; không tự tạo dữ liệu.')
    version='hcm87-'+source['sha256'][:16]
    output=Path(output).resolve(); output.mkdir(parents=True,exist_ok=True)
    if (output/'package.json').exists():raise ValueError('Thư mục gói đã có phiên bản; không ghi đè.')
    match,audit=gazette_index(manifest,source_root)
    candidates=[];issues=[];inventory=[];pages_by_annex=defaultdict(list)
    with pdfplumber.open(path) as pdf:
        if pdf.is_encrypted if hasattr(pdf,'is_encrypted') else False:raise ValueError('Không đọc PDF mã hóa.')
        if not 1<=len(pdf.pages)<=1600:raise ValueError('PDF vượt giới hạn 1.600 trang kiểm kê.')
        for number,page in enumerate(pdf.pages,1):
            text=page.extract_text() or ''
            context=header_context(text)
            annex=context['annex']
            tables=[]
            if annex in {'II','III','IV','V'} or number>17:
                tables=page.extract_tables()
            inventory.append({'page':number,**context,'tables':len(tables),
                'verification_status':'pending_verification'})
            if annex:pages_by_annex[annex].append(number)
            if annex in {'II','III','IV'}:
                if not tables:issues.append({'code':'price_page_without_detected_table','page':number,**context})
                for table in tables:
                    parsed,errors=parse_table(table,context,page_number=number,source_hash=source['sha256'],version=version,gazette_match=match)
                    candidates.extend(parsed);issues.extend(errors)
            elif tables and number>17:
                issues.append({'code':'unsupported_scope_or_continuation_page','page':number,**context,'raw_tables':tables})
            page.close()
            if number%100==0: print(json.dumps({'processed_pages':number,'candidate_rows':len(candidates)}),flush=True)
    valid,duplicates=remove_duplicate_candidates(candidates)
    # Validate against the actual import contract, not a second price schema.
    accepted=[]
    meta=DocumentMetadata(**metadata_for(version,'NQ87 – dữ liệu trích xuất chờ đối chiếu','Chưa xác minh dữ liệu/phạm vi'))
    for item in valid:
        try:
            normalize_government_rows([item['row']],meta);accepted.append(item)
        except ValueError as error:
            issues.append({'code':'import_contract_rejected','detail':str(error),'record':item})
    writer=PdfReader(path)
    parts=[]
    # Source chunks stay below the existing 250-page parser limit.
    for first in range(1,len(inventory)+1,200):
        last=min(first+199,len(inventory)); name=f'pages-{first:04d}-{last:04d}'
        subset=[item for item in accepted if first<=item['source_page']<=last]
        pdf_writer=PdfWriter()
        for page in writer.pages[first-1:last]:pdf_writer.add_page(page)
        buffer=io.BytesIO();pdf_writer.write(buffer);pdf_bytes=buffer.getvalue()
        source_info=save_evidence(output,pdf_bytes,'pdf')
        row_path=output/(name+'.json')
        rows=[item['row'] for item in subset]
        rows_hash=write_json(row_path,rows)
        csv_path=output/(name+'.csv')
        with csv_path.open('w',newline='',encoding='utf-8-sig') as stream:
            csv_writer=csv.DictWriter(stream,fieldnames=ROW_FIELDS);csv_writer.writeheader();csv_writer.writerows(rows)
        parts.append({'title':name,'first_original_page':first,'last_original_page':last,
            'source':source_info,'rows_file':row_path.name,'rows_sha256':rows_hash,'row_count':len(rows),
            'metadata':metadata_for(version,'NQ87 – '+name,f'Trang PDF gốc {first}–{last}; chưa xác minh; chỉ các dòng đủ cấu trúc, chưa đại diện đầy đủ địa phương.')})
    annexes=[{'annex':key,'first_header_page':min(values),'last_header_page':max(values),'header_pages':len(values)} for key,values in sorted(pages_by_annex.items())]
    report={'dataset_version':version,'original_source':source,'original_page_count':len(inventory),
        'parts_found':manifest.get('parts_found',0),'parts_downloaded':manifest.get('parts_downloaded',0),
        'gazette_pages':manifest.get('gazette_pages',0),'gazette_audit':audit,'annexes':annexes,
        'missing_annex_headers':sorted(set(['I','II','III','IV','V'])-set(pages_by_annex)),
        'candidate_records_before_duplicate_check':len(candidates),'structurally_valid_records':len(accepted),
        'pending_verification_records':len(accepted),'verified_usable_records':0,
        'duplicate_groups':len(duplicates),'duplicate_records':sum(len(row['records']) for row in duplicates),
        'quarantined_table_rows':len(issues),'quarantine_reasons':dict(Counter(code for row in issues for code in row.get('codes',[row.get('code','unknown')]))),
        'wards_with_candidates':sorted({row['row']['ward_code'] for row in accepted}),
        'land_type_counts':dict(Counter(row['row']['land_type'] for row in accepted)),
        'gazette_aligned_records':sum(bool(row['gazette_matches']) and len(row['gazette_matches'])==1 for row in accepted),
        'scope_complete':False,'verification_status':'pending_verification',
        'limitations':['Trích xuất thành công không phải xác minh giá/pháp lý.',
            'Không tự điền ô gộp, tuyến/đoạn còn thiếu hoặc suy mã phường từ tên gần giống.',
            'Phụ lục V/khu đặc thù, dòng thiếu dữ kiện và giá nông nghiệp theo khu vực cần đối chiếu thủ công.',
            'Trang HĐND và Công báo có định dạng/số trang khác nhau; chỉ gắn trang Công báo khi đối chiếu đúng giá và chữ duy nhất.']}
    write_json(output/'quality_report.json',report)
    write_json(output/'page_inventory.json',inventory)
    write_json(output/'quarantine.json',{'issues':issues,'duplicates':duplicates})
    write_json(output/'candidate_provenance.json',accepted)
    package={'version':1,'dataset_version':version,'source_manifest_sha256':sha256(manifest_path.read_bytes()).hexdigest(),
        'original_source':source,'parts':parts,'quality_report_sha256':sha256((output/'quality_report.json').read_bytes()).hexdigest(),
        'verification_status':'pending_verification','verified_usable_records':0}
    write_json(output/'package.json',package)
    return {'package':str(output/'package.json'),'report':str(output/'quality_report.json'),
        'valid_records':len(accepted),'quarantined_rows':len(issues),'duplicate_groups':len(duplicates),'verified_usable_records':0}


def stage_package(package_path, database, *, actor):
    package_path=Path(package_path).resolve();root=package_path.parent
    database=Path(database).resolve()
    if database==database_path().resolve():
        raise ValueError('Lệnh offline không ghi vào kho HomeNest đang cấu hình. Dùng SQLite review riêng và luồng Admin để nhập chính thức.')
    package=json.loads(package_path.read_text(encoding='utf-8'))
    if package.get('version')!=1 or package.get('verification_status')!='pending_verification':
        raise ValueError('Gói dữ liệu chưa có định dạng/trạng thái chờ xác minh phù hợp.')
    if len(package.get('parts',[]))>10:raise ValueError('Gói có quá nhiều phần.')
    # Preflight every row/hash before the first store mutation.
    prepared=[]
    for part in package['parts']:
        source_path=artifact(root,part['source'])
        rows_path=artifact(root,{'file':part['rows_file'],'sha256':part['rows_sha256']})
        rows=json.loads(rows_path.read_text(encoding='utf-8'))
        normalize_government_rows(rows,DocumentMetadata(**part['metadata']))
        prepared.append((part,source_path,rows))
    store=GovernmentLandStore(database)
    existing={}
    with store.references._connection() as connection:
        for item in connection.execute('SELECT id,sha256,metadata FROM government_land_documents'):
            existing[(item['sha256'],json.loads(item['metadata'])['title'])]=item['id']
    results=[]
    for part,source_path,rows in prepared:
        key=(part['source']['sha256'],part['metadata']['title'])
        if key in existing:
            document=store.get(existing[key]); skipped=True
            if document['extraction']['row_count']!=len(rows):
                raise ValueError('Phần nhập trước chưa đầy đủ/đã chỉnh; không ghi đè. Tạo phiên bản review mới.')
        else:
            document=store.stage(source_path.read_bytes(),part['title']+'.pdf',part['metadata'],actor=actor)
            document=store.replace_staged_rows(document['id'],rows,expected_checksum=document['checksum'],actor=actor)
            skipped=False
        results.append({'id':document['id'],'status':document['status'],'row_count':document['extraction']['row_count'],'already_present':skipped})
    return {'database':str(database),'documents':results,'pending_verification_records':sum(item['row_count'] for item in results),
        'verified_usable_records':0,'auto_activated':False}
