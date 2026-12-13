import assert from "node:assert/strict";
import { test } from "node:test";
import { ExtractionError } from "./errors.js";
import {
  CODE_INVALID_REQUEST,
  CODE_UNKNOWN_TEMPLATE,
  TEMPLATE_DELIVERY_PROOF_V1,
  TEMPLATE_INVOICE_V1,
  TEMPLATE_RECEIPT_V1,
  type ErrorCode,
} from "./types.js";
import { MAXIMUM_FILE_BYTES, MINIMUM_FILE_BYTES, validateExtractionRequest } from "./validation.js";
import { validFileData, validRequest } from "./test_helpers.js";

const cases: Array<{
  name: string;
  mutate: (request: ReturnType<typeof validRequest>) => void;
  code: ErrorCode;
}> = [
  {
    name: "missing request id",
    mutate: (request) => {
      request.request_id = "";
    },
    code: CODE_INVALID_REQUEST,
  },
  {
    name: "blank request id",
    mutate: (request) => {
      request.request_id = " \t ";
    },
    code: CODE_INVALID_REQUEST,
  },
  {
    name: "long request id",
    mutate: (request) => {
      request.request_id = "a".repeat(256);
    },
    code: CODE_INVALID_REQUEST,
  },
  {
    name: "request id newline",
    mutate: (request) => {
      request.request_id = "request\r\ninjected";
    },
    code: CODE_INVALID_REQUEST,
  },
  {
    name: "request id unicode",
    mutate: (request) => {
      request.request_id = "request-✓";
    },
    code: CODE_INVALID_REQUEST,
  },
  {
    name: "request id surrounding space",
    mutate: (request) => {
      request.request_id = " request-1";
    },
    code: CODE_INVALID_REQUEST,
  },
  {
    name: "missing template",
    mutate: (request) => {
      request.template = "";
    },
    code: CODE_INVALID_REQUEST,
  },
  {
    name: "unknown template",
    mutate: (request) => {
      request.template = "arbitrary_blueprint";
    },
    code: CODE_UNKNOWN_TEMPLATE,
  },
  {
    name: "missing source",
    mutate: (request) => {
      request.file_url = "";
    },
    code: CODE_INVALID_REQUEST,
  },
  {
    name: "both sources",
    mutate: (request) => {
      request.file_data = validFileData();
      request.file_name = "receipt.jpg";
    },
    code: CODE_INVALID_REQUEST,
  },
  {
    name: "non http url",
    mutate: (request) => {
      request.file_url = "file:///receipt.jpg";
    },
    code: CODE_INVALID_REQUEST,
  },
  {
    name: "url credentials",
    mutate: (request) => {
      request.file_url = "https://user:password@example.com/receipt.jpg";
    },
    code: CODE_INVALID_REQUEST,
  },
  {
    name: "empty url credentials",
    mutate: (request) => {
      request.file_url = "https://@example.com/receipt.jpg";
    },
    code: CODE_INVALID_REQUEST,
  },
  {
    name: "url space",
    mutate: (request) => {
      request.file_url = "https://example.com/a file.jpg";
    },
    code: CODE_INVALID_REQUEST,
  },
  {
    name: "url control",
    mutate: (request) => {
      request.file_url = "https://example.com/receipt.jpg\n";
    },
    code: CODE_INVALID_REQUEST,
  },
  {
    name: "invalid url escape",
    mutate: (request) => {
      request.file_url = "https://example.com/%zz";
    },
    code: CODE_INVALID_REQUEST,
  },
  {
    name: "data filename required",
    mutate: (request) => {
      request.file_url = "";
      request.file_data = validFileData();
    },
    code: CODE_INVALID_REQUEST,
  },
  {
    name: "invalid base64",
    mutate: (request) => {
      request.file_url = "";
      request.file_data = "not base64!";
      request.file_name = "receipt.jpg";
    },
    code: CODE_INVALID_REQUEST,
  },
  {
    name: "non canonical base64",
    mutate: (request) => {
      request.file_url = "";
      request.file_data = "Zh==";
      request.file_name = "receipt.jpg";
    },
    code: CODE_INVALID_REQUEST,
  },
  {
    name: "base64 whitespace",
    mutate: (request) => {
      request.file_url = "";
      request.file_data = `${validFileData()}\n`;
      request.file_name = "receipt.jpg";
    },
    code: CODE_INVALID_REQUEST,
  },
  {
    name: "file too small",
    mutate: (request) => {
      request.file_url = "";
      request.file_data = validFileData(MINIMUM_FILE_BYTES - 1);
      request.file_name = "receipt.jpg";
    },
    code: CODE_INVALID_REQUEST,
  },
  {
    name: "file too large",
    mutate: (request) => {
      request.file_url = "";
      request.file_data = validFileData(MAXIMUM_FILE_BYTES + 1);
      request.file_name = "receipt.jpg";
    },
    code: CODE_INVALID_REQUEST,
  },
];

for (const entry of cases) {
  test(`validation rejects ${entry.name}`, () => {
    const request = validRequest();
    entry.mutate(request);
    assert.throws(
      () => validateExtractionRequest(request),
      (error: unknown) => {
        assert.ok(error instanceof ExtractionError);
        assert.equal(error.code, entry.code);
        assert.equal(error.retryable, false);
        return true;
      },
    );
  });
}

test("validation accepts allowlisted templates and sources", () => {
  for (const template of [TEMPLATE_RECEIPT_V1, TEMPLATE_INVOICE_V1, TEMPLATE_DELIVERY_PROOF_V1]) {
    const request = validRequest();
    request.template = template;
    assert.doesNotThrow(() => validateExtractionRequest(request));
  }
  const request = validRequest();
  request.file_url = "";
  request.file_data = validFileData();
  request.file_name = "receipt.pdf";
  assert.doesNotThrow(() => validateExtractionRequest(request));
  request.file_data = validFileData(MAXIMUM_FILE_BYTES);
  assert.doesNotThrow(() => validateExtractionRequest(request));
  request.file_data = `data:image/png;base64,${validFileData()}`;
  assert.doesNotThrow(() => validateExtractionRequest(request));
});

test("validation accepts maximum request ID", () => {
  const request = validRequest();
  request.request_id = "x".repeat(255);
  assert.doesNotThrow(() => validateExtractionRequest(request));
});
