from __future__ import annotations

import json
import os
import subprocess
import sys


def production_environment() -> dict[str, str]:
    env = os.environ.copy()
    for name in [
        "VERYFI_CLIENT_ID",
        "VERYFI_API_KEY",
        "VERYFI_BASE_URL",
        "VERYFI_DELIVERY_PROOF_BLUEPRINT",
        "HTTP_BATCH_LIMIT",
        "VERYFI_TIMEOUT",
        "OUTPUT_QUEUE_URL",
        "PORT",
    ]:
        env.pop(name, None)
    env.update(
        VERYFI_CLIENT_ID="test-client",
        VERYFI_API_KEY="test-key",
        AWS_REGION="us-east-1",
        AWS_DEFAULT_REGION="us-east-1",
        AWS_ACCESS_KEY_ID="test-access-key",
        AWS_SECRET_ACCESS_KEY="test-secret-key",
        AWS_EC2_METADATA_DISABLED="true",
    )
    return env


def run_python(code: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env=env,
        timeout=10,
        check=False,
    )


def test_http_lambda_starts_with_observability_enabled() -> None:
    code = """
import json
import ocr_plumber.http_lambda as module
body = json.dumps([{"request_id":"", "file_url":"https://example.com/receipt.jpg", "template":"receipt_v1"}])
event = {
    "rawPath":"/v1/extractions",
    "headers":{"content-type":"application/json"},
    "body":body,
    "requestContext":{"http":{"method":"POST"}},
}
response = module.handler(event, None)
assert response["statusCode"] == 200
assert json.loads(response["body"])[0]["error"]["code"] == "invalid_request"
"""
    completed = run_python(code, production_environment())
    assert completed.returncode == 0, completed.stderr
    metric = json.loads(completed.stdout.strip())
    assert metric["_aws"]["CloudWatchMetrics"][0]["Namespace"] == "OCRPlumber"
    assert metric["ExtractionFailures"] == [1.0]
    logs = [json.loads(line) for line in completed.stderr.splitlines()]
    assert any(entry["message"] == "OCR extraction failed" for entry in logs)
    assert "test-key" not in completed.stderr
    assert "example.com" not in completed.stderr


def test_sqs_lambda_starts_and_builds_with_fake_publisher() -> None:
    env = production_environment()
    env["OUTPUT_QUEUE_URL"] = "queue"
    code = """
import json
import ocr_plumber.sqs_lambda as module
class Client:
    def __init__(self):
        self.calls = []
    def send_message(self, *, QueueUrl, MessageBody):
        self.calls.append((QueueUrl, MessageBody))
        return {}
client = Client()
handler = module.build_handler(
    {"VERYFI_CLIENT_ID":"client", "VERYFI_API_KEY":"key", "OUTPUT_QUEUE_URL":"queue"},
    client,
)
response = handler({"Records":[{"messageId":"message", "body":"{"}]}, None)
assert response == {"batchItemFailures":[]}
assert len(client.calls) == 1
assert json.loads(client.calls[0][1])["request_id"] == "message"
assert callable(module.handler)
"""
    completed = run_python(code, env)
    assert completed.returncode == 0, completed.stderr
    metric = json.loads(completed.stdout.strip())
    assert metric["ExtractionFailures"] == [1.0]
    logs = [json.loads(line) for line in completed.stderr.splitlines()]
    assert any(entry["message"] == "SQS result published" for entry in logs)


def test_sqs_lambda_requires_output_queue() -> None:
    env = production_environment()
    env["OUTPUT_QUEUE_URL"] = "queue"
    code = """
import ocr_plumber.sqs_lambda as module
try:
    module.build_handler({"VERYFI_CLIENT_ID":"client", "VERYFI_API_KEY":"key"}, object())
except ValueError as error:
    assert str(error) == "OUTPUT_QUEUE_URL is required"
else:
    raise AssertionError()
"""
    completed = run_python(code, env)
    assert completed.returncode == 0, completed.stderr


def test_server_startup_failure_is_structured_and_safe() -> None:
    env = production_environment()
    env.pop("VERYFI_API_KEY")
    completed = run_python("from ocr_plumber.server import main; main()", env)
    assert completed.returncode == 1
    entry = json.loads(completed.stderr.strip())
    assert entry["message"] == "startup failed"
    assert entry["level"] == "ERROR"
    assert entry["error_type"] == "ConfigError"
    assert "test-client" not in completed.stderr
    assert "test-key" not in completed.stderr
