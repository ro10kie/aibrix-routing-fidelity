// The fake engine of M2 (docs/design.md, section 5.17). It is not part of
// AIBrix: bench/scrape/run-scrape-loop.sh copies it into an exported tree of
// the AIBrix commit, at rf-fake-engine/, and builds it there.
//
// It serves one payload as an engine's /metrics on many ports, one port per
// pod of the test, so that the gateway's HTTP client keeps one idle connection
// per pod, as it does for pods with distinct IPs.
//
// What 5.17 fixes about it:
//   - it runs as a separate process, so that its CPU is not counted as the
//     gateway's, and the runner pins it to other CPUs than the test;
//   - it adds no delay;
//   - with -encoding gzip, it answers a request that asks for gzip with a copy
//     compressed once at start, so that compression is not part of what is
//     timed. The gateway's HTTP client asks for gzip (Go's transport adds
//     Accept-Encoding: gzip). Amendment E5 makes plain the default (below).
//
// The encoding is a switch (amendment E2 of 5.17). M4 measured a vLLM 0.34
// CPU engine that did not compress /metrics: no Content-Encoding on any of
// its responses to a request with Accept-Encoding: gzip
// (bench/testdata/vllm-0.34-cpu-metrics/capture.json):
//   - -encoding plain (the default): always the plain payload, with no
//     Content-Encoding, whatever the client asks for, as that engine did;
//   - -encoding gzip: the compressed copy to a client that asks for gzip,
//     the plain payload to one that does not.
//
// Amendment E5 of 5.17: the quoted numbers use plain; gzip stays for runs
// that are not quoted.
//
// A control port answers /stats (counts and this process's CPU time, as JSON)
// and /payload (the raw payload, so the test can read the model name from it).
// Neither is counted as a scrape.
//
// Usage:
//
//	fake-engine -payload FILE -ports N [-encoding plain] [-base-port 18000] [-control-port 17999]
//
// It prints one line on stdout once every port is listening:
//
//	ready <ports> <payload bytes> <gzip bytes> <payload sha256> <encoding>
//
// and exits 0 on SIGTERM or SIGINT.
package main

import (
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"flag"
	"fmt"
	"net"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"strings"
	"sync/atomic"
	"syscall"
)

// The two values of -encoding.
const (
	encodingGzip  = "gzip"
	encodingPlain = "plain"
)

// engine holds the payload in two forms and counts the responses.
type engine struct {
	raw      []byte // the payload as read from the file
	gz       []byte // the same bytes, compressed once at start
	sha      string // sha256 of raw, in hex
	encoding string // encodingGzip or encodingPlain

	// Counted after the body is written, so they count finished responses.
	// atomic, because every port's server calls the handler concurrently.
	requests     atomic.Int64
	gzipRequests atomic.Int64
}

// newEngine compresses the payload once, at gzip's default level. The
// compressed copy is made in both encodings, so that /stats and the ready
// line report its size either way; with encodingPlain it is never served.
func newEngine(raw []byte, encoding string) (*engine, error) {
	if encoding != encodingGzip && encoding != encodingPlain {
		return nil, fmt.Errorf("encoding must be %q or %q, not %q", encodingGzip, encodingPlain, encoding)
	}
	var buf bytes.Buffer
	zw := gzip.NewWriter(&buf)
	if _, err := zw.Write(raw); err != nil {
		return nil, err
	}
	if err := zw.Close(); err != nil {
		return nil, err
	}
	sum := sha256.Sum256(raw)
	return &engine{raw: raw, gz: buf.Bytes(), sha: hex.EncodeToString(sum[:]), encoding: encoding}, nil
}

// serveMetrics is the handler of every pod port.
func (e *engine) serveMetrics(w http.ResponseWriter, r *http.Request) {
	if r.URL.Path != "/metrics" {
		http.NotFound(w, r) // not a scrape, so not counted
		return
	}
	// The content type M4 measured from a vLLM 0.34 CPU engine on every scrape,
	// idle and under replay (bench/testdata/vllm-0.34-cpu-metrics/capture.json,
	// "content_types"). AIBrix does not read it: at main 20865462,
	// fetchMetricsFromURL checks only the status code
	// (pkg/metrics/engine_fetcher.go:917) and hands the body straight to
	// parseFamilies (engine_fetcher.go:926), which reads bytes alone
	// (pkg/metrics/family_filter.go:38). It is set only to match the engine.
	w.Header().Set("Content-Type", "text/plain; version=1.0.0; charset=utf-8")
	body := e.raw
	// The compressed copy goes only to a client that asks for gzip, and only
	// when the engine is set to gzip.
	gzipped := e.encoding == encodingGzip && strings.Contains(r.Header.Get("Accept-Encoding"), "gzip")
	if gzipped {
		w.Header().Set("Content-Encoding", "gzip")
		body = e.gz
	}
	w.Header().Set("Content-Length", strconv.Itoa(len(body)))
	if _, err := w.Write(body); err != nil {
		return // the client went away: not a finished response
	}
	e.requests.Add(1)
	if gzipped {
		e.gzipRequests.Add(1)
	}
}

