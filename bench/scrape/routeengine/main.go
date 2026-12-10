// The fake engine of M3 (docs/design.md, section 5.18). It is not part of
// AIBrix: bench/scrape/run-route-loop.sh copies it into an exported tree of
// the AIBrix commit, at rf-route-engine/, and builds it there.
//
// It is M2's fake engine (bench/scrape/fakeengine) with what M3's off arm
// needs (S3-I (b)): the window's pod ports are closed at a given time, so the
// gateway's scrapes fail and back off, and reopened after the window. What it
// keeps from M2's: one payload served as an engine's /metrics on many ports,
// one port per pod; -encoding plain by default; /payload; the ready line; no
// delay. What it adds:
//   - one http.Server per pod port, so that one port can be closed, its
//     listener and every connection on it, idle keep-alive ones included;
//   - per-port counts of finished responses (counted, as M2 counts, after
//     Write returns nil), and responses on a port whose closed flag is set;
//   - POST /close?at=<abs CLOCK_MONOTONIC ns>&ports=<k>: answers 200 at once; a
//     goroutine sleeps until at, then closes ports 0 ... k-1 in order, each
//     port's flag set just before its own Close;
//   - POST /open: listens again on the closed ports;
//   - /stats with M2's fields plus per_port and the close state.
//
// Usage:
//
//	route-engine -payload FILE -ports N [-encoding plain] [-base-port 18000] [-control-port 17999]
//
// It prints one line on stdout once every port is listening:
//
//	ready <ports> <payload bytes> <gzip bytes> <payload sha256> <encoding>
//
// and runs until the runner stops it (exit 0 on SIGTERM or SIGINT, as M2's).
// Exit 1 on a start failure (or if a server fails), 2 on a usage error.
package main

import (
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"net"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"time"

	"golang.org/x/sys/unix"
)

// The two values of -encoding.
const (
	encodingGzip  = "gzip"
	encodingPlain = "plain"
)

// The close state machine: open -> pending (POST /close) -> closed (every
// port closed) -> open (POST /open).
const (
	stateOpen = iota
	statePending
	stateClosed
)

// engine holds the payload in two forms, the pod ports' servers and the
// counts.
type engine struct {
	raw      []byte // the payload as read from the file
	gz       []byte // the same bytes, compressed once at start
	sha      string // sha256 of raw, in hex
	encoding string // encodingGzip or encodingPlain

	// Counted after the body is written, so they count finished responses.
	requests            atomic.Int64
	gzipRequests        atomic.Int64
	perPort             []atomic.Int64
	closedFlag          []atomic.Bool
	responsesAfterClose atomic.Int64 // since the last /close

	// Absolute CLOCK_MONOTONIC ns; 0 when not set.
	closeAtNs      atomic.Int64 // the pending close's time; 0 when none is pending
	closeStartedNs atomic.Int64
	closedAtNs     atomic.Int64 // set once the last Close has returned
	closedPorts    atomic.Int64

	mu         sync.Mutex
	state      int
	closeCount int            // how many ports the last close closed
	addrs      []string       // each pod port's address, fixed at start
	servers    []*http.Server // each pod port's current server
}

// newEngine compresses the payload once, at gzip's default level, as M2's
// engine does.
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

func monoNs() int64 {
	var ts unix.Timespec
	if err := unix.ClockGettime(unix.CLOCK_MONOTONIC, &ts); err != nil {
		fail("clock_gettime: %v", err)
	}
	return ts.Nano()
}

// serveMetrics answers a scrape on pod port i, as M2's engine does.
func (e *engine) serveMetrics(i int, w http.ResponseWriter, r *http.Request) {
	if r.URL.Path != "/metrics" {
		http.NotFound(w, r) // not a scrape, so not counted
		return
	}
	// The content type M4 measured from a vLLM 0.34 CPU engine; AIBrix does
	// not read it (see bench/scrape/fakeengine/main.go).
	w.Header().Set("Content-Type", "text/plain; version=1.0.0; charset=utf-8")
	body := e.raw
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
	e.perPort[i].Add(1)
	if e.closedFlag[i].Load() {
		e.responsesAfterClose.Add(1)
	}
}

// listen starts pod port i's server on a new listener. At start addrs[i] may
// end in ":0" (tests); it is replaced by the port actually bound, so that
// /open listens on the same port again.
func (e *engine) listen(i int) error {
	ln, err := net.Listen("tcp", e.addrs[i])
	if err != nil {
		return err
	}
	e.addrs[i] = ln.Addr().String()
	srv := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		e.serveMetrics(i, w, r)
	})}
	e.servers[i] = srv
	go serve(srv, ln)
	return nil
}

