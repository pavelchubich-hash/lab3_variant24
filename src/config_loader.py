"""Configuration loader for web application and background worker."""

import json
import os

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CONFIG_PATH = os.path.join(PROJECT_ROOT, "config.json")
ZERO_INTERVAL = 0
MEMORY_DB_NAME = ":memory:"

DEFAULT_CONFIG = {
    "host": "127.0.0.1",
    "port": 8024,
    "db_filename": "lab3.db",
    "poll_interval_minutes": 0.05,
    "task_timeout_seconds": 10,
    "sse_poll_interval_seconds": 0.05,
    "sse_timeout_seconds": 15,
}


def load_config(config_path: str = DEFAULT_CONFIG_PATH) -> dict:
    """Load application configuration from JSON file with defaults."""
    config = dict(DEFAULT_CONFIG)
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as cfg_file:
            loaded = json.load(cfg_file)
        config.update(loaded)
    if config["poll_interval_minutes"] <= ZERO_INTERVAL:
        raise ValueError("poll_interval_minutes must be positive")
    return config


def resolve_db_path(config: dict) -> str:
    """Resolve database file path relative to project root."""
    db_name = config["db_filename"]
    if db_name == MEMORY_DB_NAME or os.path.isabs(db_name):
        return db_name
    return os.path.join(PROJECT_ROOT, db_name)
