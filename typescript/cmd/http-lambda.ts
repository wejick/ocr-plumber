import {
  Extractor,
  VeryfiClient,
  configFromEnv,
  createFunctionUrlHandler,
  createHttpHandler,
  injectLambdaContext,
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

const application = createFunctionUrlHandler(
  createHttpHandler(new Extractor(client), config.httpBatchLimit, productionObservability),
);

export const handler: typeof application = async (event, context) => {
  injectLambdaContext(context);
  return application(event);
};
