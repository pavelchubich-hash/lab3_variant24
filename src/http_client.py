"""HTTP API Client with Server-Sent Events support for Variant 24."""

import io
import json
import urllib.error
import urllib.parse
import urllib.request

import xml_utils

XML_MIME = "application/xml"
SSE_MIME = "text/event-stream"
STATUS_OK = 200
HTTP_ERROR_MIN = 400
DEFAULT_PORT = 8024
DEFAULT_HOST = "127.0.0.1"
EMPTY_BYTES_LEN = 0
SPLIT_ONCE = 1
INDEX_BODY = 2
INDEX_STATUS = 0
LAST_ITEM_INDEX = -1
SSE_EVENT_PREFIX = "event:"
SSE_DATA_PREFIX = "data:"
DEFAULT_SSE_EVENT = "message"
STATUS_WAITING = "waiting"
STATUS_DONE = "done"
STATUS_ERROR = "error"
STATUS_NOT_FOUND = "not_found"
SSE_EVENT_TIMEOUT = "timeout"
DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def build_wsgi_env(
    method: str, path: str, query: str, headers: dict
) -> dict:
    """Construct WSGI environment dictionary for Bottle app calls."""
    env = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "wsgi.input": io.BytesIO(b""),
        "wsgi.errors": io.StringIO(),
        "SERVER_NAME": DEFAULT_HOST,
        "SERVER_PORT": str(DEFAULT_PORT),
        "wsgi.version": (1, 0),
        "wsgi.url_scheme": "http",
        "CONTENT_LENGTH": str(EMPTY_BYTES_LEN),
    }
    for key, val in headers.items():
        k_upper = key.upper().replace("-", "_")
        env_key = (
            "CONTENT_TYPE"
            if k_upper == "CONTENT_TYPE"
            else "HTTP_" + k_upper
        )
        env[env_key] = val
    return env


def execute_wsgi_call(
    app, method: str, path: str, query: str, headers: dict
) -> tuple:
    """Execute in-process WSGI call against Bottle application."""
    captured = {}

    def start_response(status, response_headers, exc_info=None):
        captured["status"] = int(status.split()[INDEX_STATUS])
        captured["headers"] = dict(response_headers)

    env = build_wsgi_env(method, path, query, headers)
    body_chunks = app(env, start_response)
    body_text = b"".join(body_chunks).decode("utf-8")
    status_code = captured.get("status", STATUS_OK)
    res_headers = captured.get("headers", {})
    return status_code, res_headers, body_text


def execute_network_call(
    base_url: str, method: str, path: str, query: str, headers: dict
) -> tuple:
    """Execute real HTTP network call via urllib."""
    url = base_url + path
    if query:
        url = url + "?" + query
    req = urllib.request.Request(url, method=method, headers=headers)
    try:
        with DIRECT_OPENER.open(req) as resp:
            status = resp.status
            resp_headers = dict(resp.getheaders())
            body_text = resp.read().decode("utf-8")
            return status, resp_headers, body_text
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers), err.read().decode("utf-8")


def parse_sse_frame(lines: list):
    """Parse collected SSE frame lines into (event_name, payload_dict)."""
    event_name = DEFAULT_SSE_EVENT
    data_parts = []
    for line in lines:
        if line.startswith(SSE_EVENT_PREFIX):
            event_name = line[len(SSE_EVENT_PREFIX):].strip()
        elif line.startswith(SSE_DATA_PREFIX):
            data_parts.append(line[len(SSE_DATA_PREFIX):].strip())
    if len(data_parts) == EMPTY_BYTES_LEN:
        return None
    raw_json = "\n".join(data_parts)
    return (event_name, json.loads(raw_json))


def iter_sse_events(byte_chunks):
    """Yield parsed (event_name, payload) pairs from raw byte chunks."""
    buffer = ""
    current_lines = []
    for chunk in byte_chunks:
        buffer = buffer + chunk.decode("utf-8")
        while "\n" in buffer:
            line, buffer = buffer.split("\n", SPLIT_ONCE)
            clean = line.rstrip("\r")
            if len(clean) == EMPTY_BYTES_LEN:
                frame = parse_sse_frame(current_lines)
                current_lines = []
                if frame is not None:
                    yield frame
            else:
                current_lines.append(clean)


def stream_wsgi_sse(app, path: str, headers: dict):
    """Stream Server-Sent Events from an in-process WSGI Bottle app."""
    captured = {}

    def start_response(status, response_headers, exc_info=None):
        captured["status"] = int(status.split()[INDEX_STATUS])

    env = build_wsgi_env("GET", path, "", headers)
    chunks = app(env, start_response)
    status_code = captured.get("status", STATUS_OK)
    if status_code >= HTTP_ERROR_MIN:
        raise RuntimeError(
            "SSE request failed with status " + str(status_code)
        )
    for frame in iter_sse_events(chunks):
        yield frame


def stream_network_sse(base_url: str, path: str, headers: dict):
    """Open HTTP SSE connection and yield parsed (event, payload) pairs."""
    url = base_url + path
    req = urllib.request.Request(url, method="GET", headers=headers)
    try:
        with DIRECT_OPENER.open(req) as resp:
            for frame in iter_sse_events(resp):
                yield frame
    except urllib.error.HTTPError as err:
        raise RuntimeError(
            "SSE request failed with status " + str(err.code)
        ) from err


