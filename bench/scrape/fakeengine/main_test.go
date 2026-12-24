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
	"reflect"
	"sort"
	"strconv"
	"strings"
	"testing"
	"time"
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

// Without -workload, setWorkload changes nothing and /stats has the fields it
// had, with no "workload" key.
func TestNoWorkload(t *testing.T) {
	e := newTestEngine(t, encodingPlain)
	if err := e.setWorkload("", nil, 4); err != nil {
		t.Fatal(err)
	}
	if e.workload != "" || e.frames != nil || e.bodies[1] != nil || e.perPod != nil {
		t.Fatal("setWorkload without a workload changed the engine")
	}
	var keys map[string]any
	if err := json.Unmarshal(get(e.serveStats, "/stats", false).Body.Bytes(), &keys); err != nil {
		t.Fatal(err)
	}
	var got []string
	for k := range keys {
		got = append(got, k)
	}
	sort.Strings(got)
	want := []string{"cpu_sys_s", "cpu_user_s", "encoding", "gzip_bytes", "gzip_requests", "payload_bytes", "payload_sha256", "requests"}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("/stats keys %v, want %v", got, want)
	}
}

// setWorkload refuses what the engine cannot serve as asked.
func TestSetWorkloadRefuses(t *testing.T) {
	frames := [][]byte{[]byte("a\n")}
	for _, tc := range []struct {
		name, encoding, workload, payload string
		frames                            [][]byte
	}{
		{"an unknown workload", encodingPlain, "busy", testPayload, nil},
		{"a workload with gzip", encodingGzip, workloadIdle, testPayload, nil},
		{"frames without a workload", encodingPlain, "", testPayload, frames},
		{"frames with idle", encodingPlain, workloadIdle, testPayload, frames},
		{"frames with completing", encodingPlain, workloadCompleting, testPayload, frames},
		{"replay without frames", encodingPlain, workloadReplay, testPayload, nil},
		{"replay with 743 frames", encodingPlain, workloadReplay, testPayload, make([][]byte, 743)},
		{"replay with 1486 frames", encodingPlain, workloadReplay, testPayload, make([][]byte, 1486)},
		{"completing without a listed family", encodingPlain, workloadCompleting, "# TYPE other gauge\nother 1\n", nil},
		{"completing without a last newline", encodingPlain, workloadCompleting, strings.TrimSuffix(testPayload, "\n"), nil},
		{"completing with a value that does not parse", encodingPlain, workloadCompleting,
			"# TYPE vllm:num_requests_running gauge\nvllm:num_requests_running{model_name=\"m\"} x\n", nil},
		{"completing with NaN, which stays NaN", encodingPlain, workloadCompleting,
			"# TYPE vllm:num_requests_running gauge\nvllm:num_requests_running{model_name=\"m\"} NaN\n", nil},
	} {
		e, err := newEngine([]byte(tc.payload), tc.encoding)
		if err != nil {
			t.Fatal(err)
		}
		if err := e.setWorkload(tc.workload, tc.frames, 2); err == nil {
			t.Fatalf("%s: accepted", tc.name)
		}
		if e.workload != "" {
			t.Fatalf("%s: the workload was set although it was refused", tc.name)
		}
	}
}

// The frame rule: (floor(t / 50 ms) + (i × 743) mod n) mod n.
func TestFrameIndex(t *testing.T) {
	const ms = time.Millisecond
	for _, tc := range []struct {
		pod     int
		elapsed time.Duration
		n, want int
	}{
		{0, 0, 1200, 0},
		{0, 49*ms + 999*time.Microsecond, 1200, 0}, // still the first slot
		{0, 50 * ms, 1200, 1},
		{0, 60 * time.Second, 1200, 0},           // slot 1200: the capture starts again
		{1, 0, 1200, 743},                        // 743 mod 1200
		{2, 0, 1200, 286},                        // 1486 mod 1200
		{1, 457 * 50 * ms, 1200, 0},              // (457 + 743) mod 1200
		{1, 458*50*ms + 25*ms, 1200, 1},          // (458 + 743) mod 1200
		{999, 0, 1200, 657},                      // 999 × 743 = 742257 = 618 × 1200 + 657
		{3, 10 * 50 * ms, 7, (10 + 3*743%7) % 7}, // another n
	} {
		if got := frameIndex(tc.pod, tc.elapsed, tc.n); got != tc.want {
			t.Fatalf("pod %d at %v of %d frames: frame %d, want %d", tc.pod, tc.elapsed, tc.n, got, tc.want)
		}
	}
	// With n coprime to 743, pods 0 ... n-1 start at n different frames.
	seen := map[int]bool{}
	for i := 0; i < 1200; i++ {
		seen[frameIndex(i, 0, 1200)] = true
	}
	if len(seen) != 1200 {
		t.Fatalf("1200 pods start at %d different frames, want 1200", len(seen))
	}
}

