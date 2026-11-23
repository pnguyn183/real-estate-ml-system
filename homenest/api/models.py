"""Request bodies accepted by the HomeNest API."""

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator
from homenest.auth.registration_profile import (
    normalize_registration_phone,
    normalize_registration_city,
    normalize_registration_purpose,
    normalize_registration_bio)
from homenest.recommendations.recommendation_preferences import normalize_recommendation_preferences


class BatchRequest(BaseModel):
    subjects: list[dict[str, Any]] = Field(min_length=1, max_length=500)


class MicroLocationValuationRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    subject: dict[str, Any] = Field(min_length=1, max_length=32)


class MicroLocationListingReference(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    listing_id: int = Field(gt=0)


class MicroLocationCompareRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    left: MicroLocationListingReference
    right: MicroLocationListingReference


class MicroLocationEvidenceRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    features: dict[str, Any] = Field(min_length=1, max_length=18)
    sources: dict[str, dict[str, Any]] = Field(min_length=1, max_length=18)


class PriceReviewRecheckRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_fingerprint: str = Field(min_length=1, max_length=128)


class NationalPriceImportRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    filename: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=20 * 1024 * 1024)
    apply: bool = False
    verify_sources: bool = False


class ListingReviewDecisionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    case_id: str = Field(pattern=r'^[0-9a-f]{24}$')
    fingerprint: str = Field(pattern=r'^[0-9a-f]{64}$')
    decision: Literal['confirmed_duplicate', 'different_properties', 'needs_verification']
    note: str = Field(default='', max_length=2000)


class AccountCredentialsRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    email: str = Field(min_length=3, max_length=254)
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=12, max_length=128)


class RegisterRequest(AccountCredentialsRequest):
    phone: str
    city: str
    purpose: str
    bio: str

    @field_validator('phone', 'city', 'purpose', 'bio', mode='before')
    @classmethod
    def complete_profile(cls, value, info):
        normalizers = {
            'phone': normalize_registration_phone,
            'city': normalize_registration_city,
            'purpose': normalize_registration_purpose,
            'bio': normalize_registration_bio,
        }
        return normalizers[info.field_name](value)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class BrowserSessionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    # Validate all credential shapes uniformly as 401, including missing/null.
    browser_session: Any = None


class AdminCreateUserRequest(AccountCredentialsRequest):
    model_config = ConfigDict(extra='forbid')


class AdminUpdateUserRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    full_name: str = Field(min_length=1, max_length=120)
    phone: str = Field(default='', max_length=30)
    bio: str = Field(default='', max_length=2000)
    admin_note: str = Field(default='', max_length=2000)


class AdminStatusRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    is_active: StrictBool
    reason: str = Field(default='', max_length=1000)


class AdminPasswordRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    password: str = Field(min_length=12, max_length=128)
    reason: str = Field(min_length=1, max_length=1000)


class ProfileRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    full_name: str = Field(min_length=1, max_length=120)
    phone: str = Field(default='', max_length=30)
    bio: str = Field(default='', max_length=2000)
    contact_email: str = Field(default='', max_length=254)


class AccountSettingsRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    full_name: str = Field(min_length=1, max_length=120)
    phone: str = Field(default='', max_length=30)
    contact_email: str = Field(default='', max_length=254)
    bio: str = Field(default='', max_length=2000)
    city: str = ''
    purpose: str = ''
    default_listing_status: Literal['Bán', 'Cho thuê'] = 'Bán'
    page_size: int = 9
    header_background: Literal['default', 'cover', 'solid'] = 'cover'
    recommendation_preferences: dict[str, Any] = Field(default_factory=dict)

    @field_validator('recommendation_preferences', mode='before')
    @classmethod
    def valid_recommendation_preferences(cls, value):
        if value is None:
            raise ValueError('Tùy chọn gợi ý phải là một đối tượng dữ liệu hợp lệ.')
        return normalize_recommendation_preferences(value)

    @field_validator('city', 'purpose', mode='before')
    @classmethod
    def optional_signup_profile(cls, value, info):
        if isinstance(value, str):
            value = value.strip()
            if not value:
                return ''
        normalizer = normalize_registration_city if info.field_name == 'city' else normalize_registration_purpose
        return normalizer(value)

    @field_validator('page_size')
    @classmethod
    def supported_page_size(cls, value):
        if value not in {9, 18, 27}:
            raise ValueError('Số tin mỗi trang phải là 9, 18 hoặc 27.')
        return value


class AccountSessionConfirmation(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    current_password: str = Field(min_length=1, max_length=128)


class AccountPasswordRequest(AccountSessionConfirmation):
    new_password: str = Field(min_length=12, max_length=128)
