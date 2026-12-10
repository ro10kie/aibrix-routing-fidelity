// Unit tests of M3's fake engine. The runner runs them in the export before
// any measurement (bench/scrape/run-route-loop.sh). The first six are M2's
// (bench/scrape/fakeengine/main_test.go), adapted to the per-port handler.
package main

import (
	"bufio"
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"strconv"
	"sync/atomic"
	"testing"
	"time"
)

const testPayload = "# HELP vllm:kv_cache_usage_perc KV-cache usage.\n" +
	"# TYPE vllm:kv_cache_usage_perc gauge\n" +
	"vllm:kv_cache_usage_perc{engine=\"0\",model_name=\"m\"} 0.25\n"

// wantContentType is what M4 measured a vLLM 0.34 CPU engine sending on every
// /metrics response (bench/testdata/vllm-0.34-cpu-metrics/capture.json).
const wantContentType = "text/plain; version=1.0.0; charset=utf-8"

// newTestEngine makes an engine with the given -encoding value and one pod
// port that is not listening (the handlers are called directly).
func newTestEngine(t *testing.T, encoding string) *engine {
	t.Helper()
	e, err := newEngine([]byte(testPayload), encoding)
	if err != nil {
		t.Fatal(err)
	}
	e.perPort = make([]atomic.Int64, 1)
	e.closedFlag = make([]atomic.Bool, 1)
	e.servers = make([]*http.Server, 1)
	return e
}

// newListeningEngine makes a plain engine with ports pod ports listening on
// ephemeral loopback ports and a control server.
func newListeningEngine(t *testing.T, ports int) (*engine, string) {
	t.Helper()
	e, err := newEngine([]byte(testPayload), encodingPlain)
	if err != nil {
		t.Fatal(err)
	}
	if err := e.startPorts(0, ports); err != nil {
		t.Fatal(err)
	}
	control := httptest.NewServer(e.controlHandler())
	t.Cleanup(func() {
		control.Close()
		e.mu.Lock()
		defer e.mu.Unlock()
		for _, srv := range e.servers {
			_ = srv.Close()
		}
	})
	return e, control.URL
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

func port0(e *engine) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) { e.serveMetrics(0, w, r) }
}

// With -encoding gzip: the compressed copy to a client that asks for gzip,
// the plain payload to one that does not.
func TestServeMetricsGzipAndPlain(t *testing.T) {
	e := newTestEngine(t, encodingGzip)

	rec := get(port0(e), "/metrics", true)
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

	rec = get(port0(e), "/metrics", false)
	if rec.Header().Get("Content-Encoding") != "" || rec.Body.String() != testPayload {
		t.Fatalf("plain request: Content-Encoding %q, body differs", rec.Header().Get("Content-Encoding"))
	}
	if ct := rec.Header().Get("Content-Type"); ct != wantContentType {
		t.Fatalf("plain request: Content-Type %q, want %q", ct, wantContentType)
	}

	if e.requests.Load() != 2 || e.gzipRequests.Load() != 1 || e.perPort[0].Load() != 2 {
		t.Fatalf("requests %d (want 2), gzip requests %d (want 1), port 0 %d (want 2)",
			e.requests.Load(), e.gzipRequests.Load(), e.perPort[0].Load())
	}
}

