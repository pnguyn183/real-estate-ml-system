"""Validated customer contracts. Identity and valuation prices are server owned."""
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from homenest.listings.listing_address import resolve_province, resolve_ward


class Contract(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False, str_strip_whitespace=True)


class SearchFilters(Contract):
    query: str = Field(default='', max_length=200)
    transaction: Literal['all', 'sale', 'rent'] = 'all'
    property_type: str = Field(default='', max_length=80)
    province_code: str = Field(default='', max_length=2)
    ward_code: str = Field(default='', max_length=5)
    rental_period: Literal['month', 'day', 'year'] = 'month'
    min_price: float = Field(default=0, ge=0, le=1e16)
    max_price: float = Field(default=0, ge=0, le=1e16)
    min_area: float = Field(default=0, ge=0, le=1e9)
    max_area: float = Field(default=0, ge=0, le=1e9)
    bedrooms: int = Field(default=0, ge=0, le=100)
    bathrooms: int = Field(default=0, ge=0, le=100)
    order: Literal['newest', 'price_asc', 'price_desc', 'area_asc', 'area_desc'] = 'newest'

    @model_validator(mode='after')
    def coherent(self):
        if self.max_price and self.max_price < self.min_price:
            raise ValueError('Giá tối đa phải lớn hơn hoặc bằng giá tối thiểu.')
        if self.max_area and self.max_area < self.min_area:
            raise ValueError('Diện tích tối đa phải lớn hơn hoặc bằng diện tích tối thiểu.')
        if self.province_code and not resolve_province(self.province_code):
            raise ValueError('Tỉnh/thành không thuộc danh mục địa chỉ.')
        if self.ward_code and not resolve_ward(self.province_code, self.ward_code):
            raise ValueError('Phường/xã không thuộc tỉnh/thành đã chọn.')
        if self.transaction == 'all' and (self.min_price or self.max_price):
            raise ValueError('Chọn mua hoặc thuê trước khi lọc giá để xác định đúng đơn vị.')
        return self


class SavedSearchRequest(Contract):
    name: str = Field(min_length=1, max_length=100)
    filters: SearchFilters


class PreviewRequest(Contract):
    mode: Literal['ml', 'basic', 'micro'] = 'ml'
    subject: dict[str, Any]


class MethodComparisonRequest(Contract):
    subject: dict[str, Any]


class SaveValuationRequest(Contract):
    preview_id: UUID
    request_id: UUID


class ComparisonRequest(Contract):
    listing_ids: list[StrictInt] = Field(min_length=1, max_length=4)
    include_ml: bool = False

    @model_validator(mode='after')
    def unique_ids(self):
        if any(type(value) is not int or value <= 0 for value in self.listing_ids):
            raise ValueError('Mã tin phải là số nguyên dương.')
        if len(set(self.listing_ids)) != len(self.listing_ids):
            raise ValueError('Mỗi tin chỉ được chọn một lần.')
        return self


REPORT_REASONS = {
    'incorrect': 'Thông tin không đúng', 'price': 'Giá bất hợp lý',
    'duplicate': 'Có dấu hiệu đăng trùng', 'images': 'Ảnh không liên quan',
    'inappropriate': 'Nội dung không phù hợp', 'other': 'Lý do khác',
}


class ReportRequest(Contract):
    request_id: UUID
    listing_id: int = Field(gt=0, strict=True)
    category: Literal['incorrect', 'price', 'duplicate', 'images', 'inappropriate', 'other']
    content: str = Field(min_length=10, max_length=2000)


class ContactRequest(Contract):
    request_id: UUID
    listing_id: int | None = Field(default=None, gt=0, strict=True)
    subject: str = Field(min_length=3, max_length=120)
    content: str = Field(min_length=10, max_length=2000)
