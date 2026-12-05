"""Store readers for pages: a storage failure stops the page with a clear message."""
import streamlit as st

from homenest.data.gateway import load_properties as _gateway_load_properties
from homenest.data.storage import (DataStoreError, load_forum_posts as _storage_load_forum_posts,
                                   load_messages as _storage_load_messages,
                                   load_users as _storage_load_users)


def _load_store(loader):
    try:
        return loader()
    except DataStoreError as error:
        st.error(str(error), icon=":material/error_outline:")
        st.stop()


_load_properties, _load_users = _gateway_load_properties, _storage_load_users


_load_messages, _load_forum_posts = _storage_load_messages, _storage_load_forum_posts


def load_properties():
    return _load_store(_load_properties)


def load_users():
    return _load_store(_load_users)


def load_messages():
    return _load_store(_load_messages)


def load_forum_posts():
    return _load_store(_load_forum_posts)
