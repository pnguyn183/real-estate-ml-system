"""Thin admin page adapters over the admin dashboard module."""
from homenest.admin import admin_dashboard
from homenest.listings.listing_integrity_view import render_listing_integrity
from homenest.ui.data import load_messages
from homenest.ui.navigation import navigate, open_detail, refresh_properties


def render_admin_overview(properties):
    admin_dashboard.render_overview(properties, navigate=navigate, refresh=refresh_properties,
                                    messages=load_messages())


def render_duplicates(properties):
    render_listing_integrity(open_detail=open_detail)


def render_reports(properties):
    admin_dashboard.render_reports(properties)


def render_settings(properties):
    admin_dashboard.render_settings(properties, navigate=navigate, refresh=refresh_properties)