// stats is what /stats answers. The test reads it at the start and at the end
// of its window and takes the differences.
type stats struct {
	Requests      int64   `json:"requests"`
	GzipRequests  int64   `json:"gzip_requests"`
	PayloadBytes  int     `json:"payload_bytes"`
	GzipBytes     int     `json:"gzip_bytes"`
	PayloadSHA256 string  `json:"payload_sha256"`
	Encoding      string  `json:"encoding"`
	CPUUserS      float64 `json:"cpu_user_s"`
	CPUSysS       float64 `json:"cpu_sys_s"`
}

// serveStats reports the counts and the CPU time this process has used so far
// (getrusage covers all of its threads).
func (e *engine) serveStats(w http.ResponseWriter, r *http.Request) {
	var ru syscall.Rusage
	if err := syscall.Getrusage(syscall.RUSAGE_SELF, &ru); err != nil {
		http.Error(w, "getrusage failed", http.StatusInternalServerError)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(stats{
		Requests:      e.requests.Load(),
		GzipRequests:  e.gzipRequests.Load(),
		PayloadBytes:  len(e.raw),
		GzipBytes:     len(e.gz),
		PayloadSHA256: e.sha,
		Encoding:      e.encoding,
		CPUUserS:      float64(ru.Utime.Nano()) / 1e9,
		CPUSysS:       float64(ru.Stime.Nano()) / 1e9,
	})
}

// servePayload returns the raw payload. Not counted.
func (e *engine) servePayload(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "text/plain; charset=utf-8")
	_, _ = w.Write(e.raw)
}

// fail prints a message and exits 1. Messages name no file path, because this
// process's stderr is kept as engine-log.txt in the results.
func fail(format string, args ...any) {
	fmt.Fprintf(os.Stderr, "fake engine: "+format+"\n", args...)
	os.Exit(1)
}

// serve runs one HTTP server on a listener. Serve returns only on an error, and
// then the engine is no longer what the test expects, so it exits; the runner
// sees the process gone and stops.
func serve(ln net.Listener, h http.Handler) {
	err := (&http.Server{Handler: h}).Serve(ln)
	fail("server on %s stopped: %v", ln.Addr(), err)
}

func main() {
	payloadFile := flag.String("payload", "", "the payload file (required)")
	basePort := flag.Int("base-port", 18000, "the first pod port")
	ports := flag.Int("ports", 0, "how many pod ports (required, at least 1)")
	controlPort := flag.Int("control-port", 17999, "the port of /stats and /payload")
	encoding := flag.String("encoding", encodingPlain, "plain: never compressed (amendment E5); gzip: the compressed copy to clients that ask for gzip")
	flag.Parse()
	if *payloadFile == "" || *ports < 1 {
		fail("-payload and -ports (at least 1) are required")
	}

	raw, err := os.ReadFile(*payloadFile)
	if err != nil || len(raw) == 0 {
		fail("cannot read the payload file, or it is empty")
	}
	e, err := newEngine(raw, *encoding)
	if err != nil {
		fail("cannot prepare the payload: %v", err)
	}

	// One server per port, all on the loopback address. Every listener is
	// bound before "ready" is printed, so the test never meets a closed port.
	metricsHandler := http.HandlerFunc(e.serveMetrics)
	for i := 0; i < *ports; i++ {
		ln, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", *basePort+i))
		if err != nil {
			fail("cannot listen on port %d: %v", *basePort+i, err)
		}
		go serve(ln, metricsHandler)
	}
	control := http.NewServeMux()
	control.HandleFunc("/stats", e.serveStats)
	control.HandleFunc("/payload", e.servePayload)
	ln, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", *controlPort))
	if err != nil {
		fail("cannot listen on the control port %d: %v", *controlPort, err)
	}
	go serve(ln, control)

	fmt.Printf("ready %d %d %d %s %s\n", *ports, len(e.raw), len(e.gz), e.sha, e.encoding)

	// Wait for the runner to stop it.
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, syscall.SIGTERM, syscall.SIGINT)
	<-stop
}
