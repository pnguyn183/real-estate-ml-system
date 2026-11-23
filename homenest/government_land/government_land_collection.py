"""Bounded acquisition of the linked NQ87 Gazette issues; never verifies prices."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hashlib import sha256
from html.parser import HTMLParser
import io
import json
from pathlib import Path
import re
from time import monotonic
from urllib.parse import urljoin, urlsplit

import requests
from pypdf import PdfReader

from homenest.listings.publication_reference_store import LOCAL_TIME

ORIGIN = 'https://congbao.hochiminhcity.gov.vn'
ATTRIBUTES = ORIGIN + '/cong-bao/van-ban/nghi-quyet/so/87-2025-nq-hdnd/ngay/26-12-2025/48983?cbid=48991'
RELATIONS = ORIGIN + '/cong-bao/van-ban/nghi-quyet/so/87-2025-nq-hdnd/ngay/26-12-2025/so-do/48983?cbid=48991'
COUNCIL_INDEX = 'https://hdnd.vn/nghi-quyet/'
ALLOWED_HOSTS = {'congbao.hochiminhcity.gov.vn', 'hdnd.vn'}
# The Gazette returns an error HTML page for the requests default user agent.
# Browser negotiation is required even for its public, unprotected documents.
HEADERS = {'User-Agent':'Mozilla/5.0', 'Accept':'text/html,application/pdf,application/octet-stream;q=0.9,*/*;q=0.8'}


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hrefs=[]
    def handle_starttag(self, tag, attrs):
        value=dict(attrs).get('href')
        if tag=='a' and value:
            self.hrefs.append(value)


def fetch_official(url, *, limit=16*1024*1024, timeout=35):
    """No arbitrary hosts, credentials, redirects, disabled TLS or unbounded reads."""
    started=monotonic()
    for _ in range(4):
        parsed=urlsplit(url)
        if (parsed.scheme!='https' or parsed.hostname not in ALLOWED_HOSTS
                or parsed.port not in (None,443) or parsed.username or parsed.password):
            raise ValueError('Nguồn/chuyển hướng không nằm trong danh sách cơ quan đã kiểm tra.')
        with requests.get(url,headers=HEADERS,stream=True,allow_redirects=False,timeout=(5,10)) as response:
            if response.status_code in {301,302,303,307,308}:
                url=urljoin(url,response.headers.get('Location',''))
                continue
            response.raise_for_status()
            data=bytearray()
            for chunk in response.iter_content(65536):
                data.extend(chunk)
                if len(data)>limit or monotonic()-started>timeout:
                    raise ValueError('Nguồn vượt giới hạn kích thước/thời gian.')
            return bytes(data)
    raise ValueError('Nguồn chuyển hướng quá nhiều lần.')


def discover_issues(html):
    parser=Links(); parser.feed(html)
    found={}
    for href in parser.hrefs:
        parsed=urlsplit(urljoin(ORIGIN,href))
        match=re.fullmatch(r'/cong-bao/so/(\d+)-(\d+)/01-03-2026',parsed.path)
        if match and parsed.hostname=='congbao.hochiminhcity.gov.vn':
            a,b=map(int,match.groups())
            if a in range(62,86,2) and b==a+1:
                found[a]={'issue':f'{a}+{b}','issue_url':ORIGIN+parsed.path}
    # Do not synthesize missing download IDs or issue links.
    return [found[key] for key in sorted(found)]


def discover_pdf(html, issue_url):
    parser=Links(); parser.feed(html)
    links={urljoin(issue_url,href) for href in parser.hrefs
        if re.fullmatch(r'/DKC\.MFiles\.CB/Gazette/DownLoadFileResult/\d+',urlsplit(urljoin(issue_url,href)).path)
        and urlsplit(urljoin(issue_url,href)).hostname=='congbao.hochiminhcity.gov.vn'}
    if len(links)!=1:
        raise ValueError('Không có đúng một liên kết tải cuốn Công báo; cần đối chiếu thủ công.')
    return next(iter(links))


def save_evidence(root, data, suffix):
    """Content-addressed artifacts are immutable and do not overwrite user files."""
    digest=sha256(data).hexdigest()
    path=Path(root)/'sources'/(digest+'.'+suffix)
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():
        if sha256(path.read_bytes()).hexdigest()!=digest:
            raise ValueError('Tệp bằng chứng cùng tên đã bị thay đổi.')
    else:
        with path.open('xb') as stream: stream.write(data)
    return {'sha256':digest,'file':str(path.relative_to(root)).replace('\\','/'),'bytes':len(data)}


def pdf_facts(data):
    if not data.startswith(b'%PDF-'):
        raise ValueError('Máy chủ trả HTML hoặc nội dung không phải PDF.')
    reader=PdfReader(io.BytesIO(data))
    if reader.is_encrypted or not 1<=len(reader.pages)<=1600:
        raise ValueError('PDF mã hóa hoặc vượt giới hạn kiểm kê 1.600 trang.')
    return {'page_count':len(reader.pages)}


def collect_sources(root, *, fetch=fetch_official):
    root=Path(root); root.mkdir(parents=True,exist_ok=True)
    stamp=datetime.now(LOCAL_TIME).isoformat()
    report={'document_number':'87/2025/NQ-HĐND','collected_at':stamp,
        'source_url':ATTRIBUTES,'source_verification':'pending_verification',
        'verified_price_rows':0,'issues':[],'errors':[],'excel_found':False}
    try:
        data=fetch(ATTRIBUTES); html=data.decode('utf-8-sig')
        if '87/2025/NQ' not in html:
            raise ValueError('Trang thuộc tính không trả đúng Nghị quyết 87.')
        report['attributes']=save_evidence(root,data,'html')
        issues=discover_issues(html)
        if len(issues)!=12:
            report['errors'].append({'code':'missing_issue_links','found':len(issues),'expected':12})
    except (requests.RequestException,ValueError,UnicodeError) as error:
        issues=[]; report['errors'].append({'code':'attributes_unavailable','detail':str(error)[:300]})
    def collect_issue(issue):
        result=dict(issue)
        try:
            html_bytes=fetch(issue['issue_url'])
            result['index']=save_evidence(root,html_bytes,'html')
            result['pdf_url']=discover_pdf(html_bytes.decode('utf-8-sig'),issue['issue_url'])
            data=fetch(result['pdf_url'])
            result.update(pdf_facts(data),**save_evidence(root,data,'pdf'),status='downloaded')
        except (requests.RequestException,ValueError,UnicodeError,OSError) as error:
            result.update(status='unavailable',error=str(error)[:300])
        return result
    with ThreadPoolExecutor(max_workers=3) as pool:
        report['issues']=list(pool.map(collect_issue,issues))
    try:
        data=fetch(RELATIONS)
        report['relations']={'url':RELATIONS,**save_evidence(root,data,'html'),
            'legal_status':'requires_admin_check', 'note':'Trang quan hệ phải được đối chiếu với cơ sở pháp luật tại ngày sử dụng; không tự suy không có sửa đổi.'}
    except (requests.RequestException,ValueError,UnicodeError) as error:
        report['errors'].append({'code':'relations_unavailable','detail':str(error)[:300]})
    try:
        data=fetch(COUNCIL_INDEX); html=data.decode('utf-8-sig')
        report['council_index']={'url':COUNCIL_INDEX,**save_evidence(root,data,'html')}
        # Scope the attachment to the NQ87 table row, not another resolution.
        matches=[row for row in re.findall(r'<tr\b[^>]*>.*?</tr>',html,re.S|re.I)
            if '87/2025/NQ' in row and ('26/12/2025' in row or '26-12-2025' in row)]
        if len(matches)!=1: raise ValueError('Không xác định duy nhất hàng Nghị quyết 87 trên cổng HĐND.')
        parser=Links(); parser.feed(matches[0])
        urls={urljoin(COUNCIL_INDEX,href) for href in parser.hrefs if re.fullmatch(r'/nghi-quyet/tai-xuong/\d+/?',href)}
        if len(urls)!=1: raise ValueError('Chưa có liên kết đính kèm HĐND duy nhất.')
        url=next(iter(urls)); data=fetch(url)
        report['council_pdf']={'url':url,**pdf_facts(data),**save_evidence(root,data,'pdf')}
    except (requests.RequestException,ValueError,UnicodeError,OSError) as error:
        report['errors'].append({'code':'council_attachment_unavailable','detail':str(error)[:300]})
    downloaded=[item for item in report['issues'] if item.get('status')=='downloaded']
    report.update(parts_found=len(issues),parts_downloaded=len(downloaded),
        duplicate_pdf_hashes=len({item['sha256'] for item in downloaded})!=len(downloaded),
        gazette_pages=sum(item['page_count'] for item in downloaded),
        all_issue_downloads_present=len(issues)==len(downloaded)==12)
    body=json.dumps(report,ensure_ascii=False,indent=2).encode('utf-8')
    saved=save_evidence(root,body,'json')
    return {**report,'manifest_file':saved['file']}
