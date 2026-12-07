"""Unit tests for JavaScript minification CLI utility."""

import io
import os
import runpy
import subprocess
import sys
import pytest

SRC_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"
)
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

minifier = __import__("minifier")

EXIT_SUCCESS = 0
EXIT_ERROR = 1
MIN_LENGTH = 0
FIRST_EXAMPLE = 1
SECOND_EXAMPLE = 2


def test_parse_output_argument_variants():
    """Verify CLI argument parsing for all flag combinations."""
    assert minifier.parse_output_argument(["script.py"]) == (
        "minified_output.js"
    )
    assert minifier.parse_output_argument(["script.py", "-o", "a.js"]) == (
        "a.js"
    )
    assert minifier.parse_output_argument(
        ["script.py", "--output", "b.js"]
    ) == "b.js"
    assert minifier.parse_output_argument(["script.py", "-o"]) == "-o"
    assert minifier.parse_output_argument(["script.py", "c.js"]) == "c.js"


def test_validate_and_minify_javascript():
    """Verify minification succeeds on valid JS and rejects invalid JS."""
    valid_js = "/* note */ function add(a, b) { return a + b; }"
    minified = minifier.minify_javascript(valid_js)
    assert "/* note */" not in minified
    assert len(minified) < len(valid_js)

    comment_only_end = "/* ok */"
    assert not minifier.has_unclosed_block_comment(comment_only_end)

    with pytest.raises(ValueError):
        minifier.minify_javascript("   \n  ")
    with pytest.raises(ValueError):
        minifier.minify_javascript("/* unclosed comment")


def test_run_minifier_cli_success_and_error(monkeypatch, tmp_path):
    """Verify CLI function handles valid input and error exit codes."""
    out_file = str(tmp_path / "out.js")
    monkeypatch.setattr(sys, "stdin", io.StringIO("var x = 1;"))
    code = minifier.run_minifier_cli(["minifier.py", "-o", out_file])
    assert code == EXIT_SUCCESS
    assert os.path.exists(out_file)

    monkeypatch.setattr(sys, "stdin", io.StringIO("/* unclosed"))
    err_code = minifier.run_minifier_cli(["minifier.py", "-o", out_file])
    assert err_code == EXIT_ERROR


def test_minifier_main_entry(monkeypatch, tmp_path):
    """Verify __main__ entrypoint exits cleanly via runpy."""
    script_path = os.path.join(SRC_DIR, "minifier.py")
    out_file = str(tmp_path / "entry.js")
    monkeypatch.setattr(sys, "stdin", io.StringIO("var z = 3;"))
    monkeypatch.setattr(sys, "argv", ["minifier.py", "-o", out_file])
    with pytest.raises(SystemExit) as exc_info:
        runpy.run_path(script_path, run_name="__main__")
    assert exc_info.value.code == EXIT_SUCCESS


def test_examples_via_subprocess():
    """Verify CLI minifier against valid and invalid example files."""
    base_dir = os.path.dirname(SRC_DIR)
    script_path = os.path.join(SRC_DIR, "minifier.py")
    out_dir = os.path.join(base_dir, "examples")

    for idx in (FIRST_EXAMPLE, SECOND_EXAMPLE):
        in_path = os.path.join(out_dir, "input" + str(idx) + ".js")
        out_path = os.path.join(out_dir, "output" + str(idx) + ".js")
        with open(in_path, "r", encoding="utf-8") as in_f:
            source = in_f.read()
        proc = subprocess.run(
            [sys.executable, script_path, "-o", out_path],
            input=source,
            text=True,
            capture_output=True,
            check=False,
        )
        assert proc.returncode == EXIT_SUCCESS
        assert os.path.getsize(out_path) > MIN_LENGTH
        os.remove(out_path)