// startPorts binds every pod port: base+i on the loopback address.
func (e *engine) startPorts(base, ports int) error {
	e.addrs = make([]string, ports)
	e.servers = make([]*http.Server, ports)
	e.perPort = make([]atomic.Int64, ports)
	e.closedFlag = make([]atomic.Bool, ports)
	for i := range e.addrs {
		port := 0
		if base > 0 {
			port = base + i
		}
		e.addrs[i] = net.JoinHostPort("127.0.0.1", strconv.Itoa(port))
		if err := e.listen(i); err != nil {
			return fmt.Errorf("cannot listen on pod port %d: %v", port, err)
		}
	}
	return nil
}

// serve runs one server. http.ErrServerClosed is the normal end of a closed
// port; any other error means the engine is no longer what the test expects,
// so it exits and the runner sees it gone.
func serve(srv *http.Server, ln net.Listener) {
	if err := srv.Serve(ln); !errors.Is(err, http.ErrServerClosed) {
		fail("server on %s stopped: %v", ln.Addr(), err)
	}
}

// serveClose handles POST /close?at=<ns>&ports=<k>.
func (e *engine) serveClose(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "POST only", http.StatusMethodNotAllowed)
		return
	}
	at, errAt := strconv.ParseInt(r.URL.Query().Get("at"), 10, 64)
	k, errK := strconv.Atoi(r.URL.Query().Get("ports"))
	if errAt != nil || errK != nil || at <= 0 || k < 1 || k > len(e.servers) {
		http.Error(w, "at must be a positive integer and ports in 1 ... the number of ports", http.StatusBadRequest)
		return
	}
	e.mu.Lock()
	if e.state != stateOpen {
		e.mu.Unlock()
		http.Error(w, "a close is pending or ports are closed", http.StatusConflict)
		return
	}
	e.state = statePending
	servers := append([]*http.Server(nil), e.servers[:k]...)
	e.responsesAfterClose.Store(0)
	e.closeStartedNs.Store(0)
	e.closedAtNs.Store(0)
	e.closedPorts.Store(0)
	e.closeAtNs.Store(at)
	e.mu.Unlock()
	go e.closePorts(at, servers)
	_, _ = w.Write([]byte("ok\n"))
}

// closePorts sleeps until at (absolute CLOCK_MONOTONIC ns), then closes the
// servers in order; Close closes the listener and every connection.
func (e *engine) closePorts(at int64, servers []*http.Server) {
	for {
		now := monoNs()
		if now >= at {
			break
		}
		time.Sleep(time.Duration(at - now))
	}
	e.closeStartedNs.Store(monoNs())
	for i, srv := range servers {
		e.closedFlag[i].Store(true)
		_ = srv.Close()
		e.closedPorts.Add(1)
	}
	e.closedAtNs.Store(monoNs())
	e.mu.Lock()
	e.state = stateClosed
	e.closeCount = len(servers)
	e.closeAtNs.Store(0)
	e.mu.Unlock()
}

// serveOpen handles POST /open: listens again on every closed port and clears
// the close state; 200 once all listen.
func (e *engine) serveOpen(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "POST only", http.StatusMethodNotAllowed)
		return
	}
	e.mu.Lock()
	defer e.mu.Unlock()
	if e.state != stateClosed {
		http.Error(w, "no completed close", http.StatusConflict)
		return
	}
	for i := 0; i < e.closeCount; i++ {
		e.closedFlag[i].Store(false) // before the port can answer again
		if err := e.listen(i); err != nil {
			fail("cannot listen again on %s: %v", e.addrs[i], err)
		}
	}
	e.state = stateOpen
	e.closeCount = 0
	e.closeAtNs.Store(0)
	e.closeStartedNs.Store(0)
	e.closedAtNs.Store(0)
	e.closedPorts.Store(0)
	_, _ = w.Write([]byte("ok\n"))
}

