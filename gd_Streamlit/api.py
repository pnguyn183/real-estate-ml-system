"""Entry point for `uvicorn api:app`. The API itself lives in `homenest/api/`.

- homenest/api/app.py        application, middleware, error handling, /health
- homenest/api/accounts.py   sign-up, sign-in, sessions, own account settings
- homenest/api/admin.py      user administration, catalogue review
- homenest/api/valuation.py  valuations, ML status, micro-location, price review
- homenest/api/deps.py       who is calling (current_principal) and role checks
- homenest/api/models.py     request bodies
"""
from homenest.api.app import app, application_lifespan, health  # noqa: F401
from homenest.api.deps import actor_id, current_principal, require_roles  # noqa: F401
from homenest.api.admin import admin_external_data_status, read_external_import_status  # noqa: F401
