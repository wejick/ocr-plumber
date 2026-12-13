import { SQSClient } from "@aws-sdk/client-sqs";
import {
  Extractor,
  SQSHandler,
  SQSPublisher,
  VeryfiClient,
  configFromEnv,
  productionObservability,
} from "../src/index.js";

const config = configFromEnv();
if (config.outputQueueURL === "") {
  throw new Error("OUTPUT_QUEUE_URL is required");
}
const client = new VeryfiClient({
  apiKey: config.veryfiAPIKey,
  clientID: config.veryfiClientID,
  baseURL: config.veryfiBaseURL,
  deliveryProofBlueprint: config.deliveryProofBlueprint,
  timeoutMs: config.veryfiTimeoutMs,
});
const publisher = new SQSPublisher(new SQSClient({}), config.outputQueueURL);
const sqsHandler = new SQSHandler(
  new Extractor(client),
  publisher,
  productionObservability.logger,
  productionObservability.metrics,
);

export const handler = sqsHandler.handle.bind(sqsHandler);
