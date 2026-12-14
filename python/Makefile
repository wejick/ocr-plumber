PYTHON_DIR := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))
UV ?= uv

.PHONY: check lint format test build

check: lint
	cd "$(PYTHON_DIR)" && $(UV) run --frozen pytest

lint:
	cd "$(PYTHON_DIR)" && $(UV) sync --frozen
	cd "$(PYTHON_DIR)" && $(UV) run --frozen ruff check .
	cd "$(PYTHON_DIR)" && $(UV) run --frozen ruff format --check .
	cd "$(PYTHON_DIR)" && $(UV) run --frozen mypy

format:
	cd "$(PYTHON_DIR)" && $(UV) run --frozen ruff check --fix .
	cd "$(PYTHON_DIR)" && $(UV) run --frozen ruff format .

test: check

build:
	cd "$(PYTHON_DIR)" && $(UV) run --frozen python -m compileall -q src

build-HttpFunction: build
	test -n "$(ARTIFACTS_DIR)"
	rm -rf "$(ARTIFACTS_DIR)"
	mkdir -p "$(ARTIFACTS_DIR)"
	cd "$(PYTHON_DIR)" && $(UV) export --frozen --no-dev --no-emit-project -o "$(ARTIFACTS_DIR)/requirements.txt"
	cd "$(PYTHON_DIR)" && $(UV) pip install --python 3.13 --target "$(ARTIFACTS_DIR)" --require-hashes -r "$(ARTIFACTS_DIR)/requirements.txt"
	cd "$(PYTHON_DIR)" && $(UV) build --wheel --out-dir "$(ARTIFACTS_DIR)/wheel"
	cd "$(PYTHON_DIR)" && $(UV) pip install --python 3.13 --no-deps --target "$(ARTIFACTS_DIR)" "$(ARTIFACTS_DIR)/wheel/"*.whl
	rm -rf "$(ARTIFACTS_DIR)/requirements.txt" "$(ARTIFACTS_DIR)/wheel"
	cd "$(ARTIFACTS_DIR)" && AWS_REGION=us-east-1 AWS_DEFAULT_REGION=us-east-1 AWS_ACCESS_KEY_ID=offline AWS_SECRET_ACCESS_KEY=offline VERYFI_CLIENT_ID=offline VERYFI_API_KEY=offline PYTHONPATH="$(ARTIFACTS_DIR)" $(UV) run --offline --python 3.13 --no-project python -S -c 'import os, ocr_plumber; from ocr_plumber.http_lambda import handler; assert callable(handler); assert ocr_plumber.__file__ and ocr_plumber.__file__.startswith(os.environ["PYTHONPATH"])'

build-SqsFunction: build
	test -n "$(ARTIFACTS_DIR)"
	rm -rf "$(ARTIFACTS_DIR)"
	mkdir -p "$(ARTIFACTS_DIR)"
	cd "$(PYTHON_DIR)" && $(UV) export --frozen --no-dev --no-emit-project -o "$(ARTIFACTS_DIR)/requirements.txt"
	cd "$(PYTHON_DIR)" && $(UV) pip install --python 3.13 --target "$(ARTIFACTS_DIR)" --require-hashes -r "$(ARTIFACTS_DIR)/requirements.txt"
	cd "$(PYTHON_DIR)" && $(UV) build --wheel --out-dir "$(ARTIFACTS_DIR)/wheel"
	cd "$(PYTHON_DIR)" && $(UV) pip install --python 3.13 --no-deps --target "$(ARTIFACTS_DIR)" "$(ARTIFACTS_DIR)/wheel/"*.whl
	rm -rf "$(ARTIFACTS_DIR)/requirements.txt" "$(ARTIFACTS_DIR)/wheel"
	cd "$(ARTIFACTS_DIR)" && AWS_REGION=us-east-1 AWS_DEFAULT_REGION=us-east-1 AWS_ACCESS_KEY_ID=offline AWS_SECRET_ACCESS_KEY=offline VERYFI_CLIENT_ID=offline VERYFI_API_KEY=offline OUTPUT_QUEUE_URL=https://sqs.us-east-1.amazonaws.com/000000000000/offline PYTHONPATH="$(ARTIFACTS_DIR)" $(UV) run --offline --python 3.13 --no-project python -S -c 'import os, ocr_plumber; from ocr_plumber.sqs_lambda import handler; assert callable(handler); assert ocr_plumber.__file__ and ocr_plumber.__file__.startswith(os.environ["PYTHONPATH"])'
