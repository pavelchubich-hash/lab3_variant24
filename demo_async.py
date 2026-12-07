"""Interactive demo script for demonstrating Stage 1 and Stage 2 in VS Code."""

import os
import sys

SRC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

config_loader = __import__("config_loader")
http_client_mod = __import__("http_client")
HTTPClient = http_client_mod.HTTPClient

PERSON_ID = 1
CMD_FIRST = 1
CMD_SECOND = 2
CMD_INVALID = 3
BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def load_example(filename: str) -> str:
    """Read JavaScript example file from examples directory."""
    path = os.path.join(BASE_DIR, "examples", filename)
    with open(path, "r", encoding="utf-8") as example_file:
        return example_file.read()


def run_demo() -> None:
    """Submit valid and invalid JS tasks via async SSE client."""
    cfg = config_loader.load_config()
    base_url = "http://" + str(cfg["host"]) + ":" + str(cfg["port"])
    client = HTTPClient(base_url=base_url)

    client.public_api_person_make(
        PERSON_ID, "127.0.0.1", "Windows", "VSCodeDemo"
    )
    tasks = [
        (CMD_FIRST, "input1.js", "demo,math"),
        (CMD_SECOND, "input2.js", "demo,user"),
        (CMD_INVALID, "invalid_input.js", "demo,error"),
    ]
    for cmd_id, filename, tags in tasks:
        source_js = load_example(filename)
        print("Submitting task", cmd_id, "from", filename)
        res = client.execute_command_async(
            cmd_id, source_js, PERSON_ID, tags=tags
        )
        print("  SSE events:", res["events"])
        print("  Status:", res["status"])
        print("  Result:", res["result"])
        print("  Exception:", res["exception"])

    print("Report:", client.public_api_report_scan())


if __name__ == "__main__":
    run_demo()
