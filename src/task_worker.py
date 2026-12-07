"""Background process executing queued minification tasks per UML Fig. 48."""

import logging
import os
import subprocess
import sys
import tempfile
import threading

import config_loader
import pony_storage

STATUS_PROCESSING = "processing"
STATUS_DONE = "done"
STATUS_ERROR = "error"
STATUS_NONE = "none"
EXIT_SUCCESS = 0
EMPTY_COUNT = 0
SECONDS_PER_MINUTE = 60.0
DEFAULT_TIMEOUT_SEC = 10
INFINITE_CYCLES = 0
CYCLE_STEP = 1
IDX_IDENTIFIER = 0
IDX_DATA = 2
DEFAULT_CLI_ERROR = "CLI minifier failed"
DEFAULT_CLI_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "minifier.py",
)


class StdoutLogHandler(logging.StreamHandler):
    """StreamHandler routing all log records to active sys.stdout."""

    def emit(self, record: logging.LogRecord) -> None:
        """Emit formatted record to current sys.stdout."""
        self.stream = sys.stdout
        super().emit(record)


def create_worker_logger() -> logging.Logger:
    """Create and configure stdout logger for background worker."""
    logger = logging.getLogger("task_worker")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if len(logger.handlers) == EMPTY_COUNT:
        handler = StdoutLogHandler()
        formatter = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(message)s"
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    return logger


def run_cli_minifier(
    data: str,
    timeout_seconds: int = DEFAULT_TIMEOUT_SEC,
    cli_path: str = DEFAULT_CLI_PATH,
) -> tuple:
    """Execute minifier CLI via stdin and read result from output file."""
    temp_fd, temp_path = tempfile.mkstemp(suffix=".js")
    os.close(temp_fd)
    try:
        proc = subprocess.run(
            [sys.executable, cli_path, "-o", temp_path],
            input=data,
            text=True,
            capture_output=True,
            timeout=timeout_seconds,
            check=False,
        )
        if proc.returncode == EXIT_SUCCESS and os.path.exists(temp_path):
            with open(temp_path, "r", encoding="utf-8") as res_file:
                output_text = res_file.read()
            return (True, output_text, STATUS_NONE)
        err_msg = proc.stderr.strip() or DEFAULT_CLI_ERROR
        return (False, "", err_msg)
    except subprocess.SubprocessError as exc:
        return (False, "", str(exc))
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


class TaskWorker:
    """Periodic background worker executing pending tasks from database."""

    def __init__(
        self,
        storage,
        config: dict,
        logger: logging.Logger = None,
        cli_path: str = DEFAULT_CLI_PATH,
    ) -> None:
        """Initialize worker with storage backend, config, and logger."""
        self.storage = storage
        self.poll_minutes = float(config["poll_interval_minutes"])
        self.task_timeout = int(config["task_timeout_seconds"])
        self.cli_path = cli_path
        self.stop_event = threading.Event()
        self.logger = (
            logger if logger is not None else create_worker_logger()
        )

    def process_command(self, command_row: tuple) -> None:
        """Process a single command record according to sequence diagram."""
        cmd_id = command_row[IDX_IDENTIFIER]
        data = command_row[IDX_DATA]
        self.logger.info(
            "Task %s: updating status to %s", cmd_id, STATUS_PROCESSING
        )
        self.storage.update_command_status(cmd_id, STATUS_PROCESSING)
        self.logger.info("Task %s: invoking CLI minifier via stdin", cmd_id)
        success, output_text, err_msg = run_cli_minifier(
            data, self.task_timeout, self.cli_path
        )
        if success:
            self.logger.info(
                "Task %s: succeeded, saving Result and status %s",
                cmd_id,
                STATUS_DONE,
            )
            self.storage.create_result(
                None, output_text, STATUS_DONE, STATUS_NONE, cmd_id
            )
            self.storage.update_command_status(cmd_id, STATUS_DONE)
        else:
            self.logger.error(
                "Task %s: failed (%s), saving Result and status %s",
                cmd_id,
                err_msg,
                STATUS_ERROR,
            )
            self.storage.create_result(
                None, "", STATUS_ERROR, err_msg, cmd_id
            )
            self.storage.update_command_status(cmd_id, STATUS_ERROR)

    def process_once(self) -> bool:
        """Fetch pending tasks and process them; return True if any found."""
        self.logger.info(
            "Polling database for waiting or processing commands"
        )
        pending = self.storage.get_pending_commands()
        if len(pending) == EMPTY_COUNT:
            return False
        self.logger.info("Found %s pending command(s)", len(pending))
        for command_row in pending:
            self.process_command(command_row)
        return True

    def run_once_or_wait(self) -> None:
        """Execute one poll cycle or wait N minutes when queue is empty."""
        processed = self.process_once()
        if not processed:
            wait_seconds = self.poll_minutes * SECONDS_PER_MINUTE
            self.logger.info(
                "Queue is empty; waiting %s minute(s) (%s sec)",
                self.poll_minutes,
                wait_seconds,
            )
            self.stop_event.wait(timeout=wait_seconds)

    def run_forever(self, max_cycles: int = INFINITE_CYCLES) -> None:
        """Run background polling loop until stopped or cycle limit hit."""
        self.logger.info(
            "Background worker started (N=%s min)", self.poll_minutes
        )
        cycles_done = EMPTY_COUNT
        while not self.stop_event.is_set():
            self.run_once_or_wait()
            cycles_done += CYCLE_STEP
            if max_cycles > INFINITE_CYCLES and cycles_done >= max_cycles:
                break
        self.logger.info("Background worker stopped")

    def stop(self) -> None:
        """Signal the worker polling loop to stop."""
        self.stop_event.set()


def main(config_path: str = config_loader.DEFAULT_CONFIG_PATH) -> None:
    """Entry point for running background task worker process."""
    config = config_loader.load_config(config_path)
    pony_storage.init_database(config_loader.resolve_db_path(config))
    worker = TaskWorker(storage=pony_storage, config=config)
    try:
        worker.run_forever()
    except KeyboardInterrupt:
        worker.stop()


if __name__ == "__main__":
    main()
