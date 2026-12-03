"""Native Streamlit views for explicit government document review and safe previews."""
import base64
from datetime import date
import json
import math
from time import monotonic

import pandas as pd
import streamlit as st

from homenest.integrations import api_client
from homenest.auth.session_auth import api_bearer_token, current_identity
from homenest.listings.listing_address import province_options
from homenest.government_land.government_land_import import (DocumentMetadata, ROW_FIELDS, LAND_TYPES, extract_for_staging)
from homenest.government_land.government_land_price import validate_government_context
from homenest.government_land.government_land_sources import source_registry

ADMIN_BASE='/api/v1/admin/price-agent/government'


def _money(value):
    return f'{value:,.0f}'.replace(',','.')+' ₫' if type(value) in (int,float) and value>0 else 'Chưa có dữ liệu'


def render_government_result(result, *, key='government_land_result'):
    if not isinstance(result,dict):
        return
    with st.container(border=True,key=key):
        st.subheader('Đối chiếu bảng giá đất Nhà nước',anchor=False)
        if result.get('status')=='matched':
            st.info('Có dòng bảng giá phù hợp với điều kiện kê khai. Chưa xác minh độc lập vị trí thửa đất.')
            with st.container(horizontal=True):
                st.metric('Giá đất Nhà nước /m²',_money(result.get('price_per_m2')))
                st.metric('Vị trí theo điều kiện kê khai',str(result.get('land_position') or 'Chưa xác định'))
            st.text('Loại đất: '+LAND_TYPES.get(result.get('land_type'),'Chưa xác định'))
            st.caption(str(result.get('legal_document') or '')+' · Hiệu lực từ '+str(result.get('effective_date') or 'Chưa rõ')
                       + (' đến '+result['effective_to'] if result.get('effective_to') else ''))
            st.caption('Trang/dòng nguồn: '+str(result.get('source_page') or 'Chưa rõ')+' · Kiểm tra hiệu lực: '+str(result.get('validity_checked_at') or 'Chưa có'))
            if result.get('source_url'):
                st.link_button('Mở tài liệu chính thức',result['source_url'],key=key+'_source')
            comparison=result.get('comparison') or {}
            if comparison.get('status')=='comparable_land_basis':
                st.metric('Đơn giá chào bán phần đất /m²',_money(comparison.get('asking_price_per_m2')))
                st.text(f"Giá chào bằng {comparison['ratio']:.2f} lần bảng giá; chênh {comparison['difference_pct']:+.2f}%.")
                st.caption('Chênh lệch này không đồng nghĩa giá đăng bán bất hợp lý. Cần dữ liệu thị trường tương đồng và quyết định Admin.')
            else:
                st.caption('Không tính chênh lệch với tổng giá tài sản do khác cơ sở diện tích/phạm vi giá hoặc tài sản có công trình.')
            with st.expander('Căn cứ tính và giới hạn'):
                for rule in result.get('rules',[]):
                    st.text(rule['clause']+': '+rule['description']+' · hệ số '+rule['factor'])
                st.text(result.get('coverage_note') or 'Chỉ phạm vi dữ liệu đã đối chiếu.')
                for item in result.get('limitations',[]):
                    st.caption(item)
        else:
            (st.warning if result.get('status')=='invalid_input' else st.info)(result.get('explanation') or 'Chưa đủ dữ liệu để tra cứu giá đất Nhà nước.')
            if result.get('missing_fields'):
                labels={'province_code':'tỉnh/thành','ward_code':'phường/xã','street':'tên đường',
                    'segment_from':'mốc đầu đoạn đường','segment_to':'mốc cuối đoạn đường','land_use':'loại đất cụ thể',
                    'current_administrative_codes':'địa chỉ theo catalog hiện tại','position_code':'vị trí theo văn bản',
                    'consistent_administrative_address':'mã và tên địa phương thống nhất theo catalog',
                    'standard_case_confirmed':'điều kiện áp dụng tiêu chuẩn','government_depth_m':'độ sâu theo hồ sơ/lối đi thực tế',
                    'government_road_surface':'bề mặt hẻm','alley_width_m':'bề rộng nhỏ nhất của hẻm',
                    'consistent_land_position':'vị trí khớp điều kiện kê khai','unsupported_row_conditions':'điều kiện đặc thù cần kiểm tra thủ công'}
                st.caption('Cần bổ sung/đối chiếu: '+', '.join(labels.get(field,field) for field in result['missing_fields']))
        for warning in result.get('warnings',[]):
            st.warning(warning)
        st.caption('Giá Nhà nước và giá thị trường là hai kết quả riêng; giá đất Nhà nước chỉ là một căn cứ tham khảo khi xét giá.')