class HTTPClient:
    """Client for interacting with synchronous and async HTTP API."""

    def __init__(self, base_url: str = None, app=None) -> None:
        """Initialize client with either base URL or Bottle app."""
        if base_url:
            self.base_url = base_url.rstrip("/")
        else:
            self.base_url = (
                "http://" + DEFAULT_HOST + ":" + str(DEFAULT_PORT)
            )
        self.app = app
        self.headers = {"Content-Type": XML_MIME, "Accept": XML_MIME}

    def request(
        self,
        method: str,
        path: str,
        params: dict = None,
        override_headers: dict = None,
    ) -> tuple:
        """Perform request and return status, headers, and body."""
        headers = dict(self.headers)
        if override_headers is not None:
            headers = override_headers
        q_str = urllib.parse.urlencode(params) if params else ""
        if self.app is not None:
            return execute_wsgi_call(self.app, method, path, q_str, headers)
        return execute_network_call(
            self.base_url, method, path, q_str, headers
        )

    def public_api_person_make(
        self,
        identifier: int,
        ip: str,
        platform: str,
        user_agent: str,
        headers: dict = None,
    ) -> dict:
        """Call PUT /public/api/person-make/:identifier."""
        path = "/public/api/person-make/" + str(identifier)
        params = {"ip": ip, "platform": platform, "user_agent": user_agent}
        res = self.request(
            "PUT", path, params=params, override_headers=headers
        )
        return xml_utils.parse_xml_to_dict(res[INDEX_BODY])

    def public_api_person_remove(
        self, identifier: int, headers: dict = None
    ) -> dict:
        """Call GET /public/api/person-remove."""
        path = "/public/api/person-remove"
        params = {"identifier": identifier}
        res = self.request(
            "GET", path, params=params, override_headers=headers
        )
        return xml_utils.parse_xml_to_dict(res[INDEX_BODY])

    def public_api_person_scan(
        self, filters: dict = None, headers: dict = None
    ) -> list:
        """Call POST /public/api/person-scan."""
        path = "/public/api/person-scan"
        res = self.request(
            "POST", path, params=filters, override_headers=headers
        )
        return xml_utils.parse_xml_items(res[INDEX_BODY], "person")

    def public_api_command_make(
        self,
        identifier: int,
        data: str,
        person: int,
        tags: str,
        status: str = STATUS_WAITING,
        triggered: int = 0,
        **kwargs,
    ) -> dict:
        """Call PUT /public/api/command-make/:identifier."""
        headers = kwargs.get("headers")
        path = "/public/api/command-make/" + str(identifier)
        params = {
            "data": data,
            "person": person,
            "tags": tags,
            "status": status,
            "triggered": triggered,
        }
        res = self.request(
            "PUT", path, params=params, override_headers=headers
        )
        return xml_utils.parse_xml_to_dict(res[INDEX_BODY])

    def public_api_command_remove(
        self, identifier: int, headers: dict = None
    ) -> dict:
        """Call GET /public/api/command-remove."""
        path = "/public/api/command-remove"
        params = {"identifier": identifier}
        res = self.request(
            "GET", path, params=params, override_headers=headers
        )
        return xml_utils.parse_xml_to_dict(res[INDEX_BODY])

    def public_api_command_scan(
        self, person: int, filters: dict = None, headers: dict = None
    ) -> list:
        """Call POST /public/api/command-scan/:person."""
        path = "/public/api/command-scan/" + str(person)
        res = self.request(
            "POST", path, params=filters, override_headers=headers
        )
        return xml_utils.parse_xml_items(res[INDEX_BODY], "command")

    def public_api_result_scan(
        self, command: int, filters: dict = None, headers: dict = None
    ) -> list:
        """Call POST /public/api/result-scan/:command."""
        path = "/public/api/result-scan/" + str(command)
        res = self.request(
            "POST", path, params=filters, override_headers=headers
        )
        return xml_utils.parse_xml_items(res[INDEX_BODY], "result")

    def public_api_report_scan(self, headers: dict = None) -> list:
        """Call POST /public/api/report-scan."""
        path = "/public/api/report-scan"
        res = self.request("POST", path, override_headers=headers)
        return xml_utils.parse_xml_items(res[INDEX_BODY], "item")

    def subscribe_command_events(
        self, identifier: int, headers: dict = None
    ):
        """Subscribe to SSE status updates for a command."""
        path = "/public/api/command-events/" + str(identifier)
        sse_headers = (
            dict(headers) if headers is not None else {"Accept": SSE_MIME}
        )
        if self.app is not None:
            return stream_wsgi_sse(self.app, path, sse_headers)
        return stream_network_sse(self.base_url, path, sse_headers)

    def wait_for_command_completion(self, identifier: int) -> list:
        """Wait via Server-Sent Events until command reaches final state."""
        observed_statuses = []
        for event_name, payload in self.subscribe_command_events(identifier):
            status_val = payload.get("status", "")
            if status_val:
                observed_statuses.append(status_val)
            if event_name == SSE_EVENT_TIMEOUT:
                raise TimeoutError("SSE wait timed out for command")
            if status_val == STATUS_NOT_FOUND:
                raise ValueError("Command not found")
            if status_val in (STATUS_DONE, STATUS_ERROR):
                break
        return observed_statuses

    def execute_command_async(
        self,
        identifier: int,
        data: str,
        person: int,
        tags: str = "",
        triggered: int = 0,
    ) -> dict:
        """Create task, await SSE completion, and return execution result."""
        self.public_api_command_make(
            identifier, data, person, tags, STATUS_WAITING, triggered
        )
        observed_statuses = self.wait_for_command_completion(identifier)
        results = self.public_api_result_scan(identifier)
        if len(results) == EMPTY_BYTES_LEN:
            raise RuntimeError("Result missing after task completion")
        latest = dict(results[LAST_ITEM_INDEX])
        latest["command_status"] = observed_statuses[LAST_ITEM_INDEX]
        latest["events"] = observed_statuses
        return latest
