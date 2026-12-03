"""Member pages that are not part of the customer portal package."""
from statistics import median

import pandas as pd
import streamlit as st

from homenest.portal.services.catalog import public_catalog
from homenest.auth.account_settings import render_account_settings
from homenest.pages.design_view import render_design_page
from homenest.pages.services_view import render_services_page
from homenest.ui.components import heading, money
from homenest.ui.navigation import logout, navigate
from homenest.ui.theme import icon, PROPERTY_TYPES


def render_profile():
    render_account_settings(on_logout=logout)


def render_market_overview(properties):
    heading("Mặt bằng giá", "Tham khảo giá chào bán theo khu vực từ các tin hiện có trong HomeNest.",
            "monitoring")
    sale = [
        prop for prop in properties
        if prop.get("status") == "Bán"
        and prop.get("price", 0) > 0
        and prop.get("area", 0) > 0
        and prop.get("location")
    ]
    rates = [prop["price"] / prop["area"] for prop in sale]
    locations = pd.DataFrame([
        {
            "Khu vực": prop["location"],
            "Số tin": 1,
            "Giá chào (₫)": prop["price"],
            "Đơn giá (triệu ₫/m²)": prop["price"] / prop["area"] / 1e6,
        }
        for prop in sale
    ])
    with st.container(horizontal=True, key="hn-market-kpis"):
        st.metric("Tin bán hợp lệ", len(sale), border=True)
        st.metric("Khu vực có dữ liệu", locations["Khu vực"].nunique() if not locations.empty else 0,
                  border=True)
        st.metric("Trung vị đơn giá", money(median(rates), True) if rates else "—", border=True)
    if locations.empty:
        st.info("Chưa có tin bán đủ giá và diện tích để tổng hợp.", icon=icon("query_stats"))
    else:
        summary = locations.groupby("Khu vực", as_index=False).agg(
            **{
                "Số tin": ("Khu vực", "size"),
                "Trung vị đơn giá (triệu ₫/m²)": ("Đơn giá (triệu ₫/m²)", "median"),
                "Giá chào thấp nhất (₫)": ("Giá chào (₫)", "min"),
                "Giá chào cao nhất (₫)": ("Giá chào (₫)", "max"),
            }
        ).sort_values("Trung vị đơn giá (triệu ₫/m²)", ascending=False)
        left, right = st.columns([1.15, 0.85])
        with left, st.container(border=True, key="hn-market-chart"):
            st.subheader("Đơn giá theo khu vực")
            st.caption("Trung vị giá chào bán trên mỗi m², triệu đồng.")
            chart_data = summary[["Khu vực", "Trung vị đơn giá (triệu ₫/m²)"]]
            st.bar_chart(chart_data, x="Khu vực", y="Trung vị đơn giá (triệu ₫/m²)",
                         horizontal=True, height=340)
        with right, st.container(border=True, key="hn-market-table"):
            st.subheader("So sánh nhanh")
            st.dataframe(
                summary,
                hide_index=True,
                width="stretch",
                column_config={
                    "Trung vị đơn giá (triệu ₫/m²)": st.column_config.NumberColumn(format="%.1f"),
                    "Giá chào thấp nhất (₫)": st.column_config.NumberColumn(format="%,.0f"),
                    "Giá chào cao nhất (₫)": st.column_config.NumberColumn(format="%,.0f"),
                },
            )
    st.caption("Đây là thống kê mô tả từ giá chào trong danh mục hiện tại, không phải giá giao dịch hoặc báo giá được thẩm định.")
    st.button("Tự định giá một bất động sản", icon=icon("query_stats"),
              type="primary", key="market_to_valuation",
              on_click=navigate, args=("valuation",))


def render_services():
    render_services_page(public_catalog(st.session_state.properties), navigate=navigate,
                         on_batch=open_services_batch)


def open_services_batch():
    if st.session_state.get("role") != "Manager":
        return
    st.session_state._open_batch_from_services = True
    navigate("valuation")


def open_property_category(category):
    st.session_state.search_type = category
    st.session_state._cp_apply_filters = {'property_type': category}
    st.session_state.search_page = 1
    navigate("explore")


def render_design_catalog(properties):
    render_design_page(properties, property_types=PROPERTY_TYPES,
                       on_category=open_property_category, navigate=navigate)
