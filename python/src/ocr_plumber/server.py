from __future__ import annotations

import select
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .config import config_from_env
from .extract import Extractor
from .http import MAX_HTTP_BODY_BYTES, HttpHandler, HttpRequest, create_http_handler
from .observability import production_observability
from .types import RequestContext
from .veryfi import VeryfiClient, VeryfiConfig


def _watch_disconnect(connection: socket.socket, cancelled: threading.Event, done: threading.Event) -> None:
    while not done.is_set():
        try:
            readable, _, _ = select.select([connection], [], [], 0.05)
            if readable and not connection.recv(1, socket.MSG_PEEK):
                cancelled.set()
                return
        except (OSError, ValueError):
            cancelled.set()
            return
        if readable:
            done.wait(0.05)


def request_handler_class(
    application: HttpHandler,
    socket_timeout: float = 60.0,
) -> type[BaseHTTPRequestHandler]:
    timeout = socket_timeout

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        socket_timeout = timeout

        def setup(self) -> None:
            super().setup()
            self.connection.settimeout(self.socket_timeout)
            self.close_connection = True

        def do_POST(self) -> None:
            self._handle_application_request()

        def do_GET(self) -> None:
            self._handle_application_request()

        def do_HEAD(self) -> None:
            self._handle_application_request()

        def do_PUT(self) -> None:
            self._handle_application_request()

        def do_DELETE(self) -> None:
            self._handle_application_request()

        def do_PATCH(self) -> None:
            self._handle_application_request()

        def do_OPTIONS(self) -> None:
            self._handle_application_request()

        def log_message(self, format: str, *args: object) -> None:
            return

        def _read_body(self) -> bytes:
            transfer_encoding = self.headers.get("Transfer-Encoding", "").strip().lower()
            if transfer_encoding:
                if transfer_encoding != "chunked":
                    raise ValueError()
                return self._read_chunked_body()
            raw_length = self.headers.get("Content-Length", "0")
            if not raw_length or not raw_length.isascii() or not raw_length.isdigit():
                raise ValueError()
            length = int(raw_length)
            return b"" if length > MAX_HTTP_BODY_BYTES else self.rfile.read(length)

        def _read_chunked_body(self) -> bytes:
            body = bytearray()
            while True:
                line = self.rfile.readline(65_537)
                if len(line) > 65_536 or not line.endswith(b"\r\n"):
                    raise ValueError()
                size_text = line.split(b";", 1)[0].strip()
                if not size_text or any(character not in b"0123456789abcdefABCDEF" for character in size_text):
                    raise ValueError()
                size = int(size_text, 16)
                if size == 0:
                    trailer_bytes = 0
                    while True:
                        trailer = self.rfile.readline(65_537)
                        trailer_bytes += len(trailer)
                        if len(trailer) > 65_536 or trailer_bytes > 65_536 or not trailer.endswith(b"\r\n"):
                            raise ValueError()
                        if trailer == b"\r\n":
                            return bytes(body)
                if len(body) + size > MAX_HTTP_BODY_BYTES:
                    return b""
                chunk = self.rfile.read(size)
                if len(chunk) != size or self.rfile.read(2) != b"\r\n":
                    raise ValueError()
                body.extend(chunk)

        def _handle_application_request(self) -> None:
            try:
                body = self._read_body()
            except ValueError:
                self.send_error(400)
                return
            raw_path = self.path.split("?", 1)[0]
            headers = {name: ",".join(self.headers.get_all(name) or []) for name in self.headers}
            context = RequestContext()
            done = threading.Event()
            watcher = threading.Thread(
                target=_watch_disconnect,
                args=(self.connection, context.cancelled, done),
                daemon=True,
            )
            watcher.start()
            try:
                response = application(
                    HttpRequest(
                        method=self.command,
                        raw_path=raw_path,
                        headers=headers,
                        body=body,
                        context=context,
                    )
                )
            finally:
                done.set()
            try:
                encoded = response.body.encode("utf-8")
                self.send_response(response.status_code)
                for name, value in response.headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(encoded)
            except (BrokenPipeError, ConnectionResetError, OSError):
                context.cancelled.set()

    return Handler


def create_http_server(
    port: int,
    application: HttpHandler,
    host: str = "",
    socket_timeout: float = 60.0,
) -> ThreadingHTTPServer:
    handler_class = request_handler_class(application, socket_timeout)
    server = ThreadingHTTPServer((host, port), handler_class)
    server.daemon_threads = True
    server.block_on_close = False
    return server


def main() -> None:
    observability = production_observability()
    try:
        config = config_from_env()
        client = VeryfiClient(
            VeryfiConfig(
                api_key=config.veryfi_api_key,
                client_id=config.veryfi_client_id,
                base_url=config.veryfi_base_url,
                delivery_proof_blueprint=config.delivery_proof_blueprint,
                timeout_ms=config.veryfi_timeout_ms,
            )
        )
    except Exception as error:
        report_error = observability.logger.error
        report_error("startup failed", {"error_type": type(error).__name__})
        raise SystemExit(1) from None
    application = create_http_handler(
        Extractor(client),
        config.http_batch_limit,
        observability,
    )
    server = create_http_server(int(config.port), application)
    observability.logger.info(
        "OCR HTTP server listening",
        {"component": "http_server", "port": config.port},
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