// With -encoding plain: the plain payload, with no Content-Encoding, even to a
// client that asks for gzip, and no response counted as gzip.
func TestServeMetricsEncodingPlain(t *testing.T) {
	e := newTestEngine(t, encodingPlain)
	for _, gzipOK := range []bool{true, false} {
		rec := get(port0(e), "/metrics", gzipOK)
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
	if rec := get(port0(e), "/other", true); rec.Code != http.StatusNotFound {
		t.Fatalf("/other on a pod port: status %d, want 404", rec.Code)
	}
	if rec := get(e.servePayload, "/payload", true); rec.Body.String() != testPayload {
		t.Fatal("/payload does not return the raw payload")
	}
	if e.requests.Load() != 0 || e.perPort[0].Load() != 0 {
		t.Fatalf("requests %d, port 0 %d, want 0", e.requests.Load(), e.perPort[0].Load())
	}
}

func TestStats(t *testing.T) {
	e := newTestEngine(t, encodingGzip)
	get(port0(e), "/metrics", true)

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
	if len(s.PerPort) != 1 || s.PerPort[0] != 1 || s.Closed || s.CloseAtNs != 0 || s.CloseStartedNs != 0 ||
		s.ClosedAtNs != 0 || s.ClosedPorts != 0 || s.ResponsesAfterClose != 0 {
		t.Fatalf("M3's stats fields %+v", s)
	}
}

// /stats reports the plain encoding and no gzip responses.
func TestStatsEncodingPlain(t *testing.T) {
	e := newTestEngine(t, encodingPlain)
	get(port0(e), "/metrics", true)

	var s stats
	if err := json.Unmarshal(get(e.serveStats, "/stats", false).Body.Bytes(), &s); err != nil {
		t.Fatal(err)
	}
	if s.Encoding != encodingPlain || s.Requests != 1 || s.GzipRequests != 0 {
		t.Fatalf("stats encoding %q, requests %d, gzip requests %d; want plain, 1, 0",
			s.Encoding, s.Requests, s.GzipRequests)
	}
}

// The /stats keys in order (I7): M2's, then M3's.
func TestStatsKeys(t *testing.T) {
	e := newTestEngine(t, encodingPlain)
	body := get(e.serveStats, "/stats", false).Body.Bytes()
	dec := json.NewDecoder(bytes.NewReader(body))
	var keys []string
	if _, err := dec.Token(); err != nil {
		t.Fatal(err)
	}
	for dec.More() {
		k, err := dec.Token()
		if err != nil {
			t.Fatal(err)
		}
		keys = append(keys, k.(string))
		var v json.RawMessage
		if err := dec.Decode(&v); err != nil {
			t.Fatal(err)
		}
	}
	want := fmt.Sprint([]string{"requests", "gzip_requests", "payload_bytes", "gzip_bytes", "payload_sha256",
		"encoding", "cpu_user_s", "cpu_sys_s", "per_port", "closed", "close_at_ns", "close_started_ns",
		"closed_at_ns", "closed_ports", "responses_after_close"})
	if fmt.Sprint(keys) != want {
		t.Fatalf("keys %v\nwant %v", keys, want)
	}
}

func fetchStats(t *testing.T, control string) stats {
	t.Helper()
	resp, err := http.Get(control + "/stats")
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	var s stats
	if err := json.NewDecoder(resp.Body).Decode(&s); err != nil {
		t.Fatal(err)
	}
	return s
}

func post(t *testing.T, url string) (int, string) {
	t.Helper()
	resp, err := http.Post(url, "text/plain", nil)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	b, _ := io.ReadAll(resp.Body)
	return resp.StatusCode, string(b)
}

// scrape GETs /metrics from a pod port on a fresh connection.
func scrape(addr string) error {
	c := &http.Client{Transport: &http.Transport{DisableKeepAlives: true}, Timeout: 2 * time.Second}
	resp, err := c.Get("http://" + addr + "/metrics")
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if _, err := io.Copy(io.Discard, resp.Body); err != nil {
		return err
	}
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("status %d", resp.StatusCode)
	}
	return nil
}

func TestPerPortCounts(t *testing.T) {
	e, control := newListeningEngine(t, 3)
	for _, i := range []int{0, 2, 0} {
		if err := scrape(e.addrs[i]); err != nil {
			t.Fatal(err)
		}
	}
	s := fetchStats(t, control)
	if fmt.Sprint(s.PerPort) != "[2 0 1]" || s.Requests != 3 {
		t.Fatalf("per_port %v, requests %d; want [2 0 1], 3", s.PerPort, s.Requests)
	}
}

// keepAlive holds one HTTP/1.1 connection to a pod port after one scrape, as
// the gateway's client does between scrapes.
func keepAlive(t *testing.T, addr string) net.Conn {
	t.Helper()
	c, err := net.Dial("tcp", addr)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := io.WriteString(c, "GET /metrics HTTP/1.1\r\nHost: pod\r\n\r\n"); err != nil {
		t.Fatal(err)
	}
	resp, err := http.ReadResponse(bufio.NewReader(c), nil)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := io.Copy(io.Discard, resp.Body); err != nil || resp.Close {
		t.Fatalf("keep-alive scrape: err %v, close %v", err, resp.Close)
	}
	resp.Body.Close()
	return c
}

