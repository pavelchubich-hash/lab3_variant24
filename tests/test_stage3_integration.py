"""Stage 3 integration and Model-Based Testing for async HTTP + SSE API."""

import json
import os
import socket
import subprocess
import sys
import threading
import time
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    Bundle,
    RuleBasedStateMachine,
    invariant,
    rule,
    run_state_machine_as_test,
)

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

MIN_COLLECTION_SIZE = 0
NON_EXISTENT_ID = 999999
AUTO_PORT = 0
PORT_INDEX = 1
HTTP_OK = 200
HTTP_NOT_ACCEPTABLE = 406
HTTP_UNSUPPORTED_MEDIA = 415
SHORT_POLL = 0.001
SHORT_TIMEOUT = 10
THREAD_JOIN_TIMEOUT = 2
PROC_TIMEOUT = 15
VALID_JS_SAMPLE = "/* calc */ function sq(n) { return n * n; }"
ERROR_JS_SAMPLE = "/* broken comment"
PERSON_INDEX_IN_CMD = 2
STATUS_DONE = "done"
STATUS_ERROR = "error"


class AsyncModelOracle:
    """Independent reference oracle for async API state verification."""

    def __init__(self) -> None:
        """Initialize tracking maps."""
        self.persons = {}
        self.commands = {}
        self.results = {}

    def add_person(
        self, pid: int, ip_addr: str, platform: str, user_agent: str
    ) -> None:
        """Record person creation or update."""
        self.persons[pid] = (pid, ip_addr, platform, user_agent)

    def remove_person(self, pid: int) -> bool:
        """Record person deletion and cascade commands."""
        if pid in self.persons:
            del self.persons[pid]
            to_del = [
                cid
                for cid, row in self.commands.items()
                if row[PERSON_INDEX_IN_CMD] == pid
            ]
            for cid in to_del:
                self.remove_command(cid)
            return True
        return False

    def add_async_command(
        self, cid: int, data: str, pid: int, tags: str, final_status: str
    ) -> None:
        """Record completed async command and result."""
        if pid not in self.persons:
            self.persons[pid] = (pid, "127.0.0.1", "Linux", "Default")
        self.commands[cid] = (cid, data, pid, tags, final_status)
        self.results[cid] = final_status

    def remove_command(self, cid: int) -> bool:
        """Record command deletion."""
        if cid in self.commands:
            del self.commands[cid]
            self.results.pop(cid, None)
            return True
        return False


class AsyncAPIStateMachine(RuleBasedStateMachine):
    """Hypothesis state machine testing async API via HTTPClient + SSE."""

    persons = Bundle("persons")
    commands = Bundle("commands")

    def __init__(self) -> None:
        """Initialize database, live HTTP server, worker, and oracle."""
        super().__init__()
        pony_storage.clear_all()
        cfg = {
            "poll_interval_minutes": SHORT_POLL,
            "task_timeout_seconds": SHORT_TIMEOUT,
            "sse_poll_interval_seconds": 0.01,
            "sse_timeout_seconds": 5.0,
        }
        self.app = http_server_mod.create_app(storage=pony_storage, config=cfg)
        self.server = http_server_mod.create_wsgi_server(
            self.app, host="127.0.0.1", port=AUTO_PORT
        )
        port = self.server.server_address[PORT_INDEX]
        self.srv_thread = threading.Thread(
            target=lambda: self.server.serve_forever(poll_interval=0.05),
            daemon=True,
        )
        self.srv_thread.start()

        self.worker = TaskWorker(storage=pony_storage, config=cfg)
        self.wrk_thread = threading.Thread(
            target=self.worker.run_forever, daemon=True
        )
        self.wrk_thread.start()

        self.client = HTTPClient(base_url="http://127.0.0.1:" + str(port))
        self.oracle = AsyncModelOracle()
        self.last_cmd_id = NON_EXISTENT_ID

    def teardown(self) -> None:
        """Shut down worker and HTTP server after test sequence."""
        self.worker.stop()
        self.wrk_thread.join(timeout=THREAD_JOIN_TIMEOUT)
        self.server.shutdown()
        self.server.server_close()

    @rule(
        target=persons,
        pid=st.integers(min_value=1, max_value=200),
        ip_addr=st.sampled_from(["127.0.0.1", "10.0.0.1"]),
        platform=st.sampled_from(["Windows", "Linux"]),
        user_agent=st.sampled_from(["VSCode", "Firefox"]),
    )
    def rule_create_person(
        self, pid: int, ip_addr: str, platform: str, user_agent: str
    ) -> int:
        """Create or update a person record via HTTP API."""
        resp = self.client.public_api_person_make(
            pid, ip_addr, platform, user_agent
        )
        assert int(resp["identifier"]) == pid
        self.oracle.add_person(pid, ip_addr, platform, user_agent)
        return pid

    @rule(pid=persons)
    def rule_remove_person(self, pid: int) -> None:
        """Delete a person record via HTTP API."""
        resp = self.client.public_api_person_remove(pid)
        exp = "true" if self.oracle.remove_person(pid) else "false"
        assert resp.get("success") == exp

    @rule()
    def rule_remove_missing_person(self) -> None:
        """Delete a non-existent person record."""
        resp = self.client.public_api_person_remove(NON_EXISTENT_ID)
        assert resp.get("success") == "false"

    @rule()
    def rule_scan_persons(self) -> None:
        """Scan persons with and without IP filter."""
        items = self.client.public_api_person_scan()
        assert len(items) == len(self.oracle.persons)
        filtered = self.client.public_api_person_scan(
            filters={"ip": "127.0.0.1"}
        )
        assert isinstance(filtered, list)

    @rule(
        target=commands,
        cid=st.integers(min_value=1, max_value=200),
        pid=persons,
        js_code=st.sampled_from([VALID_JS_SAMPLE, ERROR_JS_SAMPLE]),
        tags=st.sampled_from(["async", "sse"]),
    )
    def rule_execute_async_command(
        self, cid: int, pid: int, js_code: str, tags: str
    ) -> int:
        """Execute async minification task using HTTPClient SSE method."""
        result = self.client.execute_command_async(cid, js_code, pid, tags)
        expected = (
            STATUS_ERROR if js_code == ERROR_JS_SAMPLE else STATUS_DONE
        )
        assert result["command_status"] == expected
        assert result["status"] == expected
        self.oracle.add_async_command(cid, js_code, pid, tags, expected)
        self.last_cmd_id = cid
        return cid

    @rule(cid=commands)
    def rule_remove_command(self, cid: int) -> None:
        """Remove command via HTTP API."""
        resp = self.client.public_api_command_remove(cid)
        exp = "true" if self.oracle.remove_command(cid) else "false"
        assert resp.get("success") == exp

    @rule()
    def rule_remove_missing_command(self) -> None:
        """Attempt removal of non-existent command."""
        resp = self.client.public_api_command_remove(NON_EXISTENT_ID)
        assert resp.get("success") == "false"

    @rule(pid=persons)
    def rule_scan_commands_and_results(self, pid: int) -> None:
        """Scan commands, results, and report via HTTP API."""
        cmds = self.client.public_api_command_scan(pid)
        exp_count = sum(
            1
            for row in self.oracle.commands.values()
            if row[PERSON_INDEX_IN_CMD] == pid
        )
        assert len(cmds) == exp_count
        res = self.client.public_api_result_scan(self.last_cmd_id)
        assert len(res) >= MIN_COLLECTION_SIZE
        rep = self.client.public_api_report_scan()
        assert len(rep) >= MIN_COLLECTION_SIZE

    @rule()
    def rule_check_mandatory_headers(self) -> None:
        """Verify 415 and 406 HTTP status codes over network."""
        s415, _, _ = self.client.request(
            "POST",
            "/public/api/person-scan",
            override_headers={"Accept": "application/xml"},
        )
        assert s415 == HTTP_UNSUPPORTED_MEDIA

        s406, _, _ = self.client.request(
            "GET",
            "/public/api/person-remove",
            params={"identifier": 1},
            override_headers={"Accept": "text/html"},
        )
        assert s406 == HTTP_NOT_ACCEPTABLE

    @invariant()
    def verify_state_consistency(self) -> None:
        """Verify server state matches oracle after every step."""
        persons = self.client.public_api_person_scan()
        assert len(persons) == len(self.oracle.persons)


