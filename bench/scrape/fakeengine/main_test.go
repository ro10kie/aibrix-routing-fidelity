// Unit tests of the fake engine's handlers. The runner runs them in the export
// before any measurement (bench/scrape/run-scrape-loop.sh).
package main

import (
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strconv"
	"testing"
)

const testPayload = "# HELP vllm:kv_cache_usage_perc KV-cache usage.\n" +
	"# TYPE vllm:kv_cache_usage_perc gauge\n" +
	"vllm:kv_cache_usage_perc{engine=\"0\",model_name=\"m\"} 0.25\n"

// wantContentType is what M4 measured a vLLM 0.34 CPU engine sending on every
// /metrics response (bench/testdata/vllm-0.34-cpu-metrics/capture.json).
const wantContentType = "text/plain; version=1.0.0; charset=utf-8"

// newTestEngine makes an engine with the given -encoding value.
func newTestEngine(t *testing.T, encoding string) *engine {
	t.Helper()
	e, err := newEngine([]byte(testPayload), encoding)
	if err != nil {
		t.Fatal(err)
	}
	return e
}

// get calls a handler directly, with or without Accept-Encoding: gzip.
func get(h http.HandlerFunc, path string, gzipOK bool) *httptest.ResponseRecorder {
	req := httptest.NewRequest(http.MethodGet, path, nil)
	if gzipOK {
		req.Header.Set("Accept-Encoding", "gzip")
	}
	rec := httptest.NewRecorder()
	h(rec, req)
	return rec
}

// With -encoding gzip: the compressed copy to a client that asks for gzip,
// the plain payload to one that does not.
func TestServeMetricsGzipAndPlain(t *testing.T) {
	e := newTestEngine(t, encodingGzip)

	// Asked for gzip: the compressed copy, which decompresses to the payload.
	rec := get(e.serveMetrics, "/metrics", true)
	if rec.Code != http.StatusOK || rec.Header().Get("Content-Encoding") != "gzip" {
		t.Fatalf("gzip request: status %d, Content-Encoding %q", rec.Code, rec.Header().Get("Content-Encoding"))
	}
	if ct := rec.Header().Get("Content-Type"); ct != wantContentType {
		t.Fatalf("gzip request: Content-Type %q, want %q", ct, wantContentType)
	}
	zr, err := gzip.NewReader(rec.Body)
	if err != nil {
		t.Fatal(err)
	}
	got, err := io.ReadAll(zr)
	if err != nil || string(got) != testPayload {
		t.Fatalf("gzip body does not decompress to the payload (err %v)", err)
	}

	// Not asked for gzip: the raw bytes, with no Content-Encoding.
	rec = get(e.serveMetrics, "/metrics", false)
	if rec.Header().Get("Content-Encoding") != "" || rec.Body.String() != testPayload {
		t.Fatalf("plain request: Content-Encoding %q, body differs", rec.Header().Get("Content-Encoding"))
	}
	if ct := rec.Header().Get("Content-Type"); ct != wantContentType {
		t.Fatalf("plain request: Content-Type %q, want %q", ct, wantContentType)
	}

	if e.requests.Load() != 2 || e.gzipRequests.Load() != 1 {
		t.Fatalf("requests %d (want 2), gzip requests %d (want 1)", e.requests.Load(), e.gzipRequests.Load())
	}
}