def render_declared_government_fields(defaults,prefix):
    context=defaults.get('government_context') or {}
    context=context if isinstance(context,dict) else {}
    with st.expander('Thông tin để đối chiếu bảng giá đất Nhà nước'):
        st.caption('Bổ sung nếu biết. Đây là thông tin tự khai; để chưa biết khi chưa xác định được đúng đoạn đường hoặc quy tắc vị trí.')
        segment_from=st.text_input('Mốc đầu đoạn đường theo bảng giá',value=defaults.get('segment_from') or '',max_chars=200,key=prefix+'_gov_segment_from')
        segment_to=st.text_input('Mốc cuối đoạn đường theo bảng giá',value=defaults.get('segment_to') or '',max_chars=200,key=prefix+'_gov_segment_to')
        st.caption('Nếu bảng ghi Trọn đường, điền đúng ở cả hai mốc. Không tự lấy hai đường lân cận để đoán đoạn.')
        systems={'current_2025':'Đã chọn địa chỉ theo catalog hiện tại','legacy':'Tôi chỉ biết địa chỉ thuộc địa giới cũ','unknown':'Chưa xác định'}
        system=context.get('administrative_system','unknown')
        system=system if system in systems else 'unknown'
        administrative=st.selectbox('Địa giới của thông tin đối chiếu',list(systems),index=list(systems).index(system),format_func=systems.get,key=prefix+'_gov_admin_system')
        positions=[None,'VT1','VT2','VT3','VT4']
        position=st.selectbox('Vị trí trong bảng giá nếu đã biết',positions,index=positions.index(context.get('position_code')) if context.get('position_code') in positions else 0,
            format_func=lambda v:v or 'Chưa xác định',key=prefix+'_gov_position')
        depth=context.get('depth_m')
        depth=float(depth) if type(depth) in (int,float) and math.isfinite(depth) and depth>=0 else None
        depth=st.number_input('Độ sâu theo mép trong đường/lối đi thực tế (m)',min_value=0.0,value=depth,key=prefix+'_gov_depth',
            help='Cần cách đo theo văn bản và hồ sơ thực tế. Không suy từ tọa độ hoặc tự lấy khoảng cách đường chim bay; thửa đất trải nhiều vùng độ sâu cần kiểm tra thủ công.')
        surfaces=[None,'paved','unpaved']
        surface=st.selectbox('Bề mặt hẻm dùng đối chiếu',surfaces,index=surfaces.index(context.get('road_surface')) if context.get('road_surface') in surfaces else 0,
            format_func=lambda v:{None:'Chưa biết','paved':'Trải đá/nhựa/bê tông','unpaved':'Hẻm đất'}[v],key=prefix+'_gov_surface')
        normal=st.selectbox('Tài sản có thuộc trường hợp áp dụng tiêu chuẩn không?',[None,True,False],
            index=[None,True,False].index(context.get('standard_case')) if type(context.get('standard_case')) is bool else 0,
            format_func=lambda v:'Chưa rõ' if v is None else 'Theo tôi biết, thuộc trường hợp tiêu chuẩn' if v else 'Có điều kiện đặc thù cần đối chiếu riêng',key=prefix+'_gov_standard')
        st.caption('Trường hợp nhiều mặt tiền, hẻm thông nhiều tuyến, khu đất có nhiều vị trí/độ sâu, đất thương mại/công nghiệp sử dụng đặc thù hoặc thời hạn khác cần Admin kiểm tra riêng. Không tự xác nhận tính pháp lý.')
    return {'segment_from':segment_from,'segment_to':segment_to,'government_context':{
        'administrative_system':administrative,'position_code':position,'depth_m':depth,
        'road_surface':surface,'standard_case':normal,'price_currency':'VND'}}


