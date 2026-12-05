"""Dispatch only member pages. Existing admin, authentication and other pages stay in app.py."""
import streamlit as st

from homenest.integrations.api_client import ValuationAPIError
from homenest.data.storage import DataStoreError
from homenest.portal.repositories.store import PortalError
from homenest.portal.services.catalog import public_catalog, listing_payload
from homenest.portal.dashboard_view import render_dashboard
from homenest.portal.explore_view import render_explore
from homenest.portal.property_detail_view import render_detail
from homenest.portal.comparison_view import render_comparison
from homenest.portal.my_listings_view import render_my_listings
from homenest.portal.valuation_view import render_valuation
from homenest.portal.valuation_history_view import render_history
from homenest.portal.saved_search_view import render_saved_searches
from homenest.portal.notification_view import render_notifications
from homenest.portal.contact_view import render_contact
from homenest.portal.report_view import render_report


def render_favorites(records, ui):
    ui.heading('Tin yêu thích', 'Những tin bạn quan tâm đang được công khai.', 'bookmarks')
    items = [listing_payload(row) for row in public_catalog(records) if row.get('id') in st.session_state.get('favorites', [])]
    if items:
        ui.render_grid(items, 'saved')
    else:
        st.info('Chưa có tin yêu thích đang công khai. Chọn Lưu tin khi khám phá bất động sản.')


PAGES = {'overview': render_dashboard, 'explore': render_explore, 'detail': render_detail,
    'comparison': render_comparison, 'favorites': render_favorites, 'mine': render_my_listings,
    'valuation': render_valuation, 'valuation_history': render_history, 'saved_searches': render_saved_searches,
    'notifications': render_notifications, 'contact': render_contact, 'messages': render_contact,
    'report_listing': render_report}


def render_customer_page(view, records, ui):
    if view not in PAGES:
        return False
    try:
        PAGES[view](records, ui)
    except (ValuationAPIError, PortalError, DataStoreError, OSError, RuntimeError) as error:
        st.error(str(error), icon=':material/error_outline:')
        st.caption('Dữ liệu chưa tải hoặc lưu thành công. Bạn có thể thử lại khi dịch vụ sẵn sàng.')
    return True
