import { createServer } from "node:http";
import {
  Extractor,
  VeryfiClient,
  configFromEnv,
  createHttpHandler,
  productionObservability,
  toNodeRequestListener,
} from "../src/index.js";

const config = configFromEnv();
const client = new VeryfiClient({
  apiKey: config.veryfiAPIKey,
  clientID: config.veryfiClientID,
  baseURL: config.veryfiBaseURL,
  deliveryProofBlueprint: config.deliveryProofBlueprint,
  timeoutMs: config.veryfiTimeoutMs,
});
const handler = createHttpHandler(new Extractor(client), config.httpBatchLimit, productionObservability);
const server = createServer(toNodeRequestListener(handler));
server.headersTimeout = 5_000;
server.requestTimeout = 60_000;
server.timeout = config.httpBatchLimit * config.veryfiTimeoutMs + 30_000;
server.keepAliveTimeout = 60_000;
server.listen(Number(config.port), () => {
  productionObservability.logger.info("OCR HTTP server listening", {
    component: "http_server",
    port: config.port,
  });
});
