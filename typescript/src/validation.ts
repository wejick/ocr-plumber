import { ExtractionError } from "./errors.js";
import { CODE_INVALID_REQUEST, CODE_UNKNOWN_TEMPLATE, SUPPORTED_TEMPLATES, type ExtractionRequest } from "./types.js";

export const MINIMUM_FILE_BYTES = 250;
export const MAXIMUM_FILE_BYTES = 20 << 20;

export function validateExtractionRequest(request: ExtractionRequest): void {
  validateRequestId(request.request_id);
  if ((request.template ?? "").trim() === "") {
    throw new ExtractionError(CODE_INVALID_REQUEST, "template is required");
  }
  if (!SUPPORTED_TEMPLATES.has(request.template)) {
    throw new ExtractionError(CODE_UNKNOWN_TEMPLATE, "template is not supported");
  }
  validateDocumentSource(request);
}

export function validateRequestId(requestId: string): void {
  const value = requestId ?? "";
  if (value.trim() === "") {
    throw new ExtractionError(CODE_INVALID_REQUEST, "request_id is required");
  }
  if (Buffer.byteLength(value, "utf8") > 255) {
    throw new ExtractionError(CODE_INVALID_REQUEST, "request_id must not exceed 255 bytes");
  }
  if (value !== value.trim()) {
    throw new ExtractionError(CODE_INVALID_REQUEST, "request_id must not have surrounding whitespace");
  }
  if (!/^[\x20-\x7e]+$/u.test(value)) {
    throw new ExtractionError(CODE_INVALID_REQUEST, "request_id must contain only header-safe ASCII characters");
  }
}

export function validateDocumentSource(request: ExtractionRequest): void {
  const fileUrl = request.file_url ?? "";
  const fileData = request.file_data ?? "";
  const hasUrl = fileUrl.trim() !== "";
  const hasData = fileData.trim() !== "";
  if (hasUrl === hasData) {
    throw new ExtractionError(CODE_INVALID_REQUEST, "exactly one of file_url or file_data is required");
  }
  if (hasUrl) {
    if (/\p{Cc}/u.test(fileUrl)) {
      throw new ExtractionError(CODE_INVALID_REQUEST, "file_url must not contain control characters");
    }
    if (fileUrl !== fileUrl.trim() || fileUrl.includes(" ") || /%(?![0-9A-Fa-f]{2})/u.test(fileUrl)) {
      throw new ExtractionError(CODE_INVALID_REQUEST, "file_url must be a valid HTTP or HTTPS URL");
    }
    let parsed: URL;
    try {
      parsed = new URL(fileUrl);
    } catch {
      throw new ExtractionError(CODE_INVALID_REQUEST, "file_url must be a valid HTTP or HTTPS URL");
    }
    if (parsed.host === "" || (parsed.protocol !== "http:" && parsed.protocol !== "https:")) {
      throw new ExtractionError(CODE_INVALID_REQUEST, "file_url must be a valid HTTP or HTTPS URL");
    }
    const authority = /^[A-Za-z][A-Za-z0-9+.-]*:\/\/([^/?#]*)/u.exec(fileUrl)?.[1] ?? "";
    if (parsed.username !== "" || parsed.password !== "" || authority.includes("@")) {
      throw new ExtractionError(CODE_INVALID_REQUEST, "file_url must not contain credentials");
    }
    return;
  }
  if ((request.file_name ?? "").trim() === "") {
    throw new ExtractionError(CODE_INVALID_REQUEST, "file_name is required with file_data");
  }
  if (!validBase64Document(fileData)) {
    throw new ExtractionError(CODE_INVALID_REQUEST, "file_data must be valid non-empty base64");
  }
}

export function validBase64Document(data: string): boolean {
  let payload = data;
  if (data.slice(0, 5).toLowerCase() === "data:") {
    const comma = data.indexOf(",");
    if (comma < 0 || !data.slice(0, comma).toLowerCase().includes(";base64")) {
      return false;
    }
    payload = data.slice(comma + 1);
  }
  if (!/^[A-Za-z0-9+/]*={0,2}$/u.test(payload) || payload.length % 4 !== 0) {
    return false;
  }
  const estimatedSize =
    Math.floor((payload.length * 3) / 4) - (payload.endsWith("==") ? 2 : payload.endsWith("=") ? 1 : 0);
  if (estimatedSize < MINIMUM_FILE_BYTES || estimatedSize > MAXIMUM_FILE_BYTES) {
    return false;
  }
  const decoded = Buffer.from(payload, "base64");
  return (
    decoded.toString("base64") === payload &&
    decoded.length >= MINIMUM_FILE_BYTES &&
    decoded.length <= MAXIMUM_FILE_BYTES
  );
}