// loadFrames reads one body a line and refuses a line without one.
func TestLoadFrames(t *testing.T) {
	good := `{"slot":0,"body":"a 1\n"}` + "\n" + `{"body":"b 2\n","status":200}` + "\n"
	for _, text := range []string{good, strings.TrimSuffix(good, "\n")} {
		frames, err := loadFrames([]byte(text))
		if err != nil {
			t.Fatal(err)
		}
		if len(frames) != 2 || string(frames[0]) != "a 1\n" || string(frames[1]) != "b 2\n" {
			t.Fatalf("frames %q", frames)
		}
	}
	for _, bad := range []string{"", "\n", `{"body":"a"}` + "\n\n" + `{"body":"b"}`, `{"slot":0}`, `{"body":""}`, `{"body":null}`, "not json"} {
		if _, err := loadFrames([]byte(bad)); err == nil {
			t.Fatalf("frames %q were accepted", bad)
		}
	}
}

// changedBody grows every value of the listed families by 1 and keeps every
// other line, by the rule of BenchmarkPodMetricsScrapeChanging.
func TestChangedBody(t *testing.T) {
	payload := "# HELP vllm:num_requests_running Running.\n" +
		"# TYPE vllm:num_requests_running gauge\n" +
		"vllm:num_requests_running{engine=\"0\",model_name=\"m\"} 0.0\n" +
		"# HELP vllm:cache_config_info Info.\n" +
		"# TYPE vllm:cache_config_info gauge\n" +
		"vllm:cache_config_info{block_size=\"16\"} 1.0\n" +
		"# HELP vllm:e2e_request_latency_seconds Latency.\n" +
		"# TYPE vllm:e2e_request_latency_seconds histogram\n" +
		"vllm:e2e_request_latency_seconds_bucket{le=\"0.3\",model_name=\"m\"} 3.0\n" +
		"vllm:e2e_request_latency_seconds_bucket{le=\"+Inf\",model_name=\"m\"} 4.0\n" +
		"vllm:e2e_request_latency_seconds_count{model_name=\"m\"} 4.0\n" +
		"vllm:e2e_request_latency_seconds_sum{model_name=\"m\"} 1.8529223719056e+09\n"
	want := "# HELP vllm:num_requests_running Running.\n" +
		"# TYPE vllm:num_requests_running gauge\n" +
		"vllm:num_requests_running{engine=\"0\",model_name=\"m\"} 1\n" +
		"# HELP vllm:cache_config_info Info.\n" +
		"# TYPE vllm:cache_config_info gauge\n" +
		"vllm:cache_config_info{block_size=\"16\"} 1.0\n" +
		"# HELP vllm:e2e_request_latency_seconds Latency.\n" +
		"# TYPE vllm:e2e_request_latency_seconds histogram\n" +
		"vllm:e2e_request_latency_seconds_bucket{le=\"0.3\",model_name=\"m\"} 4\n" +
		"vllm:e2e_request_latency_seconds_bucket{le=\"+Inf\",model_name=\"m\"} 5\n" +
		"vllm:e2e_request_latency_seconds_count{model_name=\"m\"} 5\n" +
		"vllm:e2e_request_latency_seconds_sum{model_name=\"m\"} 1.8529223729056e+09\n"
	got, changed, err := changedBody([]byte(payload), requestEndFamilies)
	if err != nil {
		t.Fatal(err)
	}
	if string(got) != want {
		t.Fatalf("changed body:\n%s\nwant:\n%s", got, want)
	}
	if !reflect.DeepEqual(changed, []string{"vllm:e2e_request_latency_seconds", "vllm:num_requests_running"}) {
		t.Fatalf("changed %v", changed)
	}
	if len(requestEndFamilies) != 15 {
		t.Fatalf("%d listed families, want the benchmark's fifteen", len(requestEndFamilies))
	}
}

// replay: pod i at time t gets the frame of the rule.
func TestReplayBody(t *testing.T) {
	e := newTestEngine(t, encodingPlain)
	frames := [][]byte{[]byte("f0\n"), []byte("f1\n"), []byte("f2\n")} // 743 mod 3 = 2
	if err := e.setWorkload(workloadReplay, frames, 2); err != nil {
		t.Fatal(err)
	}
	e.start = time.Unix(1000, 0)
	for _, tc := range []struct {
		pod   int
		after time.Duration
		want  string
	}{
		{0, 0, "f0\n"},
		{0, 125 * time.Millisecond, "f2\n"}, // slot 2
		{1, 0, "f2\n"},                      // offset 2
		{1, 50 * time.Millisecond, "f0\n"},  // (1 + 2) mod 3
		{1, 125 * time.Millisecond, "f1\n"}, // (2 + 2) mod 3
	} {
		if got := string(e.body(tc.pod, e.start.Add(tc.after))); got != tc.want {
			t.Fatalf("pod %d at %v: %q, want %q", tc.pod, tc.after, got, tc.want)
		}
	}
}

