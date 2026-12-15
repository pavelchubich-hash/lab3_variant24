"""Bottle HTTP API server with Server-Sent Events for Variant 24."""

import json
import time
from socketserver import ThreadingMixIn
from wsgiref.simple_server import (
    WSGIRequestHandler,
    WSGIServer,
    make_server,
)
from bottle import Bottle, request, response

import config_loader
import pony_storage
import xml_utils

HTTP_OK = 200
HTTP_NOT_ACCEPTABLE = 406
HTTP_UNSUPPORTED_MEDIA = 415
EMPTY_LEN = 0
XML_MIME = "application/xml"
SSE_MIME = "text/event-stream"
STATUS_WAITING = "waiting"
STATUS_PROCESSING = "processing"
STATUS_DONE = "done"
STATUS_ERROR = "error"
STATUS_NOT_FOUND = "not_found"
SSE_EVENT_STATUS = "status"
SSE_EVENT_ERROR = "error"
SSE_EVENT_TIMEOUT = "timeout"
DEFAULT_SSE_POLL = 0.05
DEFAULT_SSE_TIMEOUT = 15.0
IDX_IP = 2
IDX_CMD_STATUS = 5


class ThreadedWSGIServer(ThreadingMixIn, WSGIServer):
    """Multi-threaded WSGI server supporting concurrent HTTP and SSE."""

    daemon_threads = True


class QuietRequestHandler(WSGIRequestHandler):
    """WSGI request handler suppressing default stderr request logs."""

    def log_message(self, fmt: str, *args) -> None:
        """Override default stderr HTTP access logging."""
        return


def check_request_headers(method: str, headers: dict) -> tuple:
    """Validate mandatory HTTP request headers per specification."""
    up_method = method.upper()
    c_type = headers.get("Content-Type", "")
    accept_val = headers.get("Accept", "")

    if up_method in ("POST", "PUT", "PATCH"):
        if XML_MIME not in c_type:
            body = xml_utils.serialize_error(
                HTTP_UNSUPPORTED_MEDIA, "Unsupported Media Type"
            )
            return (HTTP_UNSUPPORTED_MEDIA, body)
        if XML_MIME not in accept_val:
            body = xml_utils.serialize_error(
                HTTP_NOT_ACCEPTABLE, "Not Acceptable"
            )
            return (HTTP_NOT_ACCEPTABLE, body)
    else:
        if XML_MIME not in accept_val:
            body = xml_utils.serialize_error(
                HTTP_NOT_ACCEPTABLE, "Not Acceptable"
            )
            return (HTTP_NOT_ACCEPTABLE, body)
    return ()


def check_sse_accept(headers: dict) -> tuple:
    """Validate Accept header for Server-Sent Events stream."""
    accept_val = headers.get("Accept", "")
    if SSE_MIME not in accept_val and XML_MIME not in accept_val:
        body = xml_utils.serialize_error(
            HTTP_NOT_ACCEPTABLE, "Not Acceptable"
        )
        return (HTTP_NOT_ACCEPTABLE, body)
    return ()


def enforce_headers(handler_func):
    """Decorator to enforce mandatory HTTP headers on Bottle route."""
    def wrapper(*args, **kwargs):
        err = check_request_headers(request.method, dict(request.headers))
        if len(err) > EMPTY_LEN:
            err_code, err_body = err
            response.status = err_code
            response.content_type = XML_MIME
            return err_body
        response.status = HTTP_OK
        response.content_type = XML_MIME
        return handler_func(*args, **kwargs)
    return wrapper


def format_sse_event(event_name: str, payload: dict) -> bytes:
    """Format single Server-Sent Events frame as UTF-8 bytes."""
    frame = (
        "event: "
        + event_name
        + "\n"
        + "data: "
        + json.dumps(payload)
        + "\n\n"
    )
    return frame.encode("utf-8")


def _build_sse_stream(cid: int, store, settings: dict):
    """Yield SSE frames reflecting command status transitions."""
    poll_sec = float(
        settings.get("sse_poll_interval_seconds", DEFAULT_SSE_POLL)
    )
    timeout_sec = float(
        settings.get("sse_timeout_seconds", DEFAULT_SSE_TIMEOUT)
    )
    deadline = time.monotonic() + timeout_sec
    last_status = None
    while time.monotonic() < deadline:
        cmd = store.get_command_by_id(cid)
        if cmd is None:
            yield format_sse_event(
                SSE_EVENT_ERROR,
                {"identifier": cid, "status": STATUS_NOT_FOUND},
            )
            return
        current_status = cmd[IDX_CMD_STATUS]
        if current_status != last_status:
            yield format_sse_event(
                SSE_EVENT_STATUS,
                {"identifier": cid, "status": current_status},
            )
            last_status = current_status
        if current_status in (STATUS_DONE, STATUS_ERROR):
            return
        time.sleep(poll_sec)
    yield format_sse_event(
        SSE_EVENT_TIMEOUT,
        {"identifier": cid, "status": last_status},
    )