def render_editor_price_check(subject,prefix):
    from homenest.government_land.government_land_api import PriceSubject
    payload={key:value for key,value in subject.items() if key in PriceSubject.model_fields and key!='listing_id'}
    signature=json.dumps(payload,ensure_ascii=True,sort_keys=True,default=str)
    cache_key=prefix+'_government_checked'
    cached=st.session_state.get(cache_key)
    # Check automatically once price, area and ward are filled in, and again whenever they change.
    complete=(type(payload.get('price')) in (int,float) and payload['price']>0 and type(payload.get('area')) in (int,float)
              and payload['area']>0 and bool(payload.get('province_code')) and bool(payload.get('ward_code')))
    automatic=complete and not (cached and cached.get('signature')==signature)
    if not complete:
        st.caption('Nhập giá, diện tích và chọn phường/xã để HomeNest so sánh giá ngay.')
    clicked=st.button('Kiểm tra lại giá' if cached else 'Kiểm tra giá bất động sản',key=prefix+'_government_check')
    if clicked or automatic:
        st.session_state.pop(cache_key,None)
        try:
            identity=current_identity()
            if not identity or identity['role'] not in {'User','Manager'}:
                raise ValueError('Cần phiên khách hàng hợp lệ để kiểm tra giá.')
            validate_government_context(payload.get('government_context'))
            with st.spinner('Đang so sánh giá với thị trường và bảng giá đất…'):
                report=api_client.post('/api/v1/customer/government-price-check',payload,api_bearer_token())
            st.session_state[cache_key]={'signature':signature,'report':report,'created':monotonic()}
        except (ValueError,RuntimeError) as error:
            # Remember the failure for these inputs so a rerun does not call the API again.
            st.session_state[cache_key]={'signature':signature,'error':str(error),'created':monotonic()}
    cached=st.session_state.get(cache_key)
    if cached and cached['signature']==signature and cached.get('error'):
        st.warning('Chưa so sánh được giá: '+cached['error'])
    elif cached and cached['signature']==signature and monotonic()-cached['created']<300:
        report=cached['report']
        render_price_conclusion(report.get('conclusion'),key=prefix+'_conclusion')
        with st.expander('Chi tiết đối chiếu'):
            st.caption('Kết quả tại '+report['checked_at']+'; không thay đổi giá hoặc trạng thái tin của bạn.')
            render_government_result(report['government_price'],key=prefix+'_gov_preview')
            market=report['market_price']
            st.metric('Giá thị trường đã xác minh /m²',_money(market.get('reference_price_per_m2')))
            st.caption(f"Nguồn thị trường độc lập: {market.get('sample_count',0)} mẫu. Chưa đủ mẫu thì không có kết quả giá thị trường để hiển thị.")
    elif cached:
        st.caption('Thông tin đã thay đổi hoặc kết quả đã quá 5 phút. Bấm Kiểm tra lại giá để cập nhật.')


CONCLUSION_STATUS={'ok':('Phù hợp mặt bằng','green'),'warning':('Cần kiểm tra lại','orange'),
                   'unknown':('Chưa đủ dữ liệu','gray')}


def _per_m2(value):
    return _money(value)+'/m²' if type(value) in (int,float) and value>0 else 'Chưa có dữ liệu'


def render_price_conclusion(conclusion,*,key='price_conclusion'):
    """Assessment card: text status label, short verdict, reasons and the reference figures (no icons)."""
    if not isinstance(conclusion,dict):
        return
    label,color=CONCLUSION_STATUS.get(conclusion.get('level'),CONCLUSION_STATUS['unknown'])
    evidence=conclusion.get('evidence') if isinstance(conclusion.get('evidence'),dict) else {}
    with st.container(border=True,key=key):
        with st.container(horizontal=True,vertical_alignment='center'):
            st.markdown('**Kết luận đánh giá giá**')
            st.badge(label,color=color)
        st.markdown(str(conclusion.get('headline') or ''))
        flags=[str(flag) for flag in conclusion.get('flags') or []]
        if flags:
            st.markdown('\n'.join('- '+flag for flag in flags))
        with st.container(horizontal=True):
            st.metric('Đơn giá của bạn',_per_m2(evidence.get('asking_unit_vnd_m2')))
            catalog=evidence.get('catalog') if isinstance(evidence.get('catalog'),dict) else None
            if catalog:
                deviation=catalog.get('deviation_pct')
                st.metric(f"Trung vị {catalog.get('sample_count')} tin trong {catalog.get('scope')}",
                          _per_m2(catalog.get('unit_price_vnd_m2')),
                          delta=f'{deviation:+.0f}% so với trung vị' if type(deviation) in (int,float) else None,
                          delta_color='off',delta_arrow='off')
            land=evidence.get('government_land') if isinstance(evidence.get('government_land'),dict) else None
            if land:
                low,high=land.get('low_vnd_m2'),land.get('high_vnd_m2')
                value=_per_m2(low) if low==high else _money(low)+' – '+_per_m2(high)
                st.metric('Giá đất mặt tiền (bảng giá Nhà nước)',value,
                          help='Theo '+str(land.get('legal_document') or 'văn bản đang hiệu lực')
                               +'. Đây là giá hành chính; giá nhà có công trình thường cao hơn.')
            model=evidence.get('model') if isinstance(evidence.get('model'),dict) else None
            if model:
                st.metric('Ước tính của mô hình',_per_m2(model.get('unit_price_vnd_m2')),
                          help='Chỉ để tham khảo, không dùng làm căn cứ duyệt tin.')
        for point in conclusion.get('points') or []:
            text=str(point)
            if not text.startswith(('Đơn giá bạn nhập','So với','Trung vị','Giá đất ở mặt tiền','Mô hình định giá')):
                st.caption(text)
        if conclusion.get('note'):
            st.caption(str(conclusion['note']))


