"""Patch a name the HomeNest API imported, in every API module that uses it.

The API is split over several modules (homenest/api/*), each holding its own reference to
helpers such as AccountStore or load_properties. ``patch_api('AccountStore', return_value=s)``
replaces all of them with one shared mock, like ``patch('api.AccountStore')`` did when the
API was a single file. Works as a context manager or with ``start()`` / ``stop()``.
"""
import importlib
from unittest.mock import MagicMock, patch

API_MODULES = ('homenest.api.deps', 'homenest.api.accounts', 'homenest.api.admin',
               'homenest.api.valuation', 'homenest.api.app')


class patch_api:
    def __init__(self, name, new=None, **kwargs):
        self.name = name
        self.mock = new if new is not None else MagicMock(**kwargs)
        self._patchers = []

    def start(self):
        for module_name in API_MODULES:
            module = importlib.import_module(module_name)
            if hasattr(module, self.name):
                patcher = patch.object(module, self.name, self.mock)
                patcher.start()
                self._patchers.append(patcher)
        if not self._patchers:
            raise AttributeError(f'No HomeNest API module uses {self.name!r}')
        return self.mock

    def stop(self):
        while self._patchers:
            self._patchers.pop().stop()

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()
        return False


def monkeypatch_api(monkeypatch, name, value):
    """pytest counterpart of ``patch_api``: set ``name`` in every API module that uses it."""
    found = False
    for module_name in API_MODULES:
        module = importlib.import_module(module_name)
        if hasattr(module, name):
            monkeypatch.setattr(module, name, value)
            found = True
    if not found:
        raise AttributeError(f'No HomeNest API module uses {name!r}')