// A close at a given time closes the listeners and the idle keep-alive
// connections of the first k ports only; /open serves again on the same ports.
func TestCloseAndOpen(t *testing.T) {
	e, control := newListeningEngine(t, 3)
	held := keepAlive(t, e.addrs[0])
	defer held.Close()
	addrs := append([]string(nil), e.addrs...)

	at := monoNs() + int64(100*time.Millisecond)
	if code, body := post(t, fmt.Sprintf("%s/close?at=%d&ports=2", control, at)); code != http.StatusOK || body != "ok\n" {
		t.Fatalf("/close: %d %q", code, body)
	}
	s := fetchStats(t, control)
	if s.Closed || s.CloseAtNs != at || s.ClosedAtNs != 0 || s.ClosedPorts != 0 {
		t.Fatalf("pending close: %+v", s)
	}
	if err := scrape(addrs[0]); err != nil {
		t.Fatalf("port 0 closed before the close time: %v", err)
	}
	if code, _ := post(t, fmt.Sprintf("%s/close?at=%d&ports=1", control, at)); code != http.StatusConflict {
		t.Fatalf("second /close while pending: %d, want 409", code)
	}
	if code, _ := post(t, control+"/open"); code != http.StatusConflict {
		t.Fatalf("/open while pending: %d, want 409", code)
	}

	deadline := time.Now().Add(5 * time.Second)
	for !fetchStats(t, control).Closed {
		if time.Now().After(deadline) {
			t.Fatal("the close did not complete")
		}
		time.Sleep(5 * time.Millisecond)
	}
	s = fetchStats(t, control)
	if s.CloseAtNs != 0 || s.CloseStartedNs < at || s.ClosedAtNs < s.CloseStartedNs || s.ClosedPorts != 2 {
		t.Fatalf("completed close: %+v (at %d)", s, at)
	}
	// The held idle connection was closed by the engine.
	_ = held.SetReadDeadline(time.Now().Add(2 * time.Second))
	if _, err := held.Read(make([]byte, 1)); err == nil {
		t.Fatal("the idle keep-alive connection is still open")
	} else if ne, ok := err.(net.Error); ok && ne.Timeout() {
		t.Fatal("the idle keep-alive connection was not closed")
	}
	if scrape(addrs[0]) == nil || scrape(addrs[1]) == nil {
		t.Fatal("a closed port still answers")
	}
	if err := scrape(addrs[2]); err != nil {
		t.Fatalf("port 2 was not to be closed: %v", err)
	}
	if code, _ := post(t, fmt.Sprintf("%s/close?at=%d&ports=1", control, monoNs())); code != http.StatusConflict {
		t.Fatalf("/close while closed: %d, want 409", code)
	}
	if s := fetchStats(t, control); s.ResponsesAfterClose != 0 || fmt.Sprint(s.PerPort) != "[2 0 1]" {
		t.Fatalf("after the close: %+v", s)
	}

	if code, body := post(t, control+"/open"); code != http.StatusOK || body != "ok\n" {
		t.Fatalf("/open: %d %q", code, body)
	}
	if fmt.Sprint(e.addrs) != fmt.Sprint(addrs) {
		t.Fatalf("reopened on %v, want %v", e.addrs, addrs)
	}
	for _, a := range addrs {
		if err := scrape(a); err != nil {
			t.Fatalf("after /open, %s: %v", a, err)
		}
	}
	s = fetchStats(t, control)
	if s.Closed || s.CloseAtNs != 0 || s.CloseStartedNs != 0 || s.ClosedAtNs != 0 || s.ClosedPorts != 0 ||
		s.ResponsesAfterClose != 0 || fmt.Sprint(s.PerPort) != "[3 1 2]" {
		t.Fatalf("after /open: %+v", s)
	}
	if code, _ := post(t, control+"/open"); code != http.StatusConflict {
		t.Fatalf("second /open: %d, want 409", code)
	}
	// A new close works after a reopen.
	if code, _ := post(t, fmt.Sprintf("%s/close?at=%d&ports=3", control, monoNs())); code != http.StatusOK {
		t.Fatalf("/close after /open: %d", code)
	}
}

// A response on a port whose flag is set counts in responses_after_close; the
// next /close resets it.
func TestResponsesAfterCloseReset(t *testing.T) {
	e, control := newListeningEngine(t, 1)
	e.closedFlag[0].Store(true)
	if err := scrape(e.addrs[0]); err != nil {
		t.Fatal(err)
	}
	if s := fetchStats(t, control); s.ResponsesAfterClose != 1 {
		t.Fatalf("responses_after_close %d, want 1", s.ResponsesAfterClose)
	}
	at := monoNs() + int64(time.Hour) // stays pending
	if code, _ := post(t, fmt.Sprintf("%s/close?at=%d&ports=1", control, at)); code != http.StatusOK {
		t.Fatalf("/close: %d", code)
	}
	if s := fetchStats(t, control); s.ResponsesAfterClose != 0 || s.CloseAtNs != at {
		t.Fatalf("after /close: %+v", s)
	}
}

func TestCloseBadParameters(t *testing.T) {
	e, control := newListeningEngine(t, 3)
	now := monoNs()
	for _, q := range []string{"", "at=1", "ports=1", "at=0&ports=1", "at=-5&ports=1", "at=x&ports=1",
		fmt.Sprintf("at=%d&ports=0", now), fmt.Sprintf("at=%d&ports=4", now), fmt.Sprintf("at=%d&ports=x", now)} {
		if code, _ := post(t, control+"/close?"+q); code != http.StatusBadRequest {
			t.Errorf("/close?%s: %d, want 400", q, code)
		}
	}
	resp, err := http.Get(fmt.Sprintf("%s/close?at=%d&ports=1", control, now))
	if err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	if resp.StatusCode != http.StatusMethodNotAllowed {
		t.Fatalf("GET /close: %d, want 405", resp.StatusCode)
	}
	if s := fetchStats(t, control); s.CloseAtNs != 0 || s.Closed {
		t.Fatalf("a refused /close changed the state: %+v", s)
	}
	_ = e
}
