TS_DIR := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))
NODE ?= node

.PHONY: build test test-node22

build:
	cd "$(TS_DIR)" && pnpm install --frozen-lockfile && pnpm run build

test:
	cd "$(TS_DIR)" && pnpm install --frozen-lockfile && pnpm check

test-node22:
	cd "$(TS_DIR)" && pnpm install --frozen-lockfile && pnpm check && pnpm dlx node@22 --test dist/src/*.test.js

build-HttpFunction: build
	test -n "$(ARTIFACTS_DIR)"
	rm -rf "$(ARTIFACTS_DIR)"
	mkdir -p "$(ARTIFACTS_DIR)"
	cp -R "$(TS_DIR)/dist" "$(ARTIFACTS_DIR)/"
	cp "$(TS_DIR)/package.json" "$(TS_DIR)/pnpm-lock.yaml" "$(ARTIFACTS_DIR)/"
	cd "$(ARTIFACTS_DIR)" && pnpm install --prod --frozen-lockfile
	cd "$(ARTIFACTS_DIR)" && AWS_REGION=us-east-1 AWS_ACCESS_KEY_ID=offline AWS_SECRET_ACCESS_KEY=offline VERYFI_CLIENT_ID=offline VERYFI_API_KEY=offline $(NODE) --input-type=module -e 'const module = await import("./dist/cmd/http-lambda.js"); if (typeof module.handler !== "function") throw new Error("missing HTTP handler")'

build-SqsFunction: build
	test -n "$(ARTIFACTS_DIR)"
	rm -rf "$(ARTIFACTS_DIR)"
	mkdir -p "$(ARTIFACTS_DIR)"
	cp -R "$(TS_DIR)/dist" "$(ARTIFACTS_DIR)/"
	cp "$(TS_DIR)/package.json" "$(TS_DIR)/pnpm-lock.yaml" "$(ARTIFACTS_DIR)/"
	cd "$(ARTIFACTS_DIR)" && pnpm install --prod --frozen-lockfile
	cd "$(ARTIFACTS_DIR)" && AWS_REGION=us-east-1 AWS_ACCESS_KEY_ID=offline AWS_SECRET_ACCESS_KEY=offline VERYFI_CLIENT_ID=offline VERYFI_API_KEY=offline OUTPUT_QUEUE_URL=https://sqs.us-east-1.amazonaws.com/000000000000/offline $(NODE) --input-type=module -e 'const module = await import("./dist/cmd/sqs-lambda.js"); if (typeof module.handler !== "function") throw new Error("missing SQS handler")'
