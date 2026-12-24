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
// The workloads of M2 of a pull request (docs/design.md, section 5.24, R4-H,
// "The workloads", option (b)). Without -workload the engine serves the
// payload on every port, as above, and its ready line and /stats are what they
// were. With -workload (only with -encoding plain) each port i, pod i of the
// test (i = port - base port), gets:
//   - idle: the payload on every request;
//   - replay: the capture's load phase in real time. -frames is a JSON Lines
//     file, one object a line whose "body" is one captured response, 50 ms
//     apart (the runner decompresses the capture's load.jsonl.xz into it; this
//     program has no decompressor). At time t after the engine's start (just
//     before its ports are opened) port i gets frame
//     (floor(t / 50 ms) + offset(i)) mod n, n the number of frames, with
//     offset(i) = (i × 743) mod n. 743 is prime; the engine refuses an n that
//     it divides, so that the offsets of n pods in a row are n different
//     frames. The offsets are the same in every run;
//   - completing: a finished request before every scrape. Two bodies: A, the
//     payload, and B, the payload with every value of the families listed in
//     requestEndFamilies grown by 1, by the rule of the pull request's
//     BenchmarkPodMetricsScrapeChanging (changedBody). Each port's requests
//     get A, B, A, B, ..., so each body differs from that port's last one in
//     those families of the list that the payload has, and in no other.
//
// Usage:
//
//	fake-engine -payload FILE -ports N [-encoding plain] [-base-port 18000] [-control-port 17999]
//	            [-workload idle|replay|completing [-frames FILE]]
//
// It prints one line on stdout once every port is listening:
//
//	ready <ports> <payload bytes> <gzip bytes> <payload sha256> <encoding>
//
// and, with -workload, the workload and one more field after it: "-" for
// idle, "frames=<n>" for replay, "changed=<the changed families, sorted,
// comma-separated>" for completing:
//
//	ready <ports> <payload bytes> <gzip bytes> <payload sha256> <encoding> <workload> <detail>
//
// It exits 0 on SIGTERM or SIGINT.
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
	"sort"
	"strconv"
	"strings"
	"sync/atomic"
	"syscall"
	"time"
)

// The two values of -encoding.
const (
	encodingGzip  = "gzip"
	encodingPlain = "plain"
)

// The values of -workload; "" (the default) is no workload.
const (
	workloadIdle       = "idle"
	workloadReplay     = "replay"
	workloadCompleting = "completing"
)

// frameSlot is the time between two frames of the capture: its scrapes were
// 50 ms apart (bench/testdata/vllm-0.34-cpu-metrics-2/capture.json,
// "interval_ms").
const frameSlot = 50 * time.Millisecond

// frameStride spreads the pods over the capture: pod i starts at frame
// (i × frameStride) mod n. It is a prime, so it is coprime to any n it does not
// divide, and then pods 0 ... n-1 start at n different frames.
const frameStride = 743

// requestEndFamilies are the families of the request_end pattern of the pull
// request's BenchmarkPodMetricsScrapeChanging
// (pkg/cache/pod_metrics_scrape_changing_benchmark_test.go): its twelve names,
// then the three of its generating pattern, in its order. That benchmark
// changes those of them that the vLLM sample has and the worker reads; here
// those of them that the payload has are changed.
var requestEndFamilies = []string{
	"http_request_duration_highr_seconds", "http_request_duration_seconds",
	"vllm:e2e_request_latency_seconds", "vllm:kv_cache_usage_perc", "vllm:num_requests_running",
	"vllm:request_decode_time_seconds", "vllm:request_generation_tokens", "vllm:request_inference_time_seconds",
	"vllm:request_prefill_time_seconds", "vllm:request_prompt_tokens", "vllm:request_queue_time_seconds",
	"vllm:request_time_per_output_token_seconds",
	"vllm:generation_tokens_total", "vllm:inter_token_latency_seconds", "vllm:iteration_tokens_total",
}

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

	// The workload (setWorkload); all unset without one.
	workload string         // "" or one of the three values of -workload
	frames   [][]byte       // replay: the capture's bodies, in the order of its slots
	start    time.Time      // replay: t = 0 of the frames, set before the ports are opened
	bodies   [2][]byte      // completing: A (the payload) and B (changedBody)
	changed  []string       // completing: the families in which B differs from A, sorted
	perPod   []atomic.Int64 // completing: each port's requests so far, counted when they come in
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

