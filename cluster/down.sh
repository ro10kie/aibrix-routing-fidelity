#!/usr/bin/env bash
# Delete the local kind cluster. Built images stay in Docker.
#
# Usage: cluster/down.sh
# Env:   CLUSTER_NAME (default: aibrix-rf)
set -euo pipefail
kind delete cluster --name "${CLUSTER_NAME:-aibrix-rf}"