def _register_person_routes(app: Bottle, store) -> None:
    """Register person related API routes."""
    @app.route("/public/api/person-make/<identifier>", method="PUT")
    @enforce_headers
    def make_person(identifier: str):
        pid = int(identifier)
        ip_addr = request.query.get("ip", "127.0.0.1")
        platform = request.query.get("platform", "Linux")
        user_agent = request.query.get("user_agent", "Client/1.0")
        store.create_person(pid, ip_addr, platform, user_agent)
        return xml_utils.serialize_id_response(pid)

    @app.route("/public/api/person-remove", method="GET")
    @enforce_headers
    def remove_person():
        pid = int(request.query.get("identifier", "0"))
        ok = store.delete_person(pid)
        return xml_utils.serialize_status_response(ok)

    @app.route("/public/api/person-scan", method="POST")
    @enforce_headers
    def scan_person():
        all_p = store.get_persons()
        ip_filter = request.query.get("ip")
        if ip_filter:
            all_p = [item for item in all_p if item[IDX_IP] == ip_filter]
        return xml_utils.serialize_persons(all_p)


def _register_command_routes(app: Bottle, store) -> None:
    """Register command storage and lookup API routes."""
    @app.route("/public/api/command-make/<identifier>", method="PUT")
    @enforce_headers
    def make_command(identifier: str):
        cid = int(identifier)
        data = request.query.get("data", "")
        pid = int(request.query.get("person", "0"))
        tags = request.query.get("tags", "")
        raw_status = request.query.get("status", STATUS_WAITING)
        status = (
            raw_status
            if raw_status in (STATUS_WAITING, STATUS_PROCESSING)
            else STATUS_WAITING
        )
        triggered = int(request.query.get("triggered", "0"))
        store.create_command(cid, data, pid, tags, status, triggered)
        return xml_utils.serialize_id_response(cid)

    @app.route("/public/api/command-remove", method="GET")
    @enforce_headers
    def remove_command():
        cid = int(request.query.get("identifier", "0"))
        ok = store.delete_command(cid)
        return xml_utils.serialize_status_response(ok)

    @app.route("/public/api/command-scan/<person>", method="POST")
    @enforce_headers
    def scan_command(person: str):
        pid = int(person)
        cmds = store.get_commands_by_person(pid)
        return xml_utils.serialize_commands(cmds)


def _register_sse_routes(app: Bottle, store) -> None:
    """Register Server-Sent Events streaming endpoint."""
    @app.route("/public/api/command-events/<identifier>", method="GET")
    def stream_command_events(identifier: str):
        err = check_sse_accept(dict(request.headers))
        if len(err) > EMPTY_LEN:
            err_code, err_body = err
            response.status = err_code
            response.content_type = XML_MIME
            return err_body
        cid = int(identifier)
        response.status = HTTP_OK
        response.content_type = SSE_MIME
        response.set_header("Cache-Control", "no-cache")
        settings = app.config.get("app_settings", {})
        return _build_sse_stream(cid, store, settings)


def _register_report_routes(app: Bottle, store) -> None:
    """Register result and report querying API routes."""
    @app.route("/public/api/result-scan/<command>", method="POST")
    @enforce_headers
    def scan_result(command: str):
        cid = int(command)
        res_list = store.get_results_by_command(cid)
        return xml_utils.serialize_results(res_list)

    @app.route("/public/api/report-scan", method="POST")
    @enforce_headers
    def scan_report():
        items = store.select_report_data()
        return xml_utils.serialize_report(items)


def create_app(storage=None, config: dict = None) -> Bottle:
    """Create and configure Bottle application instance."""
    app = Bottle()
    store = storage if storage is not None else pony_storage
    app.config["app_settings"] = (
        config if config is not None else config_loader.load_config()
    )
    _register_person_routes(app, store)
    _register_command_routes(app, store)
    _register_sse_routes(app, store)
    _register_report_routes(app, store)
    return app


def create_wsgi_server(
    app: Bottle, host: str = "127.0.0.1", port: int = 8024
) -> ThreadedWSGIServer:
    """Create a multi-threaded WSGI server bound to host and port."""
    return make_server(
        host,
        port,
        app,
        server_class=ThreadedWSGIServer,
        handler_class=QuietRequestHandler,
    )


def main(config_path: str = config_loader.DEFAULT_CONFIG_PATH) -> None:
    """Initialize SQLite storage and run HTTP API server."""
    config = config_loader.load_config(config_path)
    pony_storage.init_database(config_loader.resolve_db_path(config))
    app = create_app(storage=pony_storage, config=config)
    server = create_wsgi_server(app, config["host"], int(config["port"]))
    print(
        "HTTP server listening on http://"
        + str(config["host"])
        + ":"
        + str(config["port"]),
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