def _request(path,payload=None):
    return api_client.get(ADMIN_BASE+path,api_bearer_token()) if payload is None else api_client.post(ADMIN_BASE+path,payload,api_bearer_token())


def _download(path):
    import requests
    try:
        response=requests.get(api_client.api_base_url()+ADMIN_BASE+path,
            headers={'Authorization':'Bearer '+api_bearer_token()},timeout=(3,30))
        response.raise_for_status()
        return response.content
    except requests.RequestException as error:
        raise ValueError('Chưa tải được tài liệu từ API; hãy kiểm tra phiên và thử lại.') from error


def _raw_row(row):
    values={key:row.get(key,'') for key in ROW_FIELDS}
    values.update(price=str(row['price_vnd_per_m2']),unit='VND/m2')
    return values


def render_government_admin():
    with st.expander('Bảng giá đất Nhà nước · Tài liệu và phiên bản',icon=':material/account_balance:'):
        identity=current_identity()
        if not identity or identity['role']!='Admin':
            st.error('Chỉ quản trị viên được quản lý nguồn giá.')
            return
        registry=source_registry()
        st.caption(registry['coverage_note'])
        for index,source in enumerate(registry['sources']):
            st.link_button(source['name'],source['url'],key='gov_official_link_'+str(index))
        if st.button('Kiểm tra truy cập nguồn chính thức',key='gov_check_sources'):
            try:
                with st.spinner('Đang kiểm tra các địa chỉ chính thức; không tự nhập hoặc xác minh giá…'):
                    checked=_request('/sources/check',{})
                for item in checked['items']:
                    (st.info if item['reachable'] else st.warning)(item['name']+': '+item['note'])
            except (RuntimeError,ValueError) as error:
                st.error(str(error))
        st.caption('Tài liệu tải được chỉ là đầu vào. PDF/OCR chưa được tự coi là bảng giá hoàn chỉnh hoặc nguồn đã xác minh.')
        st.subheader('Nhập tài liệu để đối chiếu',anchor=False)
        provinces={unit.code:unit.name for unit in province_options()}
        province=st.selectbox('Địa phương của bảng giá',list(provinces),index=list(provinces).index('79'),format_func=provinces.get,key='gov_import_province')
        number=st.text_input('Số văn bản',value='87/2025/NQ-HĐND',max_chars=120,key='gov_document_number')
        title=st.text_input('Tên bảng giá / phạm vi phụ lục',value='Bảng giá đất năm 2026 – phạm vi tài liệu được cung cấp',max_chars=300,key='gov_document_title')
        source=st.text_input('URL nguồn chính thức',value=registry['sources'][0]['url'],max_chars=2000,key='gov_document_source')
        issued=st.date_input('Ngày ban hành',value=date(2025,12,26),key='gov_document_issued')
        effective=st.date_input('Hiệu lực từ',value=date(2026,1,1),key='gov_document_effective')
        until=st.date_input('Hiệu lực đến nếu văn bản quy định',value=None,key='gov_document_until')
        rules=st.selectbox('Cách xác định đơn giá', ['explicit_positions','hcm87_standard_nonagricultural_v1'],
            format_func=lambda v:'Dòng giá đúng từng vị trí, không tự áp hệ số' if v=='explicit_positions' else 'NQ87 TP.HCM: VT1 + quy tắc đất phi nông nghiệp tiêu chuẩn',key='gov_document_rules')
        coverage=st.text_area('Phạm vi đã có / phụ lục còn thiếu',value='Chỉ các dòng được nhập và đối chiếu; chưa xác nhận toàn bộ địa phương.',max_chars=2000,key='gov_document_coverage')
        upload=st.file_uploader('Tài liệu chính thức hoặc bảng chuẩn hóa',type=['pdf','xlsx','csv','json'],max_upload_size=16,key='gov_document_upload')
        if st.button('Trích xuất và lưu bản chờ đối chiếu',disabled=upload is None,key='gov_document_stage'):
            try:
                metadata={'document_number':number,'title':title,'province_code':province,
                    'issued_on':issued.isoformat(),'effective_from':effective.isoformat(),
                    'effective_to':until.isoformat() if until else None,'source_url':source,'ruleset':rules,'coverage_note':coverage}
                result=_request('/documents',{'filename':upload.name,'content_base64':base64.b64encode(upload.getvalue()).decode(), 'metadata':metadata})
                st.session_state.gov_selected_document=result['document']['id']
                st.success('Đã lưu bản chờ đối chiếu. Chưa dùng tài liệu này để tra cứu hoặc kiểm duyệt.')
            except (ValueError,RuntimeError) as error:
                st.error(str(error))
        try:
            listing=_request('/documents')
            items={row['id']:row for row in listing['items']}
            if not items:
                st.info('Chưa có tài liệu. Nhập PDF/XLSX/CSV để bắt đầu; hệ thống không tạo sẵn giá giả.')
                return
            if st.session_state.get('gov_selected_document') not in items:
                st.session_state.gov_selected_document=next(iter(items))
            identifier=st.selectbox('Phiên bản tài liệu',list(items),format_func=lambda v:items[v]['metadata']['document_number']+' · '+items[v]['status']+' · '+items[v]['created_at'],key='gov_selected_document')
            document=_request('/documents/'+identifier)['document']
            extraction=document['extraction']
            st.caption(f"Trạng thái: {document['status']} · {extraction['row_count']} dòng chuẩn hóa · {extraction['page_count']} trang PDF · SHA-256 {document['sha256']}")
            for issue in extraction.get('issues',[]):
                st.warning(issue)
            st.text('Phạm vi: '+str(document['metadata'].get('coverage_note') or 'Chưa ghi nhận'))
            verification=document.get('verification') or {}
            if verification:
                st.caption('Kiểm tra hiệu lực gần nhất: '+str(verification.get('checked_at'))+' · '+str(verification.get('legal_status')))
                st.text('Ghi nhận đối chiếu: '+str(verification.get('note') or 'Chưa có'))
                if verification.get('source_url'):
                    st.link_button('Căn cứ kiểm tra hiệu lực đã lưu',verification['source_url'],key='gov_saved_validity_source')
            with st.container(horizontal=True):
                if st.button('Chuẩn bị workbook đối chiếu',key='gov_prepare_workbook'):
                    st.download_button('Tải XLSX gồm mẫu giá và chữ trích xuất',_download('/documents/'+identifier+'/workbook'),file_name='government-review-'+identifier+'.xlsx',key='gov_download_workbook',on_click='ignore')
                if st.button('Chuẩn bị tài liệu gốc',key='gov_prepare_original'):
                    suffix=document['filename'].rsplit('.',1)[-1]
                    st.download_button('Tải bản gốc để đối chiếu',_download('/documents/'+identifier+'/source'),file_name='government-source-'+identifier+'.'+suffix,key='gov_download_original',on_click='ignore')
            if document['status']=='staged':
                raw=[_raw_row(row) for row in extraction['rows']]
                st.caption('Đối chiếu từng dòng với trang gốc. Đơn vị VND/m2 hoặc 1000VND/m2 bắt buộc; không đoán giá từ chữ OCR.')
                if len(raw)<=200:
                    frame=st.data_editor(pd.DataFrame(raw,columns=ROW_FIELDS),num_rows='dynamic',hide_index=True,width='stretch',key='gov_rows_'+identifier,
                        column_config={'price':'Giá nguyên bản','unit':'Đơn vị','ward_code':'Mã phường/xã hiện tại','source_page':'Trang/dòng nguồn','conditions':'Điều kiện đặc thù'})
                    if st.button('Lưu các dòng đã chuẩn hóa',key='gov_save_rows'):
                        values=frame.astype(object).where(pd.notna(frame),None).to_dict('records')
                        _request('/documents/'+identifier+'/rows',{'expected_checksum':document['checksum'],'rows':values})
                        st.rerun()
                else:
                    st.caption('Bảng trên 200 dòng: dùng workbook đối chiếu rồi nạp lại bảng chuẩn hóa.')
                mapped=st.file_uploader('Bảng đã chuẩn hóa cho tài liệu này',type=['xlsx','csv','json'],max_upload_size=16,key='gov_mapped_upload_'+identifier)
                if st.button('Nạp bảng đã đối chiếu',disabled=mapped is None,key='gov_map_workbook'):
                    parsed=extract_for_staging(mapped.getvalue(),mapped.name,DocumentMetadata(**document['metadata']))
                    if not parsed['rows'] or parsed['issues']:
                        raise ValueError('; '.join(parsed['issues']) or 'Chưa có dòng giá chuẩn hóa.')
                    _request('/documents/'+identifier+'/rows',{'expected_checksum':document['checksum'],'rows':[_raw_row(row) for row in parsed['rows']]})
                    st.rerun()
                confirmations={}
                for field,label in [('document_verified','Đã đối chiếu đúng tài liệu và nguồn chính thức'),
                    ('rows_verified','Đã đối chiếu từng dòng, trang nguồn và đơn vị'),('rules_verified','Đã kiểm tra quy tắc và các trường hợp ngoại lệ'),
                    ('administrative_mapping_verified','Đã kiểm tra mã địa giới và căn cứ ánh xạ cũ/mới'),('validity_verified','Đã kiểm tra hiệu lực cùng văn bản sửa đổi/thay thế tại thời điểm này')]:
                    confirmations[field]=st.checkbox(label,key='gov_confirm_'+field+'_'+identifier)
                validity_url=st.text_input('Nguồn kiểm tra hiệu lực/sửa đổi',value=registry['sources'][1]['url'],key='gov_validity_url_'+identifier)
                validity_note=st.text_area('Kết quả đối chiếu hiệu lực và phụ lục',max_chars=2000,key='gov_validity_note_'+identifier)
                replace=st.multiselect('Chủ động thay thế các phiên bản đang dùng nếu cùng phạm vi',[key for key,item in items.items() if item['status']=='active'],format_func=lambda v:items[v]['metadata']['title']+' · '+v,key='gov_replaces_'+identifier)
                if st.button('Xác minh và kích hoạt phiên bản',disabled=not all(confirmations.values()),key='gov_activate'):
                    _request('/documents/'+identifier+'/activate',{'expected_checksum':document['checksum'], 'expected_revision':listing['reference_revision'],
                        'confirmations':confirmations,'validity_source_url':validity_url,'validity_note':validity_note,'replace_ids':replace})
                    st.rerun()
            elif document['status']=='active':
                st.caption('Giữ nguyên dòng giá/bản gốc. Cập nhật giá bằng phiên bản mới; kiểm tra hiệu lực lại tối đa mỗi 30 ngày.')
                status=st.selectbox('Kết quả kiểm tra hiệu lực hiện tại',['current','amended','repealed','unknown'],
                    format_func={'current':'Còn hiệu lực theo nguồn đã kiểm tra','amended':'Có sửa đổi, chưa đối chiếu lại dòng giá','repealed':'Đã hết hiệu lực/bị thay thế','unknown':'Chưa xác định'}.get,key='gov_active_validity')
                validity_url=st.text_input('URL căn cứ hiệu lực',value=registry['sources'][1]['url'],key='gov_active_validity_url')
                note=st.text_area('Ghi nhận việc kiểm tra hiệu lực',max_chars=2000,key='gov_active_validity_note')
                if st.button('Lưu kết quả kiểm tra hiệu lực',key='gov_review_validity'):
                    _request('/documents/'+identifier+'/validity',{'expected_revision':listing['reference_revision'],'legal_status':status,'source_url':validity_url,'note':note})
                    st.rerun()
        except (ValueError,RuntimeError) as error:
            st.error(str(error))
