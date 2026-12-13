import { CODE_MAPPING_FAILED, type ErrorCode, type ErrorDetails, type Result } from "./types.js";

export class ExtractionError extends Error {
  readonly code: ErrorCode;
  readonly retryable: boolean;

  constructor(code: ErrorCode, message: string, retryable = false, options?: ErrorOptions) {
    super(message, options);
    this.name = "ExtractionError";
    this.code = code;
    this.retryable = retryable;
  }

  details(): ErrorDetails {
    return { code: this.code, message: this.message, retryable: this.retryable };
  }
}

export function mappingFailure(cause?: unknown): ExtractionError {
  return new ExtractionError(CODE_MAPPING_FAILED, "Veryfi response could not be mapped", false, { cause });
}

export function errorDetails(error: unknown): ErrorDetails {
  if (error instanceof ExtractionError) {
    return error.details();
  }
  return mappingFailure(new Error("extraction failed")).details();
}

export function failureResult(
  request: { request_id?: string; template?: string },
  error: unknown,
): Result<never> {
  return {
    request_id: request.request_id ?? "",
    status: "failed",
    template: request.template ?? "",
    error: errorDetails(error),
  };
}

export function successResult<D>(
  request: { request_id: string; template: string },
  data: D,
): Result<D> {
  const result: Result<D> = {
    request_id: request.request_id,
    status: "succeeded",
    template: request.template,
  };
  if (data !== null && data !== undefined) {
    result.data = data;
  }
  return result;
}
