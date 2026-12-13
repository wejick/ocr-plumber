import {
  Extractor,
  VeryfiClient,
  configFromEnv,
  createFunctionUrlHandler,
  createHttpHandler,
  productionObservability,
} from "../src/index.js";

const config = configFromEnv();
const client = new VeryfiClient({
  apiKey: config.veryfiAPIKey,
  clientID: config.veryfiClientID,
  baseURL: config.veryfiBaseURL,
  deliveryProofBlueprint: config.deliveryProofBlueprint,
  timeoutMs: config.veryfiTimeoutMs,
});

export const handler = createFunctionUrlHandler(
  createHttpHandler(new Extractor(client), config.httpBatchLimit, productionObservability),
);
