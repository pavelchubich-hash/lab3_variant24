"""Tests for Stage 1 asynchronous worker, config, and deferred API."""

import json
import os
import subprocess
import sys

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

HTTPClient = http_client_mod.HTTPClient
TaskWorker = task_worker_mod.TaskWorker

PERSON_ID = 1
CMD_ONE = 101
CMD_TWO = 102
CMD_ERR = 103
EMPTY_COUNT = 0
ONE_ITEM = 1
TWO_ITEMS = 2
ONE_CYCLE = 1
TWO_CYCLES = 2
SHORT_TIMEOUT = 10


def test_config_loader_defaults_and_custom(tmp_path):
    """Verify loading config from file, missing fallback, and validation."""
    missing = str(tmp_path / "missing.json")
    default_cfg = config_loader.load_config(missing)
    assert default_cfg["poll_interval_minutes"] > EMPTY_COUNT

    custom_path = str(tmp_path / "custom.json")
    with open(custom_path, "w", encoding="utf-8") as f:
        json.dump({"poll_interval_minutes": 0.02, "db_filename": "x.db"}, f)
    loaded = config_loader.load_config(custom_path)
    assert loaded["db_filename"] == "x.db"
    assert config_loader.resolve_db_path(loaded).endswith("x.db")
    assert config_loader.resolve_db_path({"db_filename": ":memory:"}) == (
        ":memory:"
    )

    bad_path = str(tmp_path / "bad.json")
    with open(bad_path, "w", encoding="utf-8") as f:
        json.dump({"poll_interval_minutes": 0}, f)
    with pytest.raises(ValueError):
        config_loader.load_config(bad_path)


def test_http_make_command_defers_execution():
    """Verify PUT /public/api/command-make saves task without executing."""
    app = http_server_mod.create_app(storage=pony_storage)
    client = HTTPClient(app=app)
    client.public_api_person_make(PERSON_ID, "127.0.0.1", "Linux", "Test")
    resp = client.public_api_command_make(
        CMD_ONE, "var a = 1;", PERSON_ID, "demo", "done", 0
    )
    assert int(resp["identifier"]) == CMD_ONE
    cmd = pony_storage.get_command_by_id(CMD_ONE)
    assert cmd is not None
    assert cmd[5] == "waiting"
    assert len(pony_storage.get_results_by_command(CMD_ONE)) == EMPTY_COUNT


def test_worker_executes_two_examples_and_error(capsys):
    """Verify worker processes two valid JS examples and one error example."""
    base_dir = os.path.dirname(SRC_DIR)
    with open(
        os.path.join(base_dir, "examples", "input1.js"), "r", encoding="utf-8"
    ) as f1:
        js_one = f1.read()
    with open(
        os.path.join(base_dir, "examples", "input2.js"), "r", encoding="utf-8"
    ) as f2:
        js_two = f2.read()
    with open(
        os.path.join(base_dir, "examples", "invalid_input.js"),
        "r",
        encoding="utf-8",
    ) as fe:
        js_err = fe.read()

    app = http_server_mod.create_app(storage=pony_storage)
    client = HTTPClient(app=app)
    client.public_api_person_make(PERSON_ID, "127.0.0.1", "Windows", "VSCode")
    client.public_api_command_make(CMD_ONE, js_one, PERSON_ID, "ex1")
    client.public_api_command_make(CMD_TWO, js_two, PERSON_ID, "ex2")
    client.public_api_command_make(CMD_ERR, js_err, PERSON_ID, "err")

    cfg = {
        "poll_interval_minutes": 0.001,
        "task_timeout_seconds": SHORT_TIMEOUT,
    }
    worker = TaskWorker(storage=pony_storage, config=cfg)
    worker.run_forever(max_cycles=TWO_CYCLES)

    captured = capsys.readouterr().out
    assert "Polling database" in captured
    assert "updating status to processing" in captured
    assert "succeeded, saving Result and status done" in captured
    assert "failed" in captured
    assert "Queue is empty; waiting" in captured

    assert pony_storage.get_command_by_id(CMD_ONE)[5] == "done"
    assert pony_storage.get_command_by_id(CMD_TWO)[5] == "done"
    assert pony_storage.get_command_by_id(CMD_ERR)[5] == "error"

    res_one = pony_storage.get_results_by_command(CMD_ONE)
    res_two = pony_storage.get_results_by_command(CMD_TWO)
    res_err = pony_storage.get_results_by_command(CMD_ERR)
    assert len(res_one) == ONE_ITEM
    assert "calculateCircleArea" in res_one[0][2]
    assert len(res_two) == ONE_ITEM
    assert "formatUser" in res_two[0][2]
    assert len(res_err) == ONE_ITEM
    assert res_err[0][3] == "error"
    assert "Unclosed block comment" in res_err[0][4]


def test_worker_subprocess_error_and_processing_recovery(monkeypatch):
    """Verify recovery of processing tasks and subprocess error handling."""
    pony_storage.create_person(PERSON_ID, "127.0.0.1", "Linux", "Agent")
    pony_storage.create_command(
        CMD_ONE, "var k = 5;", PERSON_ID, "rec", "processing", 1
    )

    def raise_subproc(*args, **kwargs):
        raise subprocess.SubprocessError("simulated timeout")

    monkeypatch.setattr(subprocess, "run", raise_subproc)
    ok, out, err = task_worker_mod.run_cli_minifier("var k = 5;", 1)
    assert not ok
    assert out == ""
    assert "simulated timeout" in err

    monkeypatch.undo()
    cfg = {
        "poll_interval_minutes": 0.001,
        "task_timeout_seconds": SHORT_TIMEOUT,
    }
    worker = TaskWorker(storage=pony_storage, config=cfg)
    assert worker.process_once()
    assert pony_storage.get_command_by_id(CMD_ONE)[5] == "done"
    assert not worker.process_once()
