"""Pure, source-bound government land lookup. No market gate, LLM or network I/O."""
from decimal import Decimal
import math

from homenest.listings.listing_address import resolve_province, resolve_ward
from homenest.government_land.government_land_import import LAND_TYPES, normalized_text

CONTEXT_FIELDS = {'administrative_system','position_code','depth_m','standard_case','road_surface', 'price_currency'}
LIMITATIONS = [
    'Giá đất Nhà nước là tham chiếu hành chính, không phải trần/sàn giá giao dịch thị trường.',
    'Tra cứu theo điều kiện kê khai; nguồn bảng giá được xác minh không tự xác minh thửa đất của người đăng.',
    'Không đối chiếu tổng giá nhà và đất, căn hộ hoặc tiền thuê trực tiếp với giá đất Nhà nước.',
]


def validate_government_context(value):
    if value is None:
        return {}
    if not isinstance(value, dict) or set(value) - CONTEXT_FIELDS:
        raise ValueError('Bối cảnh tra cứu Nhà nước chứa trường không được hỗ trợ hoặc metadata xác minh.')
    result = dict(value)
    for field, choices in (
        ('administrative_system', {'current_2025','legacy','unknown'}),
        ('position_code', {'VT1','VT2','VT3','VT4'}),
        ('road_surface', {'paved','unpaved'}), ('price_currency', {'VND'}),
    ):
        supplied = result.get(field)
        if supplied is not None and (not isinstance(supplied,str) or supplied not in choices):
            raise ValueError('Lựa chọn vị trí, địa giới hoặc đơn vị giá chưa hợp lệ; cần giá đã quy đổi sang VNĐ.')
    if result.get('standard_case') is not None and type(result['standard_case']) is not bool:
        raise ValueError('Điều kiện áp dụng cần là lựa chọn rõ ràng, không phải trạng thái đã xác minh.')
    if result.get('depth_m') is not None and (
            type(result['depth_m']) not in (int,float) or not math.isfinite(result['depth_m']) or not 0 <= result['depth_m'] <= 1e6):
        raise ValueError('Độ sâu đối chiếu cần là số hữu hạn không âm.')
    return result


def _positive(value):
    try:
        return float(value) if type(value) in (int,float) and math.isfinite(value) and value > 0 else None
    except (OverflowError, ValueError):
        return None


