#!/bin/bash
set -e
PYTHONPATH=src python -m coverage run --source=src --branch -m pytest
python -m coverage report -m
python -m flake8 src tests --max-line-length=79 --max-complexity=10