// setWorkload sets the engine up for -workload, for the given number of ports.
// Without a workload it changes nothing. frames are replay's bodies (from
// -frames) and are refused with any other workload.
func (e *engine) setWorkload(workload string, frames [][]byte, ports int) error {
	if workload == "" {
		if frames != nil {
			return fmt.Errorf("-frames needs -workload %s", workloadReplay)
		}
		return nil
	}
	if e.encoding != encodingPlain {
		return fmt.Errorf("-workload needs -encoding %s", encodingPlain)
	}
	if frames != nil && workload != workloadReplay {
		return fmt.Errorf("-frames needs -workload %s", workloadReplay)
	}
	switch workload {
	case workloadIdle:
	case workloadReplay:
		if len(frames) == 0 {
			return fmt.Errorf("-workload %s needs -frames with at least one frame", workloadReplay)
		}
		if gcd(frameStride, len(frames)) != 1 {
			return fmt.Errorf("%d frames: %d divides it, so the pods' offsets would repeat", len(frames), frameStride)
		}
		e.frames = frames
	case workloadCompleting:
		b, changed, err := changedBody(e.raw, requestEndFamilies)
		if err != nil {
			return err
		}
		e.bodies = [2][]byte{e.raw, b}
		e.changed = changed
		e.perPod = make([]atomic.Int64, ports)
	default:
		return fmt.Errorf("-workload must be %q, %q or %q, not %q", workloadIdle, workloadReplay, workloadCompleting, workload)
	}
	e.workload = workload
	return nil
}

// gcd is the greatest common divisor of two positive integers.
func gcd(a, b int) int {
	for b != 0 {
		a, b = b, a%b
	}
	return a
}

// frameIndex is the frame that pod i gets at the time elapsed after the
// engine's start, of n frames: (floor(elapsed / frameSlot) + offset(i)) mod n,
// with offset(i) = (i × frameStride) mod n.
func frameIndex(i int, elapsed time.Duration, n int) int {
	slot := int64(elapsed / frameSlot) // integer division: the floor, as elapsed >= 0
	offset := int64(i) * frameStride % int64(n)
	return int((slot + offset) % int64(n))
}

// loadFrames reads replay's frames: JSON Lines, one object a line, whose
// "body" is one response. The capture's other fields are not read. Every line
// must carry a non-empty body; the file may end with a newline.
func loadFrames(data []byte) ([][]byte, error) {
	data = bytes.TrimSuffix(data, []byte("\n"))
	if len(data) == 0 {
		return nil, fmt.Errorf("the frames file is empty")
	}
	var frames [][]byte
	for k, line := range bytes.Split(data, []byte("\n")) {
		var frame struct {
			Body *string `json:"body"`
		}
		if err := json.Unmarshal(line, &frame); err != nil {
			return nil, fmt.Errorf("frame %d: %v", k, err)
		}
		if frame.Body == nil || *frame.Body == "" {
			return nil, fmt.Errorf("frame %d has no body", k)
		}
		frames = append(frames, []byte(*frame.Body))
	}
	return frames, nil
}

// changedBody returns the payload with every value of the given families grown
// by 1, and the families of the list that the payload has, sorted. The rule is
// that of BenchmarkPodMetricsScrapeChanging (forEachSampleLine and the second
// body): a comment line of at least three fields ("# HELP <family> ..." or
// "# TYPE <family> ...") sets the family of the lines after it to its third
// field; a sample line of a changed family keeps everything up to its last
// space, and its last field, parsed as a float, is replaced by value + 1
// formatted with 'g' and -1. Comment lines are kept as they are. A histogram's
// buckets so stay cumulative and agree with its count.
//
// It refuses a payload that does not end with a newline (the body is built
// from whole lines), one that has none of the families, a value that does not
// parse, and a body in which a changed family's lines come out the same (for
// example NaN + 1) or another family's lines differ.
func changedBody(payload []byte, families []string) ([]byte, []string, error) {
	if !bytes.HasSuffix(payload, []byte("\n")) {
		return nil, nil, fmt.Errorf("the payload must end with a newline")
	}
	listed := map[string]bool{}
	for _, f := range families {
		listed[f] = true
	}
	present := map[string]bool{}
	var out []byte
	family := ""
	for text := payload; len(text) > 0; {
		end := bytes.IndexByte(text, '\n') + 1 // > 0: the payload ends with a newline
		line := text[:end]
		text = text[end:]
		if fields := strings.Fields(string(line)); len(fields) >= 3 && fields[0] == "#" {
			family = fields[2]
		}
		if !listed[family] || line[0] == '#' {
			out = append(out, line...)
			continue
		}
		present[family] = true
		space := bytes.LastIndexByte(line, ' ')
		value, err := strconv.ParseFloat(strings.TrimSpace(string(line[space+1:])), 64)
		if err != nil {
			return nil, nil, fmt.Errorf("a value of %s does not parse: %v", family, err)
		}
		out = append(out, line[:space+1]...)
		out = append(out, strconv.FormatFloat(value+1, 'g', -1, 64)...)
		out = append(out, '\n')
	}
	if len(present) == 0 {
		return nil, nil, fmt.Errorf("the payload has none of the families to change")
	}
	changed := make([]string, 0, len(present))
	for f := range present {
		changed = append(changed, f)
	}
	sort.Strings(changed)
	// The check of the benchmark: each family's lines differ exactly when it is
	// changed.
	before, after := familyLines(payload), familyLines(out)
	if len(before) != len(after) {
		return nil, nil, fmt.Errorf("the changed body has other families")
	}
	for f, lines := range before {
		if (lines != after[f]) != present[f] {
			return nil, nil, fmt.Errorf("family %s: changed %v, but its lines differ %v", f, present[f], lines != after[f])
		}
	}
	return out, changed, nil
}

