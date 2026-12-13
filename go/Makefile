GO_DIR := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))

.PHONY: test build

test:
	cd "$(GO_DIR)" && go test -race ./...

build:
	cd "$(GO_DIR)" && go build ./...

build-HttpFunction:
	cd "$(GO_DIR)" && GOOS=linux GOARCH=arm64 CGO_ENABLED=0 go build -o "$(abspath $(ARTIFACTS_DIR))/bootstrap" ./cmd/http-lambda

build-SqsFunction:
	cd "$(GO_DIR)" && GOOS=linux GOARCH=arm64 CGO_ENABLED=0 go build -o "$(abspath $(ARTIFACTS_DIR))/bootstrap" ./cmd/sqs-lambda