def lookup_government_land(record, snapshot, *, now=None, require_asking_price=True):
    """snapshot is obtained from PublicationReferenceStore inside its transaction."""
    result = {'status':'insufficient_data','price_per_m2':None,'land_type':None,'land_position':None,
        'legal_document':None,'source_url':None,'effective_date':None,'effective_to':None,
        'source_page':None,'rules':[],'missing_fields':[],'warnings':[],
        'explanation':'Chưa có bảng giá đã xác minh, còn hiệu lực và khớp thông tin tài sản.',
        'comparison':{'status':'not_comparable','asking_price_per_m2':None,'ratio':None,'difference_pct':None},
        'location_verification':'declared','admin_review_required':True,'limitations':LIMITATIONS[:],
        'reference_revision':snapshot.get('revision')}
    try:
        context = validate_government_context(record.get('government_context'))
    except ValueError as error:
        result.update(status='invalid_input',explanation=str(error))
        return result
    price = _positive(record.get('price',record.get('price_vnd')))
    area = _positive(record.get('area',record.get('area_m2')))
    if area is None or (require_asking_price and price is None):
        result.update(status='invalid_input',explanation='Giá chào và diện tích phải là số dương hữu hạn.')
        return result
    if price is not None and price < 1_000_000:
        result['warnings'].append('Giá chào đang rất nhỏ theo đơn vị VNĐ; kiểm tra có nhập nhầm triệu/tỷ không. Hệ thống không tự sửa giá.')
        result['comparison']['status']='price_unit_needs_confirmation'
    if record.get('status') == 'Cho thuê' or record.get('transaction') == 'rent' or record.get('type') == 'Căn hộ':
        result.update(status='not_applicable',explanation='Không dùng bảng giá đất để xác minh trực tiếp giá thuê hoặc giá căn hộ.')
        return result
    province = resolve_province(record.get('province_code') or record.get('province'))
    ward = resolve_ward(province.code,record.get('ward_code') or record.get('ward')) if province else None
    named_province = resolve_province(record.get('province')) if record.get('province') else None
    named_ward = resolve_ward(province.code,record.get('ward')) if province and record.get('ward') else None
    if ((province and record.get('province') and (not named_province or named_province.code != province.code))
            or (ward and record.get('ward') and (not named_ward or named_ward.code != ward.code))):
        result['missing_fields'].append('consistent_administrative_address')
    for condition, field in ((not province,'province_code'),(not ward,'ward_code'),
        (not record.get('street'),'street'),(not record.get('segment_from'),'segment_from'),
        (not record.get('segment_to'),'segment_to'),(record.get('land_use') not in LAND_TYPES,'land_use')):
        if condition:
            result['missing_fields'].append(field)
    if context.get('administrative_system') != 'current_2025':
        result['missing_fields'].append('current_administrative_codes')
    if result['missing_fields']:
        result['explanation']='Chưa đủ địa chỉ hiện tại, loại đất hoặc đoạn đường; không tự ánh xạ địa giới cũ hoặc suy vị trí từ tọa độ/số nhà.'
        return result
    government = snapshot.get('government_land') or {}
    if government.get('truncated'):
        result['explanation']='Tập nguồn vượt giới hạn; cần thu hẹp địa chỉ trước khi tra cứu.'
        return result
    documents = {row['id']:row for row in government.get('documents',[]) if row.get('usable') is True}
    candidates = []
    for row in government.get('rows',[]):
        if (row.get('document_id') in documents and row.get('province_code') == province.code
                and row.get('ward_code') == ward.code
                and all(normalized_text(row.get(key)) == normalized_text(record.get(key)) for key in ('street','segment_from','segment_to'))
                and row.get('land_type') == record['land_use']):
            candidates.append(row)
    if not candidates:
        if any(row.get('usable') is False for row in government.get('documents',[])):
            result['explanation']='Tài liệu đã sửa đổi/hết hiệu lực, trạng thái chưa rõ hoặc quá hạn kiểm tra hiệu lực. Cần Admin xác minh lại nguồn.'
        return result
    choices = []
    missing = set()
    for row in candidates:
        document = documents[row['document_id']]
        metadata = document['metadata']
        rules = []
        factor = Decimal(1)
        position = context.get('position_code')
        if row.get('conditions') not in ('','standard'):
            missing.add('unsupported_row_conditions')
            continue
        if metadata['ruleset'] == 'hcm87_standard_nonagricultural_v1':
            if context.get('standard_case') is not True:
                missing.add('standard_case_confirmed')
                continue
            access = record.get('access_type')
            if access == 'frontage':
                determined = 'VT1'
            elif access == 'alley':
                width = _positive(record.get('alley_width_m'))
                if width is None:
                    missing.add('alley_width_m')
                    continue
                determined = 'VT2' if width >= 5 else 'VT3' if width >= 3 else 'VT4'
            else:
                missing.add('access_type')
                continue
            if position is not None and position != determined:
                missing.add('consistent_land_position')
                continue
            position = determined
            if context.get('depth_m') is None:
                missing.add('government_depth_m')
                continue
            if access == 'alley' and context.get('road_surface') not in {'paved','unpaved'}:
                missing.add('government_road_surface')
                continue
            factor = {'VT1':Decimal(1),'VT2':Decimal('.5'),'VT3':Decimal('.4'),'VT4':Decimal('.32')}[position]
            rules.append({'clause':'Điều 4 khoản 2; Điều 6 khoản 1–3',
                'description':'Vị trí theo tiếp giáp thực tế/bề rộng nhỏ nhất của hẻm; VT2=50% VT1, VT3=80% VT2, VT4=80% VT3.',
                'factor':str(factor)})
            if context['depth_m'] >= 100:
                factor *= Decimal('.9')
                rules.append({'clause':'Điều 4 khoản 2 điểm c; Điều 6 khoản 1 điểm c',
                    'description':'Độ sâu được cung cấp từ 100 m trở lên; giảm 10% theo điều kiện văn bản.','factor':'0.9'})
            if access == 'alley' and context.get('road_surface') == 'unpaved':
                factor *= Decimal('.8')
                rules.append({'clause':'Phụ lục I mục 5','description':'Hẻm đất bằng 80% hẻm trải đá/nhựa/bê tông.','factor':'0.8'})
        else:
            if position is None:
                missing.add('position_code')
                continue
            if row['position_code'] != position:
                continue
            rules.append({'clause':row['source_page'],'description':'Đơn giá đúng vị trí được nhập từ dòng tài liệu đã đối chiếu; không tự áp thêm hệ số.','factor':'1'})
        calculated = Decimal(row['price_vnd_per_m2']) * factor
        if not calculated.is_finite() or calculated <= 0:
            continue
        choices.append((row,document,position,float(calculated),rules))
    if len(choices) != 1:
        result['missing_fields']=sorted(missing)
        result['explanation']='Có nhiều phiên bản/dòng cùng khớp, cần Admin xác định đúng dòng áp dụng.' if len(choices)>1 else 'Chưa xác định đủ điều kiện vị trí/độ sâu/quy tắc; không tự áp hệ số hoặc đoán đoạn đường.'
        return result
    row, document, position, unit, rules = choices[0]
    metadata=document['metadata']
    result.update(status='matched',price_per_m2=unit,land_type=row['land_type'],land_position=position,
        legal_document=metadata['document_number'],source_url=metadata['source_url'],
        effective_date=metadata['effective_from'],effective_to=metadata.get('effective_to'),source_page=row['source_page'],
        rules=rules,document_version=document['id'],validity_checked_at=document['validity_checked_at'],
        coverage_note=metadata.get('coverage_note'),administrative_mapping=row['administrative_system'],
        explanation='Tra cứu từ phiên bản bảng giá đã đối chiếu, theo thông tin vị trí người đăng kê khai; chưa xác minh độc lập thửa đất.')
    land_area=_positive(record.get('land_area_m2'))
    if (record.get('type') in {'Đất nền','Đất'} and record.get('status') == 'Bán'
            and record.get('price_scope') == 'land_only' and record.get('area_basis') == 'land'
            and price is not None and price >= 1_000_000 and land_area and math.isclose(land_area,area,rel_tol=1e-9)):
        asking = price / land_area
        ratio = asking / unit
        if math.isfinite(ratio) and math.isfinite(unit*land_area):
            result['comparison']={'status':'comparable_land_basis','asking_price_per_m2':asking,
                'ratio':ratio,'difference_pct':(ratio-1)*100,'land_value_by_table':unit*land_area,
                'market_anomaly':None,'explanation':'Chênh lệch mang tính tham khảo, không kết luận giá thị trường sai hoặc chặn công khai tin.'}
    return result