// With -encoding plain: the plain payload, with no Content-Encoding, even to a
// client that asks for gzip (as the gateway's client does), and no response
// counted as gzip.
func TestServeMetricsEncodingPlain(t *testing.T) {
	e := newTestEngine(t, encodingPlain)
	for _, gzipOK := range []bool{true, false} {
		rec := get(e.serveMetrics, "/metrics", gzipOK)
		if rec.Code != http.StatusOK {
			t.Fatalf("asked for gzip %v: status %d", gzipOK, rec.Code)
		}
		if ce := rec.Header().Get("Content-Encoding"); ce != "" {
			t.Fatalf("asked for gzip %v: Content-Encoding %q, want none", gzipOK, ce)
		}
		if ct := rec.Header().Get("Content-Type"); ct != wantContentType {
			t.Fatalf("asked for gzip %v: Content-Type %q, want %q", gzipOK, ct, wantContentType)
		}
		if rec.Body.String() != testPayload {
			t.Fatalf("asked for gzip %v: the body is not the plain payload", gzipOK)
		}
		if rec.Header().Get("Content-Length") != strconv.Itoa(len(testPayload)) {
			t.Fatalf("asked for gzip %v: Content-Length %q", gzipOK, rec.Header().Get("Content-Length"))
		}
	}
	if e.requests.Load() != 2 || e.gzipRequests.Load() != 0 {
		t.Fatalf("requests %d (want 2), gzip requests %d (want 0)", e.requests.Load(), e.gzipRequests.Load())
	}
}

// Any other -encoding value is refused.
func TestNewEngineRefusesAnotherEncoding(t *testing.T) {
	for _, bad := range []string{"", "br", "GZIP", "identity"} {
		if _, err := newEngine([]byte(testPayload), bad); err == nil {
			t.Fatalf("encoding %q was accepted", bad)
		}
	}
}

func TestOtherPathsNotCounted(t *testing.T) {
	e := newTestEngine(t, encodingGzip)
	if rec := get(e.serveMetrics, "/other", true); rec.Code != http.StatusNotFound {
		t.Fatalf("/other on a pod port: status %d, want 404", rec.Code)
	}
	if rec := get(e.servePayload, "/payload", true); rec.Body.String() != testPayload {
		t.Fatal("/payload does not return the raw payload")
	}
	if e.requests.Load() != 0 {
		t.Fatalf("requests %d, want 0", e.requests.Load())
	}
}

func TestStats(t *testing.T) {
	e := newTestEngine(t, encodingGzip)
	get(e.serveMetrics, "/metrics", true)

	var s stats
	if err := json.Unmarshal(get(e.serveStats, "/stats", false).Body.Bytes(), &s); err != nil {
		t.Fatal(err)
	}
	sum := sha256.Sum256([]byte(testPayload))
	var gz bytes.Buffer
	zw := gzip.NewWriter(&gz)
	_, _ = zw.Write([]byte(testPayload))
	_ = zw.Close()

	if s.Requests != 1 || s.GzipRequests != 1 {
		t.Fatalf("stats counts %d and %d, want 1 and 1", s.Requests, s.GzipRequests)
	}
	if s.PayloadBytes != len(testPayload) || s.GzipBytes != gz.Len() {
		t.Fatalf("stats bytes %d and %d, want %d and %d", s.PayloadBytes, s.GzipBytes, len(testPayload), gz.Len())
	}
	if s.PayloadSHA256 != hex.EncodeToString(sum[:]) {
		t.Fatal("stats sha256 differs from the payload's")
	}
	if s.Encoding != encodingGzip {
		t.Fatalf("stats encoding %q, want %q", s.Encoding, encodingGzip)
	}
	if s.CPUUserS < 0 || s.CPUSysS < 0 {
		t.Fatal("negative CPU time")
	}
}

// /stats reports the plain encoding and no gzip responses.
func TestStatsEncodingPlain(t *testing.T) {
	e := newTestEngine(t, encodingPlain)
	get(e.serveMetrics, "/metrics", true)

	var s stats
	if err := json.Unmarshal(get(e.serveStats, "/stats", false).Body.Bytes(), &s); err != nil {
		t.Fatal(err)
	}
	if s.Encoding != encodingPlain || s.Requests != 1 || s.GzipRequests != 0 {
		t.Fatalf("stats encoding %q, requests %d, gzip requests %d; want plain, 1, 0",
			s.Encoding, s.Requests, s.GzipRequests)
	}
}