// A pod port with a workload answers as serveMetrics does with -encoding
// plain, with the workload's body, and counts finished responses only.
func TestServePod(t *testing.T) {
	e := newTestEngine(t, encodingPlain)
	if err := e.setWorkload(workloadReplay, [][]byte{[]byte("only\n")}, 1); err != nil {
		t.Fatal(err)
	}
	e.start = time.Now()
	for _, gzipOK := range []bool{true, false} {
		rec := get(e.servePod(0), "/metrics", gzipOK)
		if rec.Code != http.StatusOK || rec.Body.String() != "only\n" {
			t.Fatalf("asked for gzip %v: status %d, body %q", gzipOK, rec.Code, rec.Body.String())
		}
		if ce := rec.Header().Get("Content-Encoding"); ce != "" {
			t.Fatalf("Content-Encoding %q, want none", ce)
		}
		if ct := rec.Header().Get("Content-Type"); ct != wantContentType {
			t.Fatalf("Content-Type %q, want %q", ct, wantContentType)
		}
		if rec.Header().Get("Content-Length") != "5" {
			t.Fatalf("Content-Length %q", rec.Header().Get("Content-Length"))
		}
	}
	if rec := get(e.servePod(0), "/other", true); rec.Code != http.StatusNotFound {
		t.Fatalf("/other: status %d, want 404", rec.Code)
	}
	if e.requests.Load() != 2 || e.gzipRequests.Load() != 0 {
		t.Fatalf("requests %d (want 2), gzip requests %d (want 0)", e.requests.Load(), e.gzipRequests.Load())
	}
}

// idle: the payload on every request of every port.
func TestServePodIdle(t *testing.T) {
	e := newTestEngine(t, encodingPlain)
	if err := e.setWorkload(workloadIdle, nil, 2); err != nil {
		t.Fatal(err)
	}
	for _, pod := range []int{0, 1, 0, 1} {
		if rec := get(e.servePod(pod), "/metrics", true); rec.Body.String() != testPayload {
			t.Fatalf("pod %d: the body is not the payload", pod)
		}
	}
}

// completing: each port's requests get A, B, A, ..., each port on its own.
func TestServePodCompleting(t *testing.T) {
	e := newTestEngine(t, encodingPlain)
	if err := e.setWorkload(workloadCompleting, nil, 2); err != nil {
		t.Fatal(err)
	}
	a := testPayload
	b := strings.Replace(testPayload, "} 0.25\n", "} 1.25\n", 1)
	for k, step := range []struct {
		pod  int
		want string
	}{{0, a}, {0, b}, {1, a}, {0, a}, {1, b}, {0, b}} {
		if got := get(e.servePod(step.pod), "/metrics", true).Body.String(); got != step.want {
			t.Fatalf("request %d, pod %d: %q, want %q", k, step.pod, got, step.want)
		}
	}
	if !reflect.DeepEqual(e.changed, []string{"vllm:kv_cache_usage_perc"}) {
		t.Fatalf("changed %v", e.changed)
	}
}

// The last field of the ready line, and /stats with a workload.
func TestWorkloadReadyAndStats(t *testing.T) {
	for _, tc := range []struct {
		workload string
		frames   [][]byte
		detail   string
	}{
		{workloadIdle, nil, "-"},
		{workloadReplay, [][]byte{[]byte("x\n"), []byte("y\n")}, "frames=2"},
		{workloadCompleting, nil, "changed=vllm:kv_cache_usage_perc"},
	} {
		e := newTestEngine(t, encodingPlain)
		if err := e.setWorkload(tc.workload, tc.frames, 1); err != nil {
			t.Fatal(err)
		}
		if got := e.readyDetail(); got != tc.detail {
			t.Fatalf("%s: ready detail %q, want %q", tc.workload, got, tc.detail)
		}
		var s stats
		if err := json.Unmarshal(get(e.serveStats, "/stats", false).Body.Bytes(), &s); err != nil {
			t.Fatal(err)
		}
		if s.Workload != tc.workload || s.Encoding != encodingPlain {
			t.Fatalf("stats workload %q, encoding %q; want %q, plain", s.Workload, s.Encoding, tc.workload)
		}
	}
}
