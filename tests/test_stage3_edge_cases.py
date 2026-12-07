"""Additional unit and entrypoint tests for 100 percent branch coverage."""

import json
import os
import runpy
import sys
from wsgiref.simple_server import WSGIServer
import pytest

SRC_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"
)
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

config_loader = __import__("config_loader")
http_client_mod = __import__("http_client")
http_server_mod = __import__("http_server")
pony_storage = __import__("pony_storage")
task_worker_mod = __import__("task_worker")
xml_utils = __import__("xml_utils")

HTTPClient = http_client_mod.HTTPClient

PERSON_ONE = 1
PERSON_TWO = 2
CMD_ID = 50
CMD_SECOND = 51
MISSING_ID = 8888
FIXED_TIME = 1700000000
EXPECTED_TWO = 2
EXPECTED_ONE = 1
EMPTY_LEN = 0
HTTP_NOT_ACCEPTABLE = 406
HTTP_UNSUPPORTED_MEDIA = 415


def test_pony_storage_updates():
    """Verify PonyORM create and update operations for person and command."""
    pony_storage.create_person(
        PERSON_ONE, "127.0.0.1", "Linux", "UA1", created=FIXED_TIME
    )
    pony_storage.create_person(
        PERSON_ONE, "10.0.0.2", "Windows", "UA2", created=FIXED_TIME
    )
    assert len(pony_storage.get_persons()) == EXPECTED_ONE

    pony_storage.create_command(
        CMD_ID, "var x=1;", PERSON_TWO, "t1", "waiting", 0, created=FIXED_TIME
    )
    pony_storage.create_command(
        CMD_ID, "var x=2;", PERSON_TWO, "t2", "waiting", 1, created=FIXED_TIME
    )
    assert len(pony_storage.get_all_commands()) == EXPECTED_ONE


def test_pony_storage_deletes_and_missing():
    """Verify PonyORM result creation, cascade deletes, and missing keys."""
    pony_storage.create_command(
        CMD_ID, "var x=2;", PERSON_TWO, "t2", "waiting", 1, created=FIXED_TIME
    )
    with pytest.raises(ValueError):
        pony_storage.create_result(
            None, "x", "done", "none", MISSING_ID, created=FIXED_TIME
        )

    rid = pony_storage.create_result(
        CMD_ID, "var a=2;", "done", "none", CMD_ID, created=FIXED_TIME
    )
    assert rid == CMD_ID
    assert len(pony_storage.get_all_results()) == EXPECTED_ONE
    assert not pony_storage.update_command_status(MISSING_ID, "done")
    assert not pony_storage.delete_command(MISSING_ID)
    assert not pony_storage.delete_person(MISSING_ID)
    assert pony_storage.delete_person(PERSON_TWO)


def test_pony_storage_command_delete_with_results():
    """Verify deleting a command removes associated result records."""
    pony_storage.create_person(PERSON_ONE, "127.0.0.1", "Linux", "UA")
    pony_storage.create_command(
        CMD_SECOND, "var b = 3;", PERSON_ONE, "tag", "waiting", 0
    )
    pony_storage.create_result(None, "var b=3;", "done", "none", CMD_SECOND)
    assert pony_storage.delete_command(CMD_SECOND)
    assert len(pony_storage.get_results_by_command(CMD_SECOND)) == EMPTY_LEN


def test_xml_and_client_edge_cases(monkeypatch):
    """Verify XML empty parsing, WSGI header errors, and SSE edge cases."""
    assert xml_utils.parse_xml_to_dict("   ") == {}
    assert xml_utils.parse_xml_items("  ", "item") == []

    app = http_server_mod.create_app(storage=pony_storage)
    wsgi_client = HTTPClient(app=app)
    s415, _, _ = wsgi_client.request(
        "POST",
        "/public/api/person-scan",
        override_headers={"Accept": "application/xml"},
    )
    assert s415 == HTTP_UNSUPPORTED_MEDIA

    s406_post, _, _ = wsgi_client.request(
        "POST",
        "/public/api/person-scan",
        override_headers={
            "Content-Type": "application/xml",
            "Accept": "text/plain",
        },
    )
    assert s406_post == HTTP_NOT_ACCEPTABLE

    monkeypatch.setattr(
        wsgi_client,
        "subscribe_command_events",
        lambda cid: iter([("status", {"status": ""}), ("status", {})]),
    )
    statuses = wsgi_client.wait_for_command_completion(CMD_ID)
    assert statuses == []


def test_sse_full_stream_and_xml_scans():
    """Verify full WSGI SSE stream iteration and XML command/report scans."""
    app = http_server_mod.create_app(storage=pony_storage)
    wsgi_client = HTTPClient(app=app)
    wsgi_events = list(wsgi_client.subscribe_command_events(MISSING_ID))
    assert len(wsgi_events) == EXPECTED_ONE

    pony_storage.create_person(PERSON_ONE, "127.0.0.1", "Linux", "UA")
    pony_storage.create_command(
        CMD_ID, "var c = 4;", PERSON_ONE, "tag", "done", 1
    )
    pony_storage.create_result(None, "var c=4;", "done", "none", CMD_ID)
    cmds = wsgi_client.public_api_command_scan(PERSON_ONE)
    assert len(cmds) == EXPECTED_ONE
    assert len(wsgi_client.public_api_report_scan()) == EXPECTED_ONE


def test_server_and_worker_entrypoints(monkeypatch, tmp_path):
    """Verify __main__ entrypoints and KeyboardInterrupt shutdown handling."""
    cfg_path = str(tmp_path / "entry_cfg.json")
    db_path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "entry_ignored.db"
    )
    with open(cfg_path, "w", encoding="utf-8") as cfg_f:
        json.dump(
            {
                "host": "127.0.0.1",
                "port": 0,
                "db_filename": ":memory:",
                "poll_interval_minutes": 0.01,
            },
            cfg_f,
        )
    monkeypatch.setattr(config_loader, "DEFAULT_CONFIG_PATH", cfg_path)

    def raise_interrupt(*args, **kwargs):
        raise KeyboardInterrupt()

    monkeypatch.setattr(WSGIServer, "serve_forever", raise_interrupt)
    runpy.run_path(
        os.path.join(SRC_DIR, "http_server.py"), run_name="__main__"
    )

    monkeypatch.setattr(
        pony_storage, "get_pending_commands", raise_interrupt
    )
    runpy.run_path(
        os.path.join(SRC_DIR, "task_worker.py"), run_name="__main__"
    )
    assert not os.path.exists(db_path)