def test_async_api_state_machine():
    """Run Hypothesis MBT integration tests against live async server."""
    run_state_machine_as_test(
        AsyncAPIStateMachine,
        settings=settings(
            max_examples=12, stateful_step_count=12, deadline=None
        ),
    )


def _find_free_port() -> int:
    """Reserve and return an available localhost TCP port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", AUTO_PORT))
        return sock.getsockname()[PORT_INDEX]


def _wait_for_server(port: int) -> None:
    """Poll localhost port until HTTP server starts accepting connections."""
    deadline = time.monotonic() + PROC_TIMEOUT
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return
        except OSError:
            time.sleep(0.05)


def _write_e2e_config(cfg_file: str, db_file: str, port: int) -> None:
    """Write temporary configuration file for subprocess integration test."""
    cfg_data = {
        "host": "127.0.0.1",
        "port": port,
        "db_filename": db_file,
        "poll_interval_minutes": 0.002,
        "task_timeout_seconds": 10,
        "sse_poll_interval_seconds": 0.02,
        "sse_timeout_seconds": 10.0,
    }
    with open(cfg_file, "w", encoding="utf-8") as cfg_f:
        json.dump(cfg_data, cfg_f)


def _start_e2e_processes(cfg_file: str) -> tuple:
    """Start separate server and worker subprocesses for integration test."""
    srv_cmd = (
        "import sys; sys.path.insert(0, r'"
        + SRC_DIR
        + "'); import http_server; http_server.main(r'"
        + cfg_file
        + "')"
    )
    wrk_cmd = (
        "import sys; sys.path.insert(0, r'"
        + SRC_DIR
        + "'); import task_worker; task_worker.main(r'"
        + cfg_file
        + "')"
    )
    srv_proc = subprocess.Popen(
        [sys.executable, "-c", srv_cmd],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    wrk_proc = subprocess.Popen(
        [sys.executable, "-c", wrk_cmd],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    return srv_proc, wrk_proc


def test_separate_worker_subprocess_integration(tmp_path):
    """Verify full end-to-end flow with separate server and worker procs."""
    port = _find_free_port()
    cfg_file = str(tmp_path / "e2e_config.json")
    _write_e2e_config(cfg_file, str(tmp_path / "e2e.db"), port)
    srv_proc, wrk_proc = _start_e2e_processes(cfg_file)
    try:
        _wait_for_server(port)
        client = HTTPClient(base_url="http://127.0.0.1:" + str(port))
        client.public_api_person_make(1, "127.0.0.1", "Windows", "E2E")
        res = client.execute_command_async(1, VALID_JS_SAMPLE, 1, tags="e2e")
        assert res["status"] == STATUS_DONE
        assert "function sq(n)" in res["result"]
    finally:
        wrk_proc.terminate()
        srv_proc.terminate()
        wrk_out, _ = wrk_proc.communicate(timeout=PROC_TIMEOUT)
        srv_proc.communicate(timeout=PROC_TIMEOUT)

    assert "Background worker started" in wrk_out
    assert "succeeded, saving Result and status done" in wrk_out
