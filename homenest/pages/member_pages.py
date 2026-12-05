"""Member pages that are not part of the customer portal package."""
from homenest.auth.account_settings import render_account_settings
from homenest.ui.navigation import logout


def render_profile():
    render_account_settings(on_logout=logout)
