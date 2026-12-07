"""JavaScript minification CLI module using jsmin library."""

import sys
from jsmin import jsmin

DEFAULT_OUTPUT_PATH = "minified_output.js"
SHORT_OUTPUT_FLAG = "-o"
LONG_OUTPUT_FLAG = "--output"
DOUBLE_OFFSET = 2
MIN_ARGS_COUNT = 1
EMPTY_LENGTH = 0
ZERO_INDEX = 0
NOT_FOUND_INDEX = -1
COMMENT_TOKEN_LEN = 2
EXIT_SUCCESS = 0
EXIT_ERROR = 1
OPEN_COMMENT = "/*"
CLOSE_COMMENT = "*/"


def parse_output_argument(args: list) -> str:
    """Extract output file path from command line arguments."""
    total_args = len(args)
    if total_args > MIN_ARGS_COUNT:
        first_arg = args[MIN_ARGS_COUNT]
        if first_arg in (SHORT_OUTPUT_FLAG, LONG_OUTPUT_FLAG):
            if total_args > DOUBLE_OFFSET:
                return args[DOUBLE_OFFSET]
        return first_arg
    return DEFAULT_OUTPUT_PATH


def has_unclosed_block_comment(source_code: str) -> bool:
    """Return True if JavaScript source contains unclosed block comment."""
    pos = ZERO_INDEX
    length = len(source_code)
    while pos < length:
        open_pos = source_code.find(OPEN_COMMENT, pos)
        if open_pos == NOT_FOUND_INDEX:
            return False
        close_pos = source_code.find(
            CLOSE_COMMENT, open_pos + COMMENT_TOKEN_LEN
        )
        if close_pos == NOT_FOUND_INDEX:
            return True
        pos = close_pos + COMMENT_TOKEN_LEN
    return False


def validate_javascript_source(source_code: str) -> None:
    """Validate JavaScript source before calling jsmin."""
    if len(source_code.strip()) == EMPTY_LENGTH:
        raise ValueError("Empty JavaScript input")
    if has_unclosed_block_comment(source_code):
        raise ValueError("Unclosed block comment in JavaScript input")


def minify_javascript(source_code: str) -> str:
    """Validate and minify JavaScript source using jsmin."""
    validate_javascript_source(source_code)
    return jsmin(source_code)


def run_minifier_cli(args: list) -> int:
    """Read stdin, minify JavaScript code, and save result to disk."""
    output_path = parse_output_argument(args)
    input_data = sys.stdin.read()
    try:
        minified = minify_javascript(input_data)
    except ValueError as exc:
        sys.stderr.write(str(exc) + "\n")
        return EXIT_ERROR
    with open(output_path, "w", encoding="utf-8") as out_file:
        out_file.write(minified)
    return EXIT_SUCCESS


if __name__ == "__main__":
    sys.exit(run_minifier_cli(sys.argv))
