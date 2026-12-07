"""Pytest fixtures and shared test database setup."""

import os
import sys
import tempfile
import pytest

SRC_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"
)
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

pony_storage = __import__("pony_storage")


def ensure_test_database() -> str:
    """Bind PonyORM to shared temporary SQLite database if unbound."""
    db_path = os.path.join(tempfile.gettempdir(), "lab3_variant24_test.db")
    pony_storage.init_database(db_path)
    return db_path


@pytest.fixture(autouse=True)
def clean_database():
    """Ensure clean database tables before each test."""
    ensure_test_database()
    pony_storage.clear_all()
    yield
    pony_storage.clear_all()
