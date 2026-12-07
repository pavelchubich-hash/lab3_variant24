"""Tests for Stage 2 Server-Sent Events and async HTTP client method."""

import os
import sys
import threading
import pytest

SRC_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"
)
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

http_client_mod = __import__("http_client")
http_server_mod = __import__("http_server")
pony_storage = __import__("pony_storage")
task_worker_mod = __import__("task_worker")

HTTPClient = http_client_mod.HTTPClient
TaskWorker = task_worker_mod.TaskWorker

PERSON_ID = 10
CMD_OK = 201
CMD_FAIL = 202
CMD_WSGI = 203
CMD_MISSING = 999
CMD_NO_RES = 204
AUTO_PORT = 0
PORT_INDEX = 1
ONE_EVENT = 1
HTTP_NOT_ACCEPTABLE = 406
SHORT_POLL = 0.001
SHORT_TIMEOUT = 10


def _start_test_server_and_worker(cfg: dict):
    """Start ThreadedWSGIServer and TaskWorker daemon threads."""
    app = http_server_mod.create_app(storage=pony_storage, config=cfg)
    server = http_server_mod.create_wsgi_server(
        app, host="127.0.0.1", port=AUTO_PORT
    )
    port = server.server_address[PORT_INDEX]
    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()

    worker = TaskWorker(storage=pony_storage, config=cfg)
    wrk_thread = threading.Thread(target=worker.run_forever, daemon=True)
    wrk_thread.start()
    return server, worker, port, app


def _stop_server_and_worker(server, worker):
    """Stop worker and shut down WSGI server cleanly."""
    worker.stop()
    server.shutdown()
    server.server_close()


def test_async_client_sse_over_network():
    """Verify execute_command_async over live HTTP and SSE stream."""
    cfg = {
        "poll_interval_minutes": SHORT_POLL,
        "task_timeout_seconds": SHORT_TIMEOUT,
        "sse_poll_interval_seconds": 0.02,
        "sse_timeout_seconds": 5.0,
    }
    server, worker, port, _ = _start_test_server_and_worker(cfg)
    try:
        base_url = "http://127.0.0.1:" + str(port)
        client = HTTPClient(base_url=base_url)
        client.public_api_person_make(
            PERSON_ID, "127.0.0.1", "Windows", "SSEClient"
        )
        ok_res = client.execute_command_async(
            CMD_OK,
            "/* info */ function mul(a, b) { return a * b; }",
            PERSON_ID,
            tags="sse,ok",
        )
        assert ok_res["command_status"] == "done"
        assert ok_res["status"] == "done"
        assert "function mul(a,b)" in ok_res["result"]
        assert "done" in ok_res["events"]

        err_res = client.execute_command_async(
            CMD_FAIL, "/* unclosed", PERSON_ID, tags="sse,err"
        )
        assert err_res["command_status"] == "error"
        assert err_res["status"] == "error"
        assert "Unclosed block comment" in err_res["exception"]

        full_events = list(client.subscribe_command_events(CMD_OK))
        assert len(full_events) == ONE_EVENT
    finally:
        _stop_server_and_worker(server, worker)


def test_async_client_sse_over_wsgi():
    """Verify execute_command_async via in-process WSGI app and worker."""
    cfg = {
        "poll_interval_minutes": SHORT_POLL,
        "task_timeout_seconds": SHORT_TIMEOUT,
        "sse_poll_interval_seconds": 0.02,
        "sse_timeout_seconds": 5.0,
    }
    app = http_server_mod.create_app(storage=pony_storage, config=cfg)
    worker = TaskWorker(storage=pony_storage, config=cfg)
    wrk_thread = threading.Thread(target=worker.run_forever, daemon=True)
    wrk_thread.start()
    try:
        client = HTTPClient(app=app)
        client.public_api_person_make(
            PERSON_ID, "127.0.0.1", "Linux", "WSGI"
        )
        res = client.execute_command_async(
            CMD_WSGI, "var total = 1 + 2;", PERSON_ID, tags="wsgi"
        )
        assert res["command_status"] == "done"
        assert "var total=1+2;" in res["result"]
    finally:
        worker.stop()
        wrk_thread.join(timeout=2)


def test_sse_header_validation_and_missing():
    """Verify SSE 406 headers and missing command error handling."""
    cfg = {
        "poll_interval_minutes": SHORT_POLL,
        "task_timeout_seconds": SHORT_TIMEOUT,
        "sse_poll_interval_seconds": 0.02,
        "sse_timeout_seconds": 0.06,
    }
    app = http_server_mod.create_app(storage=pony_storage, config=cfg)
    wsgi_client = HTTPClient(app=app)

    status_406, _, _ = wsgi_client.request(
        "GET",
        "/public/api/command-events/" + str(CMD_MISSING),
        override_headers={"Accept": "text/html"},
    )
    assert status_406 == HTTP_NOT_ACCEPTABLE

    with pytest.raises(RuntimeError):
        list(
            wsgi_client.subscribe_command_events(
                CMD_MISSING, headers={"Accept": "text/html"}
            )
        )

    with pytest.raises(ValueError):
        wsgi_client.wait_for_command_completion(CMD_MISSING)


def test_sse_timeout_and_missing_result(monkeypatch):
    """Verify SSE wait timeout and missing result error handling."""
    cfg = {
        "poll_interval_minutes": SHORT_POLL,
        "task_timeout_seconds": SHORT_TIMEOUT,
        "sse_poll_interval_seconds": 0.02,
        "sse_timeout_seconds": 0.06,
    }
    app = http_server_mod.create_app(storage=pony_storage, config=cfg)
    wsgi_client = HTTPClient(app=app)
    wsgi_client.public_api_person_make(PERSON_ID, "127.0.0.1", "Linux", "UA")
    wsgi_client.public_api_command_make(
        CMD_NO_RES, "var x = 1;", PERSON_ID, "t"
    )
    with pytest.raises(TimeoutError):
        wsgi_client.wait_for_command_completion(CMD_NO_RES)

    monkeypatch.setattr(
        wsgi_client, "wait_for_command_completion", lambda cid: ["done"]
    )
    with pytest.raises(RuntimeError):
        wsgi_client.execute_command_async(
            CMD_NO_RES, "var x = 1;", PERSON_ID, "t"
        )


def test_sse_network_http_error_and_parser_edge_cases():
    """Verify SSE HTTP error over network and parser blank-line handling."""
    assert http_client_mod.parse_sse_frame(["other: ignore"]) is None
    parsed = list(
        http_client_mod.iter_sse_events(
            [
                b"\n",
                b"event: status\r\n",
                b'data: {"status": ""}\r\n\r\n',
            ]
        )
    )
    assert len(parsed) == ONE_EVENT
    assert parsed[0][0] == "status"

    cfg = {
        "poll_interval_minutes": SHORT_POLL,
        "task_timeout_seconds": SHORT_TIMEOUT,
        "sse_poll_interval_seconds": 0.02,
        "sse_timeout_seconds": 0.2,
    }
    app = http_server_mod.create_app(storage=pony_storage, config=cfg)
    server = http_server_mod.create_wsgi_server(
        app, host="127.0.0.1", port=AUTO_PORT
    )
    port = server.server_address[PORT_INDEX]
    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()
    try:
        net_client = HTTPClient(base_url="http://127.0.0.1:" + str(port))
        with pytest.raises(RuntimeError):
            list(
                net_client.subscribe_command_events(
                    CMD_MISSING, headers={"Accept": "text/html"}
                )
            )
    finally:
        server.shutdown()
        server.server_close()