// stats is what /stats answers: M2's fields, then M3's.
type stats struct {
	Requests            int64   `json:"requests"`
	GzipRequests        int64   `json:"gzip_requests"`
	PayloadBytes        int     `json:"payload_bytes"`
	GzipBytes           int     `json:"gzip_bytes"`
	PayloadSHA256       string  `json:"payload_sha256"`
	Encoding            string  `json:"encoding"`
	CPUUserS            float64 `json:"cpu_user_s"`
	CPUSysS             float64 `json:"cpu_sys_s"`
	PerPort             []int64 `json:"per_port"`
	Closed              bool    `json:"closed"`
	CloseAtNs           int64   `json:"close_at_ns"`
	CloseStartedNs      int64   `json:"close_started_ns"`
	ClosedAtNs          int64   `json:"closed_at_ns"`
	ClosedPorts         int64   `json:"closed_ports"`
	ResponsesAfterClose int64   `json:"responses_after_close"`
}

// serveStats reports the counts, the close state and the CPU time this
// process has used so far (getrusage covers all of its threads).
func (e *engine) serveStats(w http.ResponseWriter, r *http.Request) {
	var ru syscall.Rusage
	if err := syscall.Getrusage(syscall.RUSAGE_SELF, &ru); err != nil {
		http.Error(w, "getrusage failed", http.StatusInternalServerError)
		return
	}
	perPort := make([]int64, len(e.perPort))
	for i := range e.perPort {
		perPort[i] = e.perPort[i].Load()
	}
	e.mu.Lock()
	closed := e.state == stateClosed
	e.mu.Unlock()
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(stats{
		Requests:            e.requests.Load(),
		GzipRequests:        e.gzipRequests.Load(),
		PayloadBytes:        len(e.raw),
		GzipBytes:           len(e.gz),
		PayloadSHA256:       e.sha,
		Encoding:            e.encoding,
		CPUUserS:            float64(ru.Utime.Nano()) / 1e9,
		CPUSysS:             float64(ru.Stime.Nano()) / 1e9,
		PerPort:             perPort,
		Closed:              closed,
		CloseAtNs:           e.closeAtNs.Load(),
		CloseStartedNs:      e.closeStartedNs.Load(),
		ClosedAtNs:          e.closedAtNs.Load(),
		ClosedPorts:         e.closedPorts.Load(),
		ResponsesAfterClose: e.responsesAfterClose.Load(),
	})
}

// servePayload returns the raw payload. Not counted.
func (e *engine) servePayload(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "text/plain; charset=utf-8")
	_, _ = w.Write(e.raw)
}

func (e *engine) controlHandler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("/stats", e.serveStats)
	mux.HandleFunc("/payload", e.servePayload)
	mux.HandleFunc("/close", e.serveClose)
	mux.HandleFunc("/open", e.serveOpen)
	return mux
}

// fail prints a message and exits 1. Messages name no file path, because this
// process's output is kept as engine-log.txt in the results.
func fail(format string, args ...any) {
	fmt.Fprintf(os.Stderr, "route engine: "+format+"\n", args...)
	os.Exit(1)
}

func main() {
	fs := flag.NewFlagSet("route-engine", flag.ContinueOnError)
	payloadFile := fs.String("payload", "", "the payload file (required)")
	basePort := fs.Int("base-port", 18000, "the first pod port")
	ports := fs.Int("ports", 0, "how many pod ports (required, at least 1)")
	controlPort := fs.Int("control-port", 17999, "the port of /stats, /payload, /close and /open")
	encoding := fs.String("encoding", encodingPlain, "plain: never compressed; gzip: the compressed copy to clients that ask for gzip")
	if err := fs.Parse(os.Args[1:]); err != nil || fs.NArg() != 0 || *payloadFile == "" || *ports < 1 ||
		*basePort < 1 || *basePort+*ports-1 > 65535 || *controlPort < 1 || *controlPort > 65535 {
		fmt.Fprintln(os.Stderr, "route engine: -payload and -ports (at least 1) are required; ports must be valid")
		os.Exit(2)
	}

	raw, err := os.ReadFile(*payloadFile)
	if err != nil || len(raw) == 0 {
		fail("cannot read the payload file, or it is empty")
	}
	e, err := newEngine(raw, *encoding)
	if err != nil {
		fail("cannot prepare the payload: %v", err)
	}
	// Every listener is bound before "ready" is printed.
	if err := e.startPorts(*basePort, *ports); err != nil {
		fail("%v", err)
	}
	ln, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", *controlPort))
	if err != nil {
		fail("cannot listen on the control port %d: %v", *controlPort, err)
	}
	go serve(&http.Server{Handler: e.controlHandler()}, ln)

	fmt.Printf("ready %d %d %d %s %s\n", *ports, len(e.raw), len(e.gz), e.sha, e.encoding)

	// Wait for the runner to stop it.
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, syscall.SIGTERM, syscall.SIGINT)
	<-stop
}
