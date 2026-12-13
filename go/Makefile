GO_DIR := $(dir $(abspath $(lastword $(MAKEFILE_LIST))))
GO_FILES := $(shell find "$(GO_DIR)" -type f -name '*.go')
STATICCHECK_VERSION ?= v0.8.2

.PHONY: test check lint fmt build

test: check

check: lint
	test -z "$$(gofmt -l $(GO_FILES))"
	cd "$(GO_DIR)" && go test -race ./...

lint:
	cd "$(GO_DIR)" && go vet ./...
	cd "$(GO_DIR)" && go run honnef.co/go/tools/cmd/staticcheck@$(STATICCHECK_VERSION) ./...

fmt:
	gofmt -w $(GO_FILES)

build:
	cd "$(GO_DIR)" && go build ./...

build-HttpFunction:
	cd "$(GO_DIR)" && GOOS=linux GOARCH=arm64 CGO_ENABLED=0 go build -o "$(abspath $(ARTIFACTS_DIR))/bootstrap" ./cmd/http-lambda

build-SqsFunction:
	cd "$(GO_DIR)" && GOOS=linux GOARCH=arm64 CGO_ENABLED=0 go build -o "$(abspath $(ARTIFACTS_DIR))/bootstrap" ./cmd/sqs-lambda
