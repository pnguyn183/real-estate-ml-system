"""Live, authenticated status for the always-on catalog screening service."""

import streamlit as st

from homenest.admin.admin_ui import display_time
from homenest.integrations.api_client import ValuationAPIError, integrity_summary
from homenest.auth.session_auth import api_bearer_token, current_identity


@st.fragment(run_every=15)
def render_agent_status(navigate):
    identity = current_identity()
    if not identity or identity.get('role') != 'Admin':
        st.rerun()
        return
    with st.container(key='hn-sidebar-agent'):
        try:
            report = integrity_summary(api_bearer_token())
        except (ValuationAPIError, RuntimeError):
            st.badge('Chưa kết nối kiểm tra tự động', color='red', icon=':material/cloud_off:')
            st.caption('Hệ thống đang thử kết nối lại. Bạn vẫn có thể mở danh sách rà soát.')
        else:
            job = report.get('latest_job') or {}
            status = job.get('status')
            failed = status == 'failed'
            automation = report.get('automation') or {}
            enabled = automation.get('enabled') is True
            if enabled:
                st.badge('Đang khôi phục kiểm tra tự động' if failed else 'Tự động rà soát đang bật',
                         color='orange' if failed else 'green', icon=':material/policy:')
            else:
                st.badge('Chưa xác nhận bật rà soát tự động', color='orange', icon=':material/policy:')
            if status in {'queued', 'running'}:
                st.caption('Đang kiểm tra tin đăng · kết quả sẽ tự cập nhật')
            elif failed:
                st.caption('Lượt kiểm tra chưa hoàn tất. ' +
                           ('Hệ thống sẽ tự thử lại.' if enabled else 'Mở rà soát tin để kiểm tra lại.'))
            elif report.get('stale'):
                st.caption('Có tin mới · ' +
                           ('đang chờ cập nhật kết quả' if enabled else 'cần cập nhật kết quả kiểm tra'))
            elif report.get('generated_at'):
                count = (report.get('summary') or {}).get('groups_pending', 0)
                st.caption(f'{count} nhóm cần xem · {display_time(report["generated_at"])}')
            else:
                st.caption('Tự động kiểm tra tin mới và thay đổi trong danh mục.' if enabled else
                           'Chưa có kết quả. Mở rà soát tin để kiểm tra.')
        st.button('Mở rà soát tin', key='sidebar_agent_open', type='tertiary',
                  icon=':material/arrow_forward:', on_click=navigate, args=('integrity',))