// familyLines groups a text's lines by family, by changedBody's rule; lines
// before the first comment line go under "".
func familyLines(text []byte) map[string]string {
	byFamily := map[string]string{}
	family := ""
	for _, line := range strings.SplitAfter(string(text), "\n") {
		if fields := strings.Fields(line); len(fields) >= 3 && fields[0] == "#" {
			family = fields[2]
		}
		byFamily[family] += line
	}
	return byFamily
}

// body is what port i gets for a request that comes in at now, under the
// workload. completing counts the request here, when it comes in, so a
// request whose response fails still moves that port to the other body.
func (e *engine) body(i int, now time.Time) []byte {
	switch e.workload {
	case workloadReplay:
		return e.frames[frameIndex(i, now.Sub(e.start), len(e.frames))]
	case workloadCompleting:
		return e.bodies[(e.perPod[i].Add(1)-1)%2]
	default: // idle
		return e.raw
	}
}

// servePod is the handler of pod port i with a workload. It answers as
// serveMetrics does with -encoding plain, with the workload's body.
func (e *engine) servePod(i int) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/metrics" {
			http.NotFound(w, r) // not a scrape, so not counted
			return
		}
		body := e.body(i, time.Now())
		w.Header().Set("Content-Type", "text/plain; version=1.0.0; charset=utf-8") // as serveMetrics
		w.Header().Set("Content-Length", strconv.Itoa(len(body)))
		if _, err := w.Write(body); err != nil {
			return // the client went away: not a finished response
		}
		e.requests.Add(1)
	}
}

// readyDetail is the last field of the ready line with a workload.
func (e *engine) readyDetail() string {
	switch e.workload {
	case workloadReplay:
		return fmt.Sprintf("frames=%d", len(e.frames))
	case workloadCompleting:
		return "changed=" + strings.Join(e.changed, ",")
	default: // idle
		return "-"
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
	Workload      string  `json:"workload,omitempty"` // -workload; left out without one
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
		Workload:      e.workload,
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
	workload := flag.String("workload", "", "empty: the payload, as M2 serves it; idle, replay or completing (docs/design.md 5.24 R4-H), with -encoding plain only")
	framesFile := flag.String("frames", "", "with -workload replay: the frames, JSON Lines with one response under \"body\" a line")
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
	var frames [][]byte
	if *framesFile != "" {
		data, err := os.ReadFile(*framesFile)
		if err != nil {
			fail("cannot read the frames file")
		}
		if frames, err = loadFrames(data); err != nil {
			fail("cannot read the frames: %v", err)
		}
	}
	if err := e.setWorkload(*workload, frames, *ports); err != nil {
		fail("cannot set the workload up: %v", err)
	}

	// One server per port, all on the loopback address. Every listener is
	// bound before "ready" is printed, so the test never meets a closed port.
	// Without a workload every port has the same handler, as before; with one,
	// each port has its own, which knows its pod. The start time is set before
	// the first server runs, so every handler sees it.
	e.start = time.Now()
	metricsHandler := http.HandlerFunc(e.serveMetrics)
	for i := 0; i < *ports; i++ {
		ln, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", *basePort+i))
		if err != nil {
			fail("cannot listen on port %d: %v", *basePort+i, err)
		}
		var h http.Handler = metricsHandler
		if e.workload != "" {
			h = e.servePod(i)
		}
		go serve(ln, h)
	}
	control := http.NewServeMux()
	control.HandleFunc("/stats", e.serveStats)
	control.HandleFunc("/payload", e.servePayload)
	ln, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", *controlPort))
	if err != nil {
		fail("cannot listen on the control port %d: %v", *controlPort, err)
	}
	go serve(ln, control)

	if e.workload == "" {
		fmt.Printf("ready %d %d %d %s %s\n", *ports, len(e.raw), len(e.gz), e.sha, e.encoding)
	} else {
		fmt.Printf("ready %d %d %d %s %s %s %s\n", *ports, len(e.raw), len(e.gz), e.sha, e.encoding, e.workload, e.readyDetail())
	}

	// Wait for the runner to stop it.
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, syscall.SIGTERM, syscall.SIGINT)
	<-stop
}
