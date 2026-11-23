"""Explicit official source registry and bounded checks initiated by Admin only."""
from hashlib import sha256
from concurrent.futures import ThreadPoolExecutor
from time import monotonic
from urllib.parse import urlsplit, urljoin

import requests

OFFICIAL_SOURCES = [
    {'name':'Thông tin văn bản trên chuyên trang Chính phủ',
     'url':'https://tphcm.chinhphu.vn/van-ban-dieu-hanh/4856.htm','kind':'metadata'},
    {'name':'Thuộc tính và hiệu lực trên Công báo TP.HCM',
     'url':'https://congbao.hochiminhcity.gov.vn/cong-bao/van-ban/nghi-quyet/so/87-2025-nq-hdnd/ngay/26-12-2025/48983?cbid=48991','kind':'metadata'},
    {'name':'Công báo số 62–63, phần đầu Nghị quyết và phụ lục',
     'url':'https://congbao.hochiminhcity.gov.vn/DKC.MFiles.CB/Gazette/DownLoadFileResult/48991','kind':'pdf'},
    {'name':'Bản PDF phần đầu trên CDN Chính phủ',
     'url':'https://tphcm.cdnchinhphu.vn/document/2026/4/16/872025nq-hdnd-17763241963391293537169.pdf','kind':'pdf'},
]
ALLOWED_HOSTS = {'tphcm.chinhphu.vn','congbao.hochiminhcity.gov.vn',
                 'www.congbao.hochiminhcity.gov.vn','tphcm.cdnchinhphu.vn'}


def source_registry():
    return {'document_number':'87/2025/NQ-HĐND','province_code':'79','effective_from':'2026-01-01',
        'sources':OFFICIAL_SOURCES,
        'gazette_issues':[f'https://congbao.hochiminhcity.gov.vn/cong-bao/so/{n}-{n+1}/01-03-2026' for n in range(62,86,2)],
        'source_audit_date':'2026-11-17',
        'audit_note':'Portal ghi đang hiệu lực và sơ đồ chưa liệt kê sửa đổi/thay thế tại lần khảo sát. Đây không phải cam kết không có văn bản mới; cần kiểm tra lại khi dùng.',
        'appendices_complete':False,
        'coverage_note':'PDF phần đầu có 98 trang trên CDN, kết thúc bằng chỉ dẫn xem tiếp Công báo 64–65. Toàn bộ nghị quyết trải các số 62–63 đến 84–85; chưa xác minh đủ mọi dòng giá.',
        'auto_import':False,'prices_seeded':False}


def _check_source(source):
    started=monotonic()
    result={**source,'reachable':False,'verified_current_legal_status':False,'appendices_complete':False}
    url=source['url']
    try:
        for redirects in range(4):
            if monotonic()-started>12:
                raise ValueError('Nguồn vượt giới hạn thời gian kiểm tra.')
            parsed=urlsplit(url)
            if parsed.scheme != 'https' or parsed.hostname not in ALLOWED_HOSTS or parsed.port not in (None,443) or parsed.username or parsed.password:
                raise ValueError('Chuyển hướng ra ngoài danh sách nguồn chính thức đã cho phép.')
            with requests.get(url,headers={'User-Agent':'Mozilla/5.0'},stream=True,allow_redirects=False,timeout=(2,3)) as response:
                if response.status_code in {301,302,303,307,308}:
                    url=urljoin(url,response.headers.get('Location',''))
                    continue
                response.raise_for_status()
                data=bytearray()
                for chunk in response.iter_content(65536):
                    data.extend(chunk)
                    if len(data)>16*1024*1024 or monotonic()-started>12:
                        raise ValueError('Nguồn vượt giới hạn kích thước/thời gian kiểm tra.')
                if source['kind']=='pdf':
                    valid=data.startswith(b'%PDF-')
                else:
                    body=bytes(data).decode(response.encoding or 'utf-8',errors='replace')
                    valid='87/2025' in body and ('01/01/2026' in body or '01 tháng 01' in body)
                result.update(reachable=valid,http_status=response.status_code,bytes=len(data),sha256=sha256(data).hexdigest() if valid else None,
                    note='Đọc được nguồn; cần đối chiếu phụ lục và văn bản sửa đổi trước khi xác minh.' if valid else 'Máy chủ trả nội dung không phải tài liệu yêu cầu; dùng tệp chính thức do Admin cung cấp.')
                return result
        raise ValueError('Quá số lần chuyển hướng nguồn.')
    except (requests.RequestException,ValueError) as error:
        result['note']='Chưa tải được nguồn chính thức: '+str(error)[:200]
    finally:
        result['duration_seconds']=round(monotonic()-started,2)
    return result


def check_official_sources():
    # Fixed public hosts only; bounded parallel checks fit the existing API timeout.
    with ThreadPoolExecutor(max_workers=4) as executor:
        results=list(executor.map(_check_source, OFFICIAL_SOURCES))
    return {'items':results,'auto_verified':False,'appendices_complete':False}
