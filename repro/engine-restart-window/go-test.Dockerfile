# Runs a Go test of an AIBrix checkout with ZMQ support, reusing the apt layers
# and the Go module and build caches of AIBrix's own gateway image build
# (build/container/Dockerfile.gateway), so nothing new is downloaded when that
# image was built on this machine.
FROM golang:1.22
WORKDIR /workspace
RUN apt-get update && apt-get install -y \
    libkrb5-dev libzmq3-dev
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    pkg-config \
    libkrb5-dev \
    libzmq3-dev \
    libsodium-dev \
    build-essential \
    && rm -rf /var/lib/apt/lists/*
COPY go.mod go.mod
COPY go.sum go.sum
RUN --mount=type=cache,target=/go/pkg/mod,sharing=locked \
    --mount=type=cache,target=/root/.cache/go-build,sharing=locked \
    go mod download
COPY . .
COPY --from=repro restart_repro_test.go pkg/kvevent/restart_repro_test.go
ENV CGO_ENABLED=1
ARG TEST_RUN=TestReproEngineRestartInPlacePurgesPrefixes
# Changes on every run so the test step is never taken from the layer cache.
ARG RUN_ID
RUN --mount=type=cache,target=/go/pkg/mod,sharing=locked \
    --mount=type=cache,target=/root/.cache/go-build,sharing=locked \
    echo "run ${RUN_ID}" && go test -tags=zmq -count=1 -v -run "${TEST_RUN}" ./pkg/kvevent/
