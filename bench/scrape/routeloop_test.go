// The routing-latency test of M3 (docs/design.md, section 5.18). It is not part
// of AIBrix: bench/scrape/run-route-loop.sh copies it into an exported tree of
// the AIBrix commit as pkg/plugins/gateway/zz_rf_route_loop_test.go and builds
// it there. Every name in it starts with "rf" so that it cannot clash with
// upstream's names in package gateway.
//
// One process is one window. It builds the gateway as cmd/plugins/main.go
// does, with main's defaults: the Store from cache.InitWithOptions with a
// static discovery file (one pod per fake-engine port), the Redis client from
// utils.GetRedisClient, and the Server from NewServerWithOptions. The refresh
// loop is the real one, started by the cache. It differs from the shipped
// gateway in:
//   - messages come from bench/scrape/routesender over one loopback TCP
//     connection, not from Envoy over gRPC: one goroutine per message, as
//     grpc-go starts one per stream, and one writer goroutine replying;
//   - a decision is validateModelAvailability then selectTargetPod with the
//     prefix-cache strategy, which the router blends to
//     prefix-cache:5,load-balance:4; a no-op message is answered at once;
//   - the pod blacklist is off (TestMain turns it on for upstream's tests);
//   - "loop off" is the fake engine closing the window's ports at t0+5 s, not
//     a gateway setting.
//
// TestRFRouteLoop runs one window and prints "RF_READY ..." at t0, then
// "RF_ROUTE_LOOP <json>", the result, and "RF_CHECKS ...", the test's checks,
// on stdout; "RF_SETUP ..." goes to stderr after klog's start-up lines, and
// "RF_SETUP_FAIL <reason>" to stdout if set-up fails. TestRFRouteProbe and
// TestRFRouteSpin are the runner's probes of the CPU quota (RF_PROBE,
// RF_SPIN). All three are opt-in and read their settings from the environment,
// which the runner sets. TestRFRouteLoopHelpers tests the helpers and runs in
// about a second.

package gateway

import (
	"bufio"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"math"
	"math/rand"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"reflect"
	"regexp"
	"runtime"
	rtmetrics "runtime/metrics"
	"sort"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"testing"
	"time"

	"github.com/prometheus/client_golang/prometheus"
	dto "github.com/prometheus/client_model/go"
	"github.com/stretchr/testify/require"
	_ "go.uber.org/automaxprocs" // sets GOMAXPROCS from cpu.max, as cmd/plugins/main.go does
	"golang.org/x/sys/unix"

	"github.com/vllm-project/aibrix/pkg/cache"
	"github.com/vllm-project/aibrix/pkg/cache/discovery"
	"github.com/vllm-project/aibrix/pkg/metrics"
	routing "github.com/vllm-project/aibrix/pkg/plugins/gateway/algorithms"
	"github.com/vllm-project/aibrix/pkg/plugins/gateway/blacklist"
	"github.com/vllm-project/aibrix/pkg/types"
	"github.com/vllm-project/aibrix/pkg/utils"
)

// ---------------------------------------------------------------------------
// Constants of the protocol.

const (
	// The prompt pool (5.18 "Prompts"): 64 groups of 64 prompts, a shared
	// prefix of 16 blocks of 128 characters and a unique suffix of 6 blocks.
	rfPromptSeed       = 20261209
	rfPromptAlphabet   = "abcdefghijklmnopqrstuvwxyz "
	rfPromptGroups     = 64
	rfPromptsPerGroup  = 64
	rfPrompts          = rfPromptGroups * rfPromptsPerGroup
	rfPrefixChars      = 2048
	rfSuffixChars      = 768
	rfPromptPoolSHA256 = "6128ad432becafc7c28b7b4f0126c355e78ffcc03b8963e8ee261857e62cf205"

	// What the router resolves prefix-cache to; any other value voids (K11).
	rfExpectedStrategy = "prefix-cache:5,load-balance:4"
	// One request id for every decision, of a UUID's length. Nothing on the
	// path keys state by it (newTrackerKey adds a nonce).
	rfRequestID = "rf000000-0000-4000-8000-000000000000"

	// Wire format (code design I6), little-endian.
	rfFrameSize     = 32
	rfReplySize     = 48
	rfKindHello     = 0
	rfKindDecision  = 1
	rfKindNoop      = 2
	rfKindEnd       = 3
	rfStatusOK      = 0
	rfStatusError   = 1 // validateModelAvailability or selectTargetPod failed
	rfStatusEmpty   = 2 // selectTargetPod returned no address
	rfHelloReplyID  = ^uint64(0)
	rfFlushID       = uint32(0xFFFFFFFF) // the writer's flush sentinel on the done channel
	rfReaderBufSize = 65536
	rfWriterBufSize = 65536

	rfTmpfsMagic   = 0x01021994 // statfs f_type of tmpfs
	rfKlogTmpfs    = "stderr-file-tmpfs-no-reader"
	rfKlogUnknown  = "unexpected"
	rfPodRatePerS  = 20 // the loop's target: one scrape per pod per 50 ms
	rfRejectFamily = "aibrix_routing_kv_metric_rejections_total"
)

// rfCheckKeys are the checks the test evaluates, in the order of RF_CHECKS.
var rfCheckKeys = []string{"k2", "k4", "k7", "k9", "k10", "k11"}

// rfCaseCodes are the case codes of the seed formula (code design I2).
var rfCaseCodes = map[string]int64{"main": 0, "p1": 1, "selfcheck": 2}

var rfWindowRE = regexp.MustCompile(`^(main|p1|selfcheck)-r[1-9]-c[12]-p[0-9]+-w[123](-rerun)?$`)

// ---------------------------------------------------------------------------
// M2's helpers, copied unchanged from bench/scrape/loop_test.go.

// rfEnvInt reads an integer setting; a missing or bad value stops the test.
func rfEnvInt(t *testing.T, name string) int {
	t.Helper()
	v, err := strconv.Atoi(os.Getenv(name))
	require.NoError(t, err, "%s must be an integer", name)
	return v
}

// rfEnvDuration reads a duration setting such as "15s".
func rfEnvDuration(t *testing.T, name string) time.Duration {
	t.Helper()
	d, err := time.ParseDuration(os.Getenv(name))
	require.NoError(t, err, "%s must be a duration such as 15s", name)
	return d
}

// rfGet fetches a URL and requires status 200.
func rfGet(t *testing.T, url string) []byte {
	t.Helper()
	resp, err := http.Get(url)
	require.NoError(t, err)
	defer resp.Body.Close()
	require.Equal(t, http.StatusOK, resp.StatusCode, url)
	body, err := io.ReadAll(resp.Body)
	require.NoError(t, err)
	return body
}

// rfPayloadModel returns the model name under which the worker stores the
// payload's KV-cache usage. The worker parses vllm:kv_cache_usage_perc per
// model_name and stores the record under that name, with the scrape's time
// (fetchedAt in Store.worker), on every successful scrape. So the record's age
// is the time since the pod's last successful scrape. The payload must carry
// exactly one model name on that family.
func rfPayloadModel(payload string) (string, error) {
	const family = "vllm:kv_cache_usage_perc{"
	const label = `model_name="`
	names := map[string]bool{}
	for _, line := range strings.Split(payload, "\n") {
		if !strings.HasPrefix(line, family) { // also skips "# HELP" and "# TYPE"
			continue
		}
		start := strings.Index(line, label)
		if start < 0 {
			continue
		}
		rest := line[start+len(label):]
		end := strings.Index(rest, `"`)
		if end < 0 {
			continue
		}
		names[rest[:end]] = true
	}
	if len(names) != 1 {
		return "", fmt.Errorf("want one model_name on vllm:kv_cache_usage_perc, found %d", len(names))
	}
	for name := range names {
		return name, nil
	}
	return "", nil // not reached
}

// rfNearestRank returns the p-th percentile of sorted values by the
// nearest-rank rule: the k-th smallest value, k = ceil(p × N / 100), at least
// 1. For p = 50 and an even N this is the lower of the two middle values.
func rfNearestRank(sorted []float64, p int) float64 {
	k := (p*len(sorted) + 99) / 100 // ceil in integers
	if k < 1 {
		k = 1
	}
	return sorted[k-1]
}

// rfAgeMS is a record's age at the time of a read, in milliseconds: the time
// from the record's timestamp to the read.
func rfAgeMS(read, record time.Time) float64 {
	return float64(read.Sub(record)) / float64(time.Millisecond)
}

// rfCounterDelta is the increase of a Prometheus counter between two reads.
// The counter is a float64 holding a whole number, so the difference is
// rounded to the nearest integer.
func rfCounterDelta(before, after float64) int64 {
	return int64(math.Round(after - before))
}

// rfCPU returns this process's user and system CPU time in seconds.
// RUSAGE_SELF covers all threads of the process.
func rfCPU(t *testing.T) (user, sys float64) {
	t.Helper()
	var ru syscall.Rusage
	require.NoError(t, syscall.Getrusage(syscall.RUSAGE_SELF, &ru))
	return float64(ru.Utime.Nano()) / 1e9, float64(ru.Stime.Nano()) / 1e9
}

// rfCPUsAllowed returns the CPUs this process may run on, as Linux prints them
// in /proc/self/status (for example "2-3"), or "" off Linux.
func rfCPUsAllowed(t *testing.T) string {
	t.Helper()
	if runtime.GOOS != "linux" {
		return ""
	}
	status, err := os.ReadFile("/proc/self/status")
	require.NoError(t, err)
	for _, line := range strings.Split(string(status), "\n") {
		if v, ok := strings.CutPrefix(line, "Cpus_allowed_list:"); ok {
			return strings.TrimSpace(v)
		}
	}
	t.Fatal("no Cpus_allowed_list in /proc/self/status")
	return ""
}

// rfCPUList turns a CPU list such as "2-3", "2,3" or "2" into CPU numbers.
func rfCPUList(list string) ([]int, error) {
	var cpus []int
	for _, part := range strings.Split(list, ",") {
		lo, hi, isRange := strings.Cut(part, "-")
		first, err := strconv.Atoi(lo)
		if err != nil {
			return nil, fmt.Errorf("bad CPU list %q", list)
		}
		last := first
		if isRange {
			if last, err = strconv.Atoi(hi); err != nil || last < first {
				return nil, fmt.Errorf("bad CPU list %q", list)
			}
		}
		for c := first; c <= last; c++ {
			cpus = append(cpus, c)
		}
	}
	return cpus, nil
}

// rfFetchFailures returns the gateway's count of failed pod-metric fetches so
// far: the counter aibrix_pod_metrics_fetch_failures_total, which the worker
// increments on each failed fetch (metrics.IncrementPodMetricsFetchFailure in
// Store.worker). It is read from Prometheus' default registry, where the
// gateway registers it, summed over its label values. Before the first failure
// the counter does not exist yet, which is 0.
func rfFetchFailures(t *testing.T) float64 {
	t.Helper()
	families, err := prometheus.DefaultGatherer.Gather()
	require.NoError(t, err)
	total := 0.0
	for _, family := range families {
		if family.GetName() != metrics.PodMetricsFetchFailuresTotal {
			continue
		}
		for _, m := range family.GetMetric() {
			total += m.GetCounter().GetValue()
		}
	}
	return total
}

// ---------------------------------------------------------------------------
// The clock (code design I5).

var (
	rfBaseAbs   int64     // CLOCK_MONOTONIC in ns at rfBaseGo
	rfBaseGo    time.Time // carries Go's monotonic reading
	rfPairGapNs int64     // width of the pair that set rfBaseAbs
)

// rfClockInit ties Go's monotonic clock to CLOCK_MONOTONIC once: of 16
// tries, the one whose two CLOCK_MONOTONIC reads around time.Now are closest
// sets the base, with an offset error of at most half that gap.
func rfClockInit() {
	best := int64(math.MaxInt64)
	for i := 0; i < 16; i++ {
		var a, b unix.Timespec
		_ = unix.ClockGettime(unix.CLOCK_MONOTONIC, &a)
		g := time.Now()
		_ = unix.ClockGettime(unix.CLOCK_MONOTONIC, &b)
		gap := b.Nano() - a.Nano()
		if gap < best {
			best = gap
			rfBaseAbs = a.Nano() + gap/2
			rfBaseGo = g
			rfPairGapNs = gap
		}
	}
}

// rfNow is CLOCK_MONOTONIC in absolute ns, from Go's vDSO clock: no syscall,
// no allocation.
func rfNow() int64 {
	return rfBaseAbs + int64(time.Since(rfBaseGo))
}

// rfSleepUntil sleeps until rfNow() reaches target (absolute ns).
func rfSleepUntil(target int64) {
	if d := target - rfNow(); d > 0 {
		time.Sleep(time.Duration(d))
	}
}

// ---------------------------------------------------------------------------
// The timeline (code design 3.5), in ns from t0.

type rfTimes struct {
	k2, spinStart, guardA, countStart, guardB, spinStop, deadline int64
}

func rfTimeline(countS int) rfTimes {
	c := int64(countS) * int64(time.Second)
	ms := int64(time.Millisecond)
	return rfTimes{
		k2:         4900 * ms,
		spinStart:  7000 * ms,
		guardA:     7050 * ms,
		countStart: 7200 * ms,
		guardB:     7200*ms + c + 50*ms,
		spinStop:   7200*ms + c + 200*ms,
		deadline:   7200*ms + c + 5200*ms,
	}
}

// rfSpin is what P1's spinner did: its bursts, the wall time it spun in all,
// and its latest wake-up after a period's start (ns).
type rfSpin struct {
	bursts            int
	spunNs, lateMaxNs int64
}

// rfSpinner is P1's known delay: from first, every period, it sleeps until the
// period's start, then spins on rfNow for busy from its wake-up, so a late
// wake-up delays a burst but does not shorten it; the schedule stays anchored
// at first. It stops when the next start is at or after stop.
func rfSpinner(first, stop, period, busy int64) rfSpin {
	var r rfSpin
	for next := first; next < stop; next += period {
		rfSleepUntil(next)
		s := rfNow()
		if s-next > r.lateMaxNs {
			r.lateMaxNs = s - next
		}
		for rfNow() < s+busy {
		}
		r.spunNs += rfNow() - s
		r.bursts++
	}
	return r
}

// ---------------------------------------------------------------------------
// Wire format (code design I6).

type rfFrame struct {
	kind   uint8
	prompt uint32
	id     uint64
	tSched int64
	tSend  int64
}

func rfDecodeFrame(b []byte) rfFrame {
	_ = b[rfFrameSize-1]
	return rfFrame{
		kind:   b[0],
		prompt: binary.LittleEndian.Uint32(b[4:]),
		id:     binary.LittleEndian.Uint64(b[8:]),
		tSched: int64(binary.LittleEndian.Uint64(b[16:])),
		tSend:  int64(binary.LittleEndian.Uint64(b[24:])),
	}
}

// rfEncodeFrame is the sender's side; the test uses it only in its helpers.
func rfEncodeFrame(b []byte, f rfFrame) {
	_ = b[rfFrameSize-1]
	b[0], b[1], b[2], b[3] = f.kind, 0, 0, 0
	binary.LittleEndian.PutUint32(b[4:], f.prompt)
	binary.LittleEndian.PutUint64(b[8:], f.id)
	binary.LittleEndian.PutUint64(b[16:], uint64(f.tSched))
	binary.LittleEndian.PutUint64(b[24:], uint64(f.tSend))
}

func rfEncodeReply(b []byte, id uint64, tRecv, tStart, tEnd, delay int64, status uint8) {
	_ = b[rfReplySize-1]
	binary.LittleEndian.PutUint64(b[0:], id)
	binary.LittleEndian.PutUint64(b[8:], uint64(tRecv))
	binary.LittleEndian.PutUint64(b[16:], uint64(tStart))
	binary.LittleEndian.PutUint64(b[24:], uint64(tEnd))
	binary.LittleEndian.PutUint64(b[32:], uint64(delay))
	b[40] = status
	for i := 41; i < rfReplySize; i++ {
		b[i] = 0
	}
}

// ---------------------------------------------------------------------------
// The per-window state: reader, per-message goroutines, writer.

// rfStamp is one message's record: pointer-free, allocated once before t0.
type rfStamp struct {
	kind, status, strat, _ uint8
	prompt                 uint16
	_                      uint16
	tRecv, tStart, tEnd    int64
	delay                  int64
}

type rfLoop struct {
	s       *Server
	model   string
	prompts []string

	n      uint64
	stamps []rfStamp
	done   chan uint32 // ids whose reply is ready; rfFlushID ends the writer
	wg     sync.WaitGroup

	received     atomic.Int64
	idErrors     atomic.Int64
	endCount     atomic.Int64
	finished     atomic.Int64
	statusErrors atomic.Int64
	stratOK      atomic.Int64
	stratOther   atomic.Int64
	otherOnce    sync.Once
	otherName    string // the first strategy other than rfExpectedStrategy

	endCh      chan struct{} // closed by the reader on END
	readerDone chan struct{}
}

func rfNewLoop(s *Server, model string, prompts []string, n uint64) *rfLoop {
	return &rfLoop{
		s: s, model: model, prompts: prompts, n: n,
		stamps:     make([]rfStamp, n),
		done:       make(chan uint32, n+1),
		endCh:      make(chan struct{}),
		readerDone: make(chan struct{}),
	}
}

// accept checks and records one decoded frame received at tRecv. It returns
// the id and start=true for a message to handle, end=true for END. Ids out of
// range, repeated ids, decision prompts out of range and unknown kinds are
// counted in idErrors and get no reply. Only the reader calls it.
func (rs *rfLoop) accept(f rfFrame, tRecv int64) (id uint32, start, end bool) {
	switch f.kind {
	case rfKindDecision, rfKindNoop:
		if f.id >= rs.n || rs.stamps[f.id].kind != 0 || (f.kind == rfKindDecision && f.prompt >= rfPrompts) {
			rs.idErrors.Add(1)
			return 0, false, false
		}
		st := &rs.stamps[f.id]
		st.kind = f.kind
		st.prompt = uint16(f.prompt)
		st.tRecv = tRecv
		rs.received.Add(1)
		return uint32(f.id), true, false
	case rfKindEnd:
		rs.endCount.Store(int64(f.id))
		return 0, false, true
	default:
		rs.idErrors.Add(1)
		return 0, false, false
	}
}

// reader reads frames until END, EOF or an error. tRecv is taken once per
// Read and shared by every complete frame that Read finished. Frames after END
// in the same read count as id errors.
func (rs *rfLoop) reader(r io.Reader) {
	defer close(rs.readerDone)
	var buf [rfReaderBufSize]byte
	have := 0
	for {
		k, err := r.Read(buf[have:])
		tRecv := rfNow()
		have += k
		off := 0
		for ; have-off >= rfFrameSize; off += rfFrameSize {
			id, start, end := rs.accept(rfDecodeFrame(buf[off:off+rfFrameSize]), tRecv)
			if end {
				rs.idErrors.Add(int64((have - off - rfFrameSize) / rfFrameSize))
				close(rs.endCh)
				return
			}
			if start {
				rs.wg.Add(1)
				go rs.handle(id)
			}
		}
		copy(buf[:], buf[off:have])
		have -= off
		if err != nil {
			return
		}
	}
}

// handle is the goroutine of one message. A decision is routed as the gateway
// routes a request body; a no-op is answered at once. tEnd is taken right after
// routing; only the stamp store and the channel send follow it before the
// reply.
func (rs *rfLoop) handle(id uint32) {
	tStart := rfNow()
	st := &rs.stamps[id]
	if st.kind == rfKindNoop {
		rs.finish(id, tStart, rfNow(), 0, rfStatusOK, 0)
		rs.wg.Done()
		return
	}
	ctx := types.NewRoutingContext(context.Background(), routing.RouterPrefixCache, rs.model, rs.prompts[st.prompt], rfRequestID, "")
	status := uint8(rfStatusOK)
	pods, errRes := rs.s.validateModelAvailability(rfRequestID, rs.model)
	if errRes != nil {
		status = rfStatusError
	} else {
		addr, err := rs.s.selectTargetPod(context.Background(), ctx, pods, "")
		if err != nil {
			status = rfStatusError
		} else if addr == "" {
			status = rfStatusEmpty
		}
	}
	tEnd := rfNow()
	delay := int64(ctx.GetRoutingDelay())
	strat := uint8(0)
	if ctx.ResolvedStrategy != rfExpectedStrategy {
		strat = 1
		resolved := ctx.ResolvedStrategy
		rs.otherOnce.Do(func() { rs.otherName = resolved })
	}
	rs.finish(id, tStart, tEnd, delay, status, strat)
	ctx.Delete()
	rs.wg.Done()
}

// finish stores a message's stamps and hands it to the writer.
func (rs *rfLoop) finish(id uint32, tStart, tEnd, delay int64, status, strat uint8) {
	st := &rs.stamps[id]
	st.tStart, st.tEnd, st.delay, st.status, st.strat = tStart, tEnd, delay, status, strat
	if status != rfStatusOK {
		rs.statusErrors.Add(1)
	}
	if st.kind == rfKindDecision {
		if strat == 0 {
			rs.stratOK.Add(1)
		} else {
			rs.stratOther.Add(1)
		}
	}
	rs.done <- id
	rs.finished.Add(1)
}

func (rs *rfLoop) encodeReply(b []byte, id uint32) {
	st := &rs.stamps[id]
	rfEncodeReply(b, uint64(id), st.tRecv, st.tStart, st.tEnd, st.delay, st.status)
}

// writer is the only user of w. It replies in the order messages finish and
// flushes when no reply is waiting. On rfFlushID it flushes, reports the
// number of replies on report and returns.
func (rs *rfLoop) writer(w *bufio.Writer, report chan<- int64) {
	var buf [rfReplySize]byte
	replies := int64(0)
	for id := range rs.done {
		if id == rfFlushID {
			_ = w.Flush()
			report <- replies
			return
		}
		rs.encodeReply(buf[:], id)
		_, _ = w.Write(buf[:])
		replies++
		if len(rs.done) == 0 {
			_ = w.Flush()
		}
	}
}

// ---------------------------------------------------------------------------
// The prompt pool (code design 3.3).

func rfPromptPool() []string {
	rng := rand.New(rand.NewSource(rfPromptSeed))
	draw := func(n int) string {
		b := make([]byte, n)
		for i := range b {
			b[i] = rfPromptAlphabet[rng.Intn(len(rfPromptAlphabet))]
		}
		return string(b)
	}
	prompts := make([]string, 0, rfPrompts)
	for g := 0; g < rfPromptGroups; g++ {
		prefix := draw(rfPrefixChars)
		for j := 0; j < rfPromptsPerGroup; j++ {
			prompts = append(prompts, prefix+draw(rfSuffixChars))
		}
	}
	return prompts
}

// rfPromptPoolSHA is the sha256 of the prompts in index order, each followed
// by a newline.
func rfPromptPoolSHA(prompts []string) string {
	h := sha256.New()
	for _, p := range prompts {
		_, _ = io.WriteString(h, p)
		_, _ = h.Write([]byte{'\n'})
	}
	return hex.EncodeToString(h.Sum(nil))
}

// ---------------------------------------------------------------------------
// Settings and set-up helpers.

// rfExpectedAibrixEnv is the exact AIBRIX_* environment of an arm (code
// design I3; gateway-plugin.yaml:99-120 plus 5.18).
func rfExpectedAibrixEnv(arm string) map[string]string {
	env := map[string]string{
		"AIBRIX_POD_METRIC_REFRESH_INTERVAL_MS":         "50",
		"AIBRIX_PREFIX_CACHE_TOKENIZER_TYPE":            "character",
		"AIBRIX_PREFIX_CACHE_BLOCK_SIZE":                "128",
		"AIBRIX_LOAD_BALANCE_IMBALANCE_MIN_GAP":         "16",
		"AIBRIX_PREFIX_CACHE_STANDARD_DEVIATION_FACTOR": "2",
		"AIBRIX_PREFILL_REQUEST_TIMEOUT":                "60",
		"AIBRIX_STATESYNC_ENABLED":                      "false",
		"AIBRIX_PREFIX_CACHE_KV_EVENT_SYNC_ENABLED":     "false",
		"AIBRIX_PREFIX_CACHE_USE_REMOTE_TOKENIZER":      "false",
		"AIBRIX_LOAD_BALANCE_CAPACITY_WARMUP":           "0",
	}
	if arm == "off" || arm == "p1" {
		env["AIBRIX_ROUTING_METRIC_STALE_THRESHOLD_MS"] = "600000"
	}
	return env
}

// rfAibrixEnv collects the AIBRIX_* variables of an environment.
func rfAibrixEnv(environ []string) map[string]string {
	env := map[string]string{}
	for _, kv := range environ {
		name, value, _ := strings.Cut(kv, "=")
		if strings.HasPrefix(name, "AIBRIX_") {
			env[name] = value
		}
	}
	return env
}

// rfEnvString is NAME=value pairs, sorted, joined by commas.
func rfEnvString(env map[string]string) string {
	pairs := make([]string, 0, len(env))
	for k, v := range env {
		pairs = append(pairs, k+"="+v)
	}
	sort.Strings(pairs)
	return strings.Join(pairs, ",")
}

// rfExpectedThreshold is the KV freshness threshold of an arm: the default at
// a 50 ms refresh and a 5 s fetch timeout (max(5 s, 150 ms, 5.05 s)), or the
// off arms' override.
func rfExpectedThreshold(arm string) time.Duration {
	if arm == "on" {
		return 5050 * time.Millisecond
	}
	return 600 * time.Second
}

// rfValidateWindow checks a window's identity against code design I2: the id's
// form and parts, the case's arms, the arm against the position, and the seed.
func rfValidateWindow(window, kase string, round, cpus, pods int, arm string, position int, seed int64) error {
	if !rfWindowRE.MatchString(window) {
		return fmt.Errorf("window id %q does not match %s", window, rfWindowRE)
	}
	prefix := fmt.Sprintf("%s-r%d-c%d-p%d-w", kase, round, cpus, pods)
	if !strings.HasPrefix(window, prefix) {
		return fmt.Errorf("window id %q does not start with %q", window, prefix)
	}
	k, _ := strconv.Atoi(window[len(prefix) : len(prefix)+1])
	if position < 1 || position > 3 {
		return fmt.Errorf("position %d not in 1-3", position)
	}
	treated := "on"
	if kase == "p1" {
		treated = "p1"
	}
	want := "off"
	if k == position {
		want = treated
	}
	if arm != want {
		return fmt.Errorf("arm %q, want %q for window %d of case %s at position %d", arm, want, k, kase, position)
	}
	wantSeed := 100000*rfCaseCodes[kase] + int64(round)*10000 + int64(cpus)*1000 + int64(pods)
	if seed != wantSeed {
		return fmt.Errorf("seed %d, want %d", seed, wantSeed)
	}
	return nil
}

// rfEndpointsYAML is the static discovery file: one model, one endpoint per
// pod on consecutive ports, no engine key and no config.
func rfEndpointsYAML(model string, basePort, pods int) string {
	name, _ := json.Marshal(model) // a JSON string is a YAML string
	var b strings.Builder
	fmt.Fprintf(&b, "models:\n- name: %s\n  endpoints:\n", name)
	for i := 0; i < pods; i++ {
		fmt.Fprintf(&b, "  - \"127.0.0.1:%d\"\n", basePort+i)
	}
	return b.String()
}

// rfKlogArrangement names where stderr (klog's output) goes: a regular file
// on tmpfs is the arrangement 5.18 S3-Q (c) fixes.
func rfKlogArrangement(regular bool, fsType int64) string {
	if regular && fsType == rfTmpfsMagic {
		return rfKlogTmpfs
	}
	return rfKlogUnknown
}

// rfStderrKlog inspects fd 2.
func rfStderrKlog() (string, error) {
	var st unix.Stat_t
	if err := unix.Fstat(2, &st); err != nil {
		return "", err
	}
	var fs unix.Statfs_t
	if err := unix.Fstatfs(2, &fs); err != nil {
		return "", err
	}
	return rfKlogArrangement(uint32(st.Mode)&unix.S_IFMT == unix.S_IFREG, int64(fs.Type)), nil
}

// ---------------------------------------------------------------------------
// cgroup and /proc parsing.

// rfParseCgroup returns the cgroup v2 path from /proc/self/cgroup ("0::<path>").
func rfParseCgroup(text string) (string, error) {
	for _, line := range strings.Split(text, "\n") {
		if p, ok := strings.CutPrefix(line, "0::"); ok && p != "" {
			return p, nil
		}
	}
	return "", fmt.Errorf("no cgroup v2 line in /proc/self/cgroup")
}

// rfParseCPUMax parses cpu.max ("<quota> <period>"); quota "max" is -1.
func rfParseCPUMax(text string) (quota, period int64, err error) {
	f := strings.Fields(text)
	if len(f) != 2 {
		return 0, 0, fmt.Errorf("bad cpu.max %q", text)
	}
	if period, err = strconv.ParseInt(f[1], 10, 64); err != nil || period <= 0 {
		return 0, 0, fmt.Errorf("bad cpu.max %q", text)
	}
	if f[0] == "max" {
		return -1, period, nil
	}
	if quota, err = strconv.ParseInt(f[0], 10, 64); err != nil || quota <= 0 {
		return 0, 0, fmt.Errorf("bad cpu.max %q", text)
	}
	return quota, period, nil
}

type rfCPUStat struct {
	usageUsec, userUsec, systemUsec, nrPeriods, nrThrottled, throttledUsec int64
}

// rfParseCPUStat parses a cgroup v2 cpu.stat; the six fields must be present.
func rfParseCPUStat(text string) (rfCPUStat, error) {
	var s rfCPUStat
	fields := map[string]*int64{
		"usage_usec": &s.usageUsec, "user_usec": &s.userUsec, "system_usec": &s.systemUsec,
		"nr_periods": &s.nrPeriods, "nr_throttled": &s.nrThrottled, "throttled_usec": &s.throttledUsec,
	}
	seen := 0
	for _, line := range strings.Split(text, "\n") {
		f := strings.Fields(line)
		if len(f) != 2 {
			continue
		}
		if p, ok := fields[f[0]]; ok {
			v, err := strconv.ParseInt(f[1], 10, 64)
			if err != nil {
				return s, fmt.Errorf("bad cpu.stat line %q", line)
			}
			*p = v
			seen++
		}
	}
	if seen != len(fields) {
		return s, fmt.Errorf("cpu.stat has %d of the %d fields", seen, len(fields))
	}
	return s, nil
}

func (a rfCPUStat) sub(b rfCPUStat) rfCPUStat {
	return rfCPUStat{a.usageUsec - b.usageUsec, a.userUsec - b.userUsec, a.systemUsec - b.systemUsec,
		a.nrPeriods - b.nrPeriods, a.nrThrottled - b.nrThrottled, a.throttledUsec - b.throttledUsec}
}

// rfParseSchedstat returns field 2 of a schedstat line: run delay in ns.
func rfParseSchedstat(text string) (int64, error) {
	f := strings.Fields(text)
	if len(f) < 2 {
		return 0, fmt.Errorf("bad schedstat %q", text)
	}
	return strconv.ParseInt(f[1], 10, 64)
}

// rfRunDelay sums the run delay of every thread of this process.
func rfRunDelay() (int64, error) {
	paths, err := filepath.Glob("/proc/self/task/*/schedstat")
	if err != nil || len(paths) == 0 {
		return 0, fmt.Errorf("no /proc/self/task/*/schedstat")
	}
	total := int64(0)
	for _, p := range paths {
		text, err := os.ReadFile(p)
		if os.IsNotExist(err) {
			continue // the thread exited
		}
		if err != nil {
			return 0, err
		}
		v, err := rfParseSchedstat(string(text))
		if err != nil {
			return 0, err
		}
		total += v
	}
	return total, nil
}

// rfCgroup is this process's cgroup directory and its CPU limits.
type rfCgroup struct {
	path, dir, cpuMax, cpuMaxBurst string
}

func rfOwnCgroup() (rfCgroup, error) {
	text, err := os.ReadFile("/proc/self/cgroup")
	if err != nil {
		return rfCgroup{}, err
	}
	path, err := rfParseCgroup(string(text))
	if err != nil {
		return rfCgroup{}, err
	}
	cg := rfCgroup{path: path, dir: filepath.Join("/sys/fs/cgroup", path)}
	max, err := os.ReadFile(filepath.Join(cg.dir, "cpu.max"))
	if err != nil {
		return cg, err
	}
	burst, err := os.ReadFile(filepath.Join(cg.dir, "cpu.max.burst"))
	if err != nil {
		return cg, err
	}
	cg.cpuMax = strings.TrimSpace(string(max))
	cg.cpuMaxBurst = strings.TrimSpace(string(burst))
	return cg, nil
}

func rfReadCPUStat(dir string) (rfCPUStat, error) {
	text, err := os.ReadFile(filepath.Join(dir, "cpu.stat"))
	if err != nil {
		return rfCPUStat{}, err
	}
	return rfParseCPUStat(string(text))
}

// ---------------------------------------------------------------------------
// The fake engine's control port (code design I7).

type rfRouteEngineStats struct {
	Requests            int64   `json:"requests"`
	GzipRequests        int64   `json:"gzip_requests"`
	PayloadBytes        int64   `json:"payload_bytes"`
	GzipBytes           int64   `json:"gzip_bytes"`
	PayloadSHA256       string  `json:"payload_sha256"`
	Encoding            string  `json:"encoding"`
	CPUUserS            float64 `json:"cpu_user_s"`
	CPUSysS             float64 `json:"cpu_sys_s"`
	PerPort             []int64 `json:"per_port"`
	Closed              bool    `json:"closed"`
	CloseAtNs           int64   `json:"close_at_ns"`
	CloseStartedNs      int64   `json:"close_started_ns"`
	ClosedAtNs          int64   `json:"closed_at_ns"`
	ClosedPorts         int     `json:"closed_ports"`
	ResponsesAfterClose int64   `json:"responses_after_close"`
}

// rfHTTP is the client of the engine's control port: a stalled engine gives
// an error after 2 s instead of a hang.
var rfHTTP = &http.Client{Timeout: 2 * time.Second}

// rfRouteStats reads the engine's /stats. It takes no *testing.T so that the
// timeline goroutine can call it.
func rfRouteStats(control string) (rfRouteEngineStats, error) {
	var s rfRouteEngineStats
	resp, err := rfHTTP.Get("http://" + control + "/stats")
	if err != nil {
		return s, err
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(resp.Body)
	if err != nil {
		return s, err
	}
	if resp.StatusCode != http.StatusOK {
		return s, fmt.Errorf("/stats: status %d", resp.StatusCode)
	}
	return s, json.Unmarshal(body, &s)
}

// rfPortSum is the responses on ports 0..pods-1 between two /stats reads.
func rfPortSum(before, after []int64, pods int) (int64, error) {
	if len(before) < pods || len(after) < pods {
		return 0, fmt.Errorf("per_port has %d and %d entries, want at least %d", len(before), len(after), pods)
	}
	sum := int64(0)
	for i := 0; i < pods; i++ {
		sum += after[i] - before[i]
	}
	return sum, nil
}

// ---------------------------------------------------------------------------
// Prometheus reads: the rejection counter by reason.

// rfRejectionsFrom sums aibrix_routing_kv_metric_rejections_total by its
// "reason" label (over the "metric" label).
func rfRejectionsFrom(families []*dto.MetricFamily) map[string]int64 {
	out := map[string]int64{}
	for _, family := range families {
		if family.GetName() != rfRejectFamily {
			continue
		}
		for _, m := range family.GetMetric() {
			reason := ""
			for _, l := range m.GetLabel() {
				if l.GetName() == "reason" {
					reason = l.GetValue()
				}
			}
			out[reason] += int64(math.Round(m.GetCounter().GetValue()))
		}
	}
	return out
}

func rfRejections(t *testing.T) map[string]int64 {
	t.Helper()
	families, err := prometheus.DefaultGatherer.Gather()
	require.NoError(t, err)
	return rfRejectionsFrom(families)
}

// rfFetchFailuresFrom sums aibrix_pod_metrics_fetch_failures_total over its
// label values, as M2's rfFetchFailures does.
func rfFetchFailuresFrom(families []*dto.MetricFamily) float64 {
	total := 0.0
	for _, family := range families {
		if family.GetName() != metrics.PodMetricsFetchFailuresTotal {
			continue
		}
		for _, m := range family.GetMetric() {
			total += m.GetCounter().GetValue()
		}
	}
	return total
}

// rfCounters gathers the default registry once: the fetch failures so far
// and the rejections by reason. It takes no *testing.T so that the timeline
// goroutine can call it.
func rfCounters() (fetchFailures float64, rejections map[string]int64, err error) {
	families, err := prometheus.DefaultGatherer.Gather()
	if err != nil {
		return 0, nil, err
	}
	return rfFetchFailuresFrom(families), rfRejectionsFrom(families), nil
}

// rfRejectionDelta is after minus before for every reason in either.
func rfRejectionDelta(before, after map[string]int64) map[string]int64 {
	out := map[string]int64{}
	for k, v := range after {
		out[k] = v - before[k]
	}
	for k, v := range before {
		if _, ok := after[k]; !ok {
			out[k] = -v
		}
	}
	return out
}

// ---------------------------------------------------------------------------
// runtime/metrics (code design 3.7).

type rfHist struct {
	counts  []uint64
	buckets []float64 // len(counts)+1 boundaries; bucket i is [buckets[i], buckets[i+1])
}

type rfRuntimeSample struct {
	gcCycles, allocBytes, allocObjects, liveHeap uint64
	gcCPU, assistCPU, totalCPU                   float64
	pauses, latencies                            rfHist
}

var rfRuntimeNames = []string{
	"/gc/cycles/total:gc-cycles",
	"/gc/heap/allocs:bytes",
	"/gc/heap/allocs:objects",
	"/gc/heap/live:bytes",
	"/cpu/classes/gc/total:cpu-seconds",
	"/cpu/classes/gc/mark/assist:cpu-seconds",
	"/cpu/classes/total:cpu-seconds",
	"/sched/pauses/total/gc:seconds",
	"/sched/latencies:seconds",
}

func rfCopyHist(h *rtmetrics.Float64Histogram) rfHist {
	return rfHist{counts: append([]uint64(nil), h.Counts...), buckets: append([]float64(nil), h.Buckets...)}
}

func rfReadRuntime() (rfRuntimeSample, error) {
	samples := make([]rtmetrics.Sample, len(rfRuntimeNames))
	for i, name := range rfRuntimeNames {
		samples[i].Name = name
	}
	rtmetrics.Read(samples)
	for _, s := range samples {
		if s.Value.Kind() == rtmetrics.KindBad {
			return rfRuntimeSample{}, fmt.Errorf("runtime/metrics has no %s", s.Name)
		}
	}
	return rfRuntimeSample{
		gcCycles:     samples[0].Value.Uint64(),
		allocBytes:   samples[1].Value.Uint64(),
		allocObjects: samples[2].Value.Uint64(),
		liveHeap:     samples[3].Value.Uint64(),
		gcCPU:        samples[4].Value.Float64(),
		assistCPU:    samples[5].Value.Float64(),
		totalCPU:     samples[6].Value.Float64(),
		pauses:       rfCopyHist(samples[7].Value.Float64Histogram()),
		latencies:    rfCopyHist(samples[8].Value.Float64Histogram()),
	}, nil
}

// rfHistDelta is b minus a, bucket by bucket; the boundaries must agree.
func rfHistDelta(a, b rfHist) (rfHist, error) {
	if len(a.counts) != len(b.counts) || len(a.buckets) != len(b.buckets) || len(b.buckets) != len(b.counts)+1 {
		return rfHist{}, fmt.Errorf("histograms of different shapes")
	}
	d := rfHist{counts: make([]uint64, len(b.counts)), buckets: b.buckets}
	for i := range b.buckets {
		if a.buckets[i] != b.buckets[i] {
			return rfHist{}, fmt.Errorf("histogram boundaries differ at %d", i)
		}
	}
	for i := range b.counts {
		if b.counts[i] < a.counts[i] {
			return rfHist{}, fmt.Errorf("histogram count went down in bucket %d", i)
		}
		d.counts[i] = b.counts[i] - a.counts[i]
	}
	return d, nil
}

// rfUpperNs is a bucket's upper boundary in ns, or -1 if it is +Inf.
func rfUpperNs(h rfHist, i int) int64 {
	up := h.buckets[i+1]
	if math.IsInf(up, 1) {
		return -1
	}
	return int64(math.Round(up * 1e9))
}

// rfPauseSummary: number of pauses, Σ count × finite upper bound (ns), and
// the count in buckets whose upper bound is +Inf.
func rfPauseSummary(h rfHist) (n, upperNs, inf int64) {
	for i, c := range h.counts {
		n += int64(c)
		if up := rfUpperNs(h, i); up < 0 {
			inf += int64(c)
		} else {
			upperNs += int64(c) * up
		}
	}
	return n, upperNs, inf
}

// rfHistP99UpperNs is the upper bound (ns) of the bucket holding the
// nearest-rank 99th percentile; -1 if that bound is +Inf or there are no
// samples.
func rfHistP99UpperNs(h rfHist) int64 {
	n := uint64(0)
	for _, c := range h.counts {
		n += c
	}
	if n == 0 {
		return -1
	}
	k := (99*n + 99) / 100
	cum := uint64(0)
	for i, c := range h.counts {
		cum += c
		if cum >= k {
			return rfUpperNs(h, i)
		}
	}
	return -1 // not reached
}

type rfRuntimeDelta struct {
	gcCycles, gcPauses, gcPauseUpperNs, gcPauseInf      int64
	gcCPU, assistCPU, totalCPU                          float64
	allocBytes, allocObjects, liveHeap, schedP99UpperNs int64
}

func rfRuntimeDiff(a, b rfRuntimeSample) (rfRuntimeDelta, error) {
	pauses, err := rfHistDelta(a.pauses, b.pauses)
	if err != nil {
		return rfRuntimeDelta{}, fmt.Errorf("gc pauses: %w", err)
	}
	lat, err := rfHistDelta(a.latencies, b.latencies)
	if err != nil {
		return rfRuntimeDelta{}, fmt.Errorf("sched latencies: %w", err)
	}
	d := rfRuntimeDelta{
		gcCycles:        int64(b.gcCycles - a.gcCycles),
		gcCPU:           b.gcCPU - a.gcCPU,
		assistCPU:       b.assistCPU - a.assistCPU,
		totalCPU:        b.totalCPU - a.totalCPU,
		allocBytes:      int64(b.allocBytes - a.allocBytes),
		allocObjects:    int64(b.allocObjects - a.allocObjects),
		liveHeap:        int64(b.liveHeap),
		schedP99UpperNs: rfHistP99UpperNs(lat),
	}
	d.gcPauses, d.gcPauseUpperNs, d.gcPauseInf = rfPauseSummary(pauses)
	return d, nil
}

// ---------------------------------------------------------------------------
// The checks the test evaluates (code design 3.8). Each returns "ok",
// "stop: <reason>" or "void: <reason>".

func rfCheckK2(missing int, ageMaxMS float64, capacityPositive int) string {
	var why []string
	if missing > 0 {
		why = append(why, fmt.Sprintf("%d pods without a KV record", missing))
	}
	if ageMaxMS > 1000 {
		why = append(why, fmt.Sprintf("a KV record %.1f ms old", ageMaxMS))
	}
	if capacityPositive > 0 {
		why = append(why, fmt.Sprintf("%d positive capacity records", capacityPositive))
	}
	if len(why) > 0 {
		return "stop: " + strings.Join(why, "; ")
	}
	return "ok"
}

func rfCheckK4(arm string, fetchFailures int64) string {
	if arm == "on" && fetchFailures > 0 {
		return fmt.Sprintf("stop: %d fetch failures in the on arm", fetchFailures)
	}
	return "ok"
}

// rfCheckK7: usage above quota × 1.02, or cgroup usage and getrusage apart
// by more than 5 %. quota is in cores (cpu.max quota/period); <= 0 is none.
func rfCheckK7(cgUsageUsec, spanNs int64, quota, cpuUserS, cpuSysS float64) string {
	if cgUsageUsec <= 0 || spanNs <= 0 {
		return fmt.Sprintf("stop: cgroup usage %d us over %d ns", cgUsageUsec, spanNs)
	}
	var why []string
	used := float64(cgUsageUsec) / (float64(spanNs) / 1e3)
	if quota > 0 && used > quota*1.02 {
		why = append(why, fmt.Sprintf("usage %.4f cores above quota %.2f × 1.02", used, quota))
	}
	ru := (cpuUserS + cpuSysS) * 1e6
	if diff := math.Abs(float64(cgUsageUsec)-ru) / float64(cgUsageUsec); diff > 0.05 {
		why = append(why, fmt.Sprintf("cgroup usage %d us and getrusage %.0f us differ by %.4f", cgUsageUsec, ru, diff))
	}
	if len(why) > 0 {
		return "stop: " + strings.Join(why, "; ")
	}
	return "ok"
}

func rfCheckK9(arm string, windowPortResponses int64) string {
	if arm != "on" && windowPortResponses > 0 {
		return fmt.Sprintf("void: %d responses on the window's ports after guard read A", windowPortResponses)
	}
	return "ok"
}

func rfCheckK10(arm string, rejections map[string]int64) string {
	reasons := make([]string, 0, len(rejections))
	for r := range rejections {
		reasons = append(reasons, r)
	}
	sort.Strings(reasons)
	var why []string
	for _, r := range reasons {
		if rejections[r] > 0 && (arm != "on" || r != "stale") {
			why = append(why, fmt.Sprintf("%d %s", rejections[r], r))
		}
	}
	if len(why) > 0 {
		return fmt.Sprintf("void: rejections in the %s arm: %s", arm, strings.Join(why, ", "))
	}
	return "ok"
}

type rfK11Input struct {
	statusErrors, idErrors, unfinished int64
	readerUnfinished                   bool
	endReceived                        bool
	received, endCount                 int64
	writerReplies, finished            int64
	stratOther                         int64
}

func rfCheckK11(in rfK11Input) string {
	var why []string
	if in.statusErrors > 0 {
		why = append(why, fmt.Sprintf("%d status errors", in.statusErrors))
	}
	if in.idErrors > 0 {
		why = append(why, fmt.Sprintf("%d id errors", in.idErrors))
	}
	if in.unfinished > 0 {
		why = append(why, fmt.Sprintf("%d unfinished", in.unfinished))
	}
	if in.readerUnfinished {
		why = append(why, "the reader had not stopped by the deadline + 1 s")
	}
	if !in.endReceived {
		why = append(why, "no END")
	} else if in.received != in.endCount {
		why = append(why, fmt.Sprintf("received %d, END says %d", in.received, in.endCount))
	}
	if in.writerReplies != in.finished {
		why = append(why, fmt.Sprintf("writer replied %d, finished %d", in.writerReplies, in.finished))
	}
	if in.stratOther > 0 {
		why = append(why, fmt.Sprintf("%d decisions with another strategy", in.stratOther))
	}
	if len(why) > 0 {
		return "void: " + strings.Join(why, "; ")
	}
	return "ok"
}

// rfCheckWord is a check's outcome without its reason: ok, stop or void.
func rfCheckWord(v string) string {
	word, _, _ := strings.Cut(v, ":")
	return word
}

// rfAgeSpread sorts ages and returns min, nearest-rank median and max; -1 for
// each if there are none.
func rfAgeSpread(ages []float64) (min, median, max float64) {
	if len(ages) == 0 {
		return -1, -1, -1
	}
	sort.Float64s(ages)
	return ages[0], rfNearestRank(ages, 50), ages[len(ages)-1]
}

// ---------------------------------------------------------------------------
// The result line (code design I8).

type rfRouteResult struct {
	Window             string           `json:"window"`
	Case               string           `json:"case"`
	Round              int              `json:"round"`
	CPUs               int              `json:"cpus"`
	Pods               int              `json:"pods"`
	Arm                string           `json:"arm"`
	Position           int              `json:"position"`
	Seed               int64            `json:"seed"`
	CountS             int              `json:"count_s"`
	GOMAXPROCS         int              `json:"gomaxprocs"`
	CPUsAllowed        string           `json:"cpus_allowed"`
	Klog               string           `json:"klog"`
	ClockPairGapNs     int64            `json:"clock_pair_gap_ns"`
	T0MonoNs           int64            `json:"t0_mono_ns"`
	T0RealNs           int64            `json:"t0_real_ns"`
	N                  int64            `json:"n"`
	Received           int64            `json:"received"`
	Finished           int64            `json:"finished"`
	Unfinished         int64            `json:"unfinished"`
	StatusErrors       int64            `json:"status_errors"`
	IDErrors           int64            `json:"id_errors"`
	EndReceived        bool             `json:"end_received"`
	EndCount           int64            `json:"end_count"`
	WriterReplies      int64            `json:"writer_replies"`
	ResolvedStrategies map[string]int64 `json:"resolved_strategies"`
	GuardARelNs        int64            `json:"guard_a_rel_ns"`
	GuardBRelNs        int64            `json:"guard_b_rel_ns"`

	// Deltas between guard reads A and B.
	CPUUserS        float64 `json:"cpu_user_s"`
	CPUSysS         float64 `json:"cpu_sys_s"`
	Cores           float64 `json:"cores"`
	CgUsageUsec     int64   `json:"cg_usage_usec"`
	CgUserUsec      int64   `json:"cg_user_usec"`
	CgSystemUsec    int64   `json:"cg_system_usec"`
	CgNrPeriods     int64   `json:"cg_nr_periods"`
	CgNrThrottled   int64   `json:"cg_nr_throttled"`
	CgThrottledUsec int64   `json:"cg_throttled_usec"`
	CPUMax          string  `json:"cpu_max"`

	// runtime/metrics (3.7); the CPU classes are as of the last completed GC.
	GCCycles               int64   `json:"gc_cycles"`
	GCPauses               int64   `json:"gc_pauses"`
	GCPauseUpperNs         int64   `json:"gc_pause_upper_ns"`
	GCPauseInf             int64   `json:"gc_pause_inf"`
	GCCPUS                 float64 `json:"gc_cpu_s"`
	GCAssistCPUS           float64 `json:"gc_assist_cpu_s"`
	CPUClassesTotalS       float64 `json:"cpu_classes_total_s"`
	AllocBytes             int64   `json:"alloc_bytes"`
	AllocObjects           int64   `json:"alloc_objects"`
	LiveHeapBytes          int64   `json:"live_heap_bytes"`
	HarnessHeapBytes       int64   `json:"harness_heap_bytes"`
	SchedLatencyP99UpperNs int64   `json:"sched_latency_p99_upper_ns"`

	// The loop.
	EngineResponses  int64   `json:"engine_responses"`
	ScrapesPerS      float64 `json:"scrapes_per_s"`
	TargetPerS       float64 `json:"target_per_s"`
	OfTarget         float64 `json:"of_target"`
	FetchFailuresK2D int64   `json:"fetch_failures_k2_d"`

	// Records at 4.9 s and in the drain.
	K2Missing        int     `json:"k2_missing"`
	K2AgeMSMedian    float64 `json:"k2_age_ms_median"`
	K2AgeMSMax       float64 `json:"k2_age_ms_max"`
	CapacityPositive int     `json:"capacity_positive"`
	DrainAgeMSMin    float64 `json:"drain_age_ms_min"`
	DrainAgeMSMedian float64 `json:"drain_age_ms_median"`
	DrainAgeMSMax    float64 `json:"drain_age_ms_max"`

	Rejections            map[string]int64 `json:"rejections"`
	RejectionsStale       int64            `json:"rejections_stale"`
	CloseRelNs            int64            `json:"close_rel_ns"`
	WindowPortResponsesAD int64            `json:"window_port_responses_ad"`
	ResponsesAfterClose   int64            `json:"responses_after_close"`

	// P1's spinner (0 outside the p1 arm; -1 if it had not finished).
	SpinBursts    int   `json:"spin_bursts"`
	SpinNs        int64 `json:"spin_ns"`
	SpinLateMaxNs int64 `json:"spin_late_max_ns"`

	PayloadModel     string            `json:"payload_model"`
	PayloadSHA256    string            `json:"payload_sha256"`
	PromptPoolSHA256 string            `json:"prompt_pool_sha256"`
	Checks           map[string]string `json:"checks"`
}

// rfResultFields is code design I8's field list, in order.
var rfResultFields = strings.Fields(`window case round cpus pods arm position seed
count_s gomaxprocs cpus_allowed klog clock_pair_gap_ns t0_mono_ns t0_real_ns
n received finished unfinished status_errors id_errors end_received end_count
writer_replies resolved_strategies guard_a_rel_ns guard_b_rel_ns
cpu_user_s cpu_sys_s cores cg_usage_usec cg_user_usec cg_system_usec
cg_nr_periods cg_nr_throttled cg_throttled_usec cpu_max
gc_cycles gc_pauses gc_pause_upper_ns gc_pause_inf gc_cpu_s gc_assist_cpu_s
cpu_classes_total_s alloc_bytes alloc_objects live_heap_bytes harness_heap_bytes
sched_latency_p99_upper_ns engine_responses scrapes_per_s target_per_s of_target
fetch_failures_k2_d k2_missing k2_age_ms_median k2_age_ms_max capacity_positive
drain_age_ms_min drain_age_ms_median drain_age_ms_max rejections rejections_stale
close_rel_ns window_port_responses_ad responses_after_close
spin_bursts spin_ns spin_late_max_ns
payload_model payload_sha256 prompt_pool_sha256 checks`)

// ---------------------------------------------------------------------------
// Guard reads and record reads.

type rfGuard struct {
	at        int64 // rfNow just before the cgroup read
	user, sys float64
	cg        rfCPUStat
	rt        rfRuntimeSample
	eng       rfRouteEngineStats
}

// rfRusage is rfCPU without a *testing.T: this process's user and system CPU
// time in seconds.
func rfRusage() (user, sys float64, err error) {
	var ru syscall.Rusage
	if err := syscall.Getrusage(syscall.RUSAGE_SELF, &ru); err != nil {
		return 0, 0, err
	}
	return float64(ru.Utime.Nano()) / 1e9, float64(ru.Stime.Nano()) / 1e9, nil
}

// rfReadGuard is one guard read; the timeline goroutine calls it, so every
// failure is returned, not reported through a *testing.T.
func rfReadGuard(cgDir, control string) (rfGuard, error) {
	var g rfGuard
	var err error
	if g.user, g.sys, err = rfRusage(); err != nil {
		return g, err
	}
	g.at = rfNow()
	if g.cg, err = rfReadCPUStat(cgDir); err != nil {
		return g, err
	}
	if g.rt, err = rfReadRuntime(); err != nil {
		return g, err
	}
	g.eng, err = rfRouteStats(control)
	return g, err
}

// rfHarnessHeapBytes is the harness's own share of the live heap, a lower
// bound (size classes not counted): the prompt pool's bytes, the stamp array,
// the done channel's buffer and the writer's buffer. It is the same in every
// window of a cell.
func rfHarnessHeapBytes(prompts []string, n uint64) int64 {
	b := int64(rfWriterBufSize)
	for _, p := range prompts {
		b += int64(len(p))
	}
	stamp := int64(reflect.TypeOf(rfStamp{}).Size())
	return b + int64(n)*stamp + int64(n+1)*4 // done: a chan uint32 of n+1
}

// rfRecords reads every pod's KV record (ages in ms, missing pods) and counts
// positive capacity records.
func rfRecords(mc cache.MetricRecordCache, pods []rfPod, model string) (ages []float64, missing, capacityPositive int) {
	for _, p := range pods {
		rec, err := mc.GetMetricRecordByPodModel(p.name, p.namespace, model, metrics.KVCacheUsagePerc)
		if err != nil || rec.Value == nil || rec.Timestamp.IsZero() {
			missing++
		} else {
			ages = append(ages, rfAgeMS(time.Now(), rec.Timestamp))
		}
		capRec, err := mc.GetMetricRecordByPod(p.name, p.namespace, metrics.RealtimeOutputTokensPerRequestSecondEWMA)
		if err == nil && capRec.Value != nil && capRec.Value.GetSimpleValue() > 0 {
			capacityPositive++
		}
	}
	return ages, missing, capacityPositive
}

type rfPod struct{ name, namespace string }

// rfTimelineOut is what the timeline goroutine read; complete is set last.
type rfTimelineOut struct {
	k2Ages                      []float64
	k2Missing, capacityPositive int
	f49                         float64
	r49                         map[string]int64
	a, b                        rfGuard
	err                         error
	complete                    bool
}

// ---------------------------------------------------------------------------
// The tests.

func rfSetupFail(t *testing.T, format string, args ...any) {
	t.Helper()
	reason := fmt.Sprintf(format, args...)
	fmt.Printf("RF_SETUP_FAIL %s\n", reason)
	t.Fatal(reason)
}

func TestRFRouteLoop(t *testing.T) {
	blacklist.Enabled = false // TestMain turns it on; production is off
	if os.Getenv("RF_ROUTE_LOOP") != "1" {
		t.Skip("opt-in: run by bench/scrape/run-route-loop.sh with RF_ROUTE_LOOP=1")
	}
	if runtime.GOOS != "linux" {
		t.Skip("Linux only: cgroup v2, /proc and CLOCK_MONOTONIC as the sender's")
	}

	// 1. The clock and the window's settings.
	rfClockInit()
	window := os.Getenv("RF_ROUTE_WINDOW")
	kase := os.Getenv("RF_ROUTE_CASE")
	arm := os.Getenv("RF_ROUTE_ARM")
	round := rfEnvInt(t, "RF_ROUTE_ROUND")
	cpus := rfEnvInt(t, "RF_ROUTE_CPUS")
	pods := rfEnvInt(t, "RF_ROUTE_PODS")
	position := rfEnvInt(t, "RF_ROUTE_POSITION")
	seed := int64(rfEnvInt(t, "RF_ROUTE_SEED"))
	countS := rfEnvInt(t, "RF_ROUTE_COUNT_S")
	listen := os.Getenv("RF_ROUTE_LISTEN")
	basePort := rfEnvInt(t, "RF_ROUTE_ENGINE_BASE_PORT")
	control := os.Getenv("RF_ROUTE_ENGINE_CONTROL")
	workdir := os.Getenv("RF_ROUTE_WORKDIR")
	expectCPUs := os.Getenv("RF_ROUTE_EXPECT_CPUS")

	// 2. Checks of the process.
	if err := rfValidateWindow(window, kase, round, cpus, pods, arm, position, seed); err != nil {
		rfSetupFail(t, "window: %v", err)
	}
	if pods < 1 || pods > 64 || countS < 1 {
		rfSetupFail(t, "pods %d or count_s %d out of range", pods, countS)
	}
	gomaxprocs := runtime.GOMAXPROCS(0)
	if gomaxprocs != cpus {
		rfSetupFail(t, "GOMAXPROCS %d, want %d", gomaxprocs, cpus)
	}
	cpusAllowed := rfCPUsAllowed(t)
	if expectCPUs == "" || cpusAllowed != expectCPUs {
		rfSetupFail(t, "Cpus_allowed_list %q, want %q", cpusAllowed, expectCPUs)
	}
	threshold := cache.RoutingMetricStaleThreshold()
	if threshold != rfExpectedThreshold(arm) {
		rfSetupFail(t, "KV freshness threshold %s, want %s", threshold, rfExpectedThreshold(arm))
	}
	aibrixEnv := rfAibrixEnv(os.Environ())
	if !reflect.DeepEqual(aibrixEnv, rfExpectedAibrixEnv(arm)) {
		rfSetupFail(t, "AIBRIX_* environment %s, want %s", rfEnvString(aibrixEnv), rfEnvString(rfExpectedAibrixEnv(arm)))
	}
	klogArr, err := rfStderrKlog()
	if err != nil || klogArr != rfKlogTmpfs {
		rfSetupFail(t, "stderr is not a regular file on tmpfs (%s, %v)", klogArr, err)
	}
	stderrPath, _ := os.Readlink("/proc/self/fd/2")
	cg, err := rfOwnCgroup()
	if err != nil {
		rfSetupFail(t, "cgroup: %v", err)
	}
	quota, period, err := rfParseCPUMax(cg.cpuMax)
	if err != nil {
		rfSetupFail(t, "%v", err)
	}
	quotaCores := -1.0
	if quota > 0 {
		quotaCores = float64(quota) / float64(period)
	}

	// 3. The payload, as the engine serves it.
	payload := rfGet(t, "http://"+control+"/payload")
	model, err := rfPayloadModel(string(payload))
	if err != nil {
		rfSetupFail(t, "payload: %v", err)
	}
	stats0, err := rfRouteStats(control)
	if err != nil {
		rfSetupFail(t, "engine /stats: %v", err)
	}
	sum := sha256.Sum256(payload)
	payloadSHA := hex.EncodeToString(sum[:])
	if payloadSHA != stats0.PayloadSHA256 || stats0.Encoding != "plain" || stats0.Closed {
		rfSetupFail(t, "engine: payload sha256 %s against %s, encoding %q, closed %t",
			payloadSHA, stats0.PayloadSHA256, stats0.Encoding, stats0.Closed)
	}

	// 4. The endpoints file.
	endpoints := filepath.Join(workdir, "endpoints-"+window+".yaml")
	if err := os.WriteFile(endpoints, []byte(rfEndpointsYAML(model, basePort, pods)), 0o600); err != nil {
		rfSetupFail(t, "endpoints file: %v", err)
	}

	// 5-7. Redis, the cache with its loop, the Server: main's values with its
	// flag defaults.
	rc := utils.GetRedisClient()
	if rc == nil {
		rfSetupFail(t, "no Redis at %s:%s", os.Getenv("REDIS_HOST"), os.Getenv("REDIS_PORT"))
	}
	stopCh := make(chan struct{}) // never closed: the process exits after the test
	cache.InitWithOptions(nil, stopCh, cache.InitOptions{
		IsGateway:                     true,
		EnableKVSync:                  false,
		RedisClient:                   rc,
		ModelRouterProvider:           routing.ModelRouterFactory,
		DiscoveryProvider:             discovery.NewStaticProvider(endpoints),
		DisableModelClaimPodBindings:  false,
		ModelListMaxAge:               0,
		DiscoveryCheckInterval:        10 * time.Second,
		DiscoveryUnreachableThreshold: 30 * time.Second,
	})
	s := NewServerWithOptions(rc, nil, nil, ServerOptions{ModelListMode: ModelListKnown})
	mc, ok := s.cache.(cache.MetricRecordCache)
	if !ok {
		rfSetupFail(t, "the cache has no metric records")
	}
	podList, err := s.cache.ListPodsByModel(model)
	if err != nil || podList == nil || podList.Len() != pods {
		listed := -1
		if podList != nil {
			listed = podList.Len()
		}
		rfSetupFail(t, "the cache lists %d pods for %s, want %d (%v)", listed, model, pods, err)
	}
	var podNames []rfPod
	for _, p := range podList.All() {
		podNames = append(podNames, rfPod{p.Name, p.Namespace})
	}

	// 8. The prompt pool.
	prompts := rfPromptPool()
	promptSHA := rfPromptPoolSHA(prompts)
	if promptSHA != rfPromptPoolSHA256 {
		rfSetupFail(t, "prompt pool sha256 %s, want %s", promptSHA, rfPromptPoolSHA256)
	}

	// 9. The sender's connection and hello.
	ln, err := net.Listen("tcp", listen)
	if err != nil {
		rfSetupFail(t, "listen %s: %v", listen, err)
	}
	_ = ln.(*net.TCPListener).SetDeadline(time.Now().Add(30 * time.Second))
	c, err := ln.Accept()
	if err != nil {
		rfSetupFail(t, "no sender within 30 s: %v", err)
	}
	_ = ln.Close()
	conn := c.(*net.TCPConn)
	_ = conn.SetReadDeadline(time.Now().Add(30 * time.Second))
	var hello [rfFrameSize]byte
	if _, err := io.ReadFull(conn, hello[:]); err != nil {
		rfSetupFail(t, "hello: %v", err)
	}
	_ = conn.SetReadDeadline(time.Time{})
	h := rfDecodeFrame(hello[:])
	if h.kind != rfKindHello || h.id == 0 || h.id >= uint64(rfFlushID) {
		rfSetupFail(t, "bad hello: kind %d, n %d", h.kind, h.id)
	}
	if h.tSched != seed {
		rfSetupFail(t, "hello seed %d, want %d", h.tSched, seed)
	}
	rs := rfNewLoop(s, model, prompts, h.id)

	// 10. RF_SETUP, the last line of the start-up part of stderr.
	setup := [][2]string{
		{"window", window}, {"case", kase}, {"round", strconv.Itoa(round)}, {"cpus", strconv.Itoa(cpus)},
		{"pods", strconv.Itoa(pods)}, {"arm", arm}, {"position", strconv.Itoa(position)},
		{"seed", strconv.FormatInt(seed, 10)}, {"hello_seed", strconv.FormatInt(h.tSched, 10)},
		{"count_s", strconv.Itoa(countS)}, {"cgroup", cg.path},
		{"cpu_max", strings.ReplaceAll(cg.cpuMax, " ", "_")}, {"cpu_max_burst", cg.cpuMaxBurst},
		{"gomaxprocs", strconv.Itoa(gomaxprocs)}, {"num_cpu", strconv.Itoa(runtime.NumCPU())},
		{"cpus_allowed", cpusAllowed}, {"uid", strconv.Itoa(os.Getuid())}, {"euid", strconv.Itoa(os.Geteuid())},
		{"aibrix_env", rfEnvString(aibrixEnv)}, {"strategy", string(routing.RouterPrefixCache)},
		{"stale_threshold_ms", strconv.FormatInt(threshold.Milliseconds(), 10)},
		{"payload_sha256", payloadSHA}, {"payload_encoding", stats0.Encoding}, {"payload_model", model},
		{"prompt_pool_sha256", promptSHA}, {"prompts", strconv.Itoa(len(prompts))},
		{"redis", os.Getenv("REDIS_HOST") + ":" + os.Getenv("REDIS_PORT")},
		{"blacklist_enabled", strconv.FormatBool(blacklist.Enabled)}, {"klog", klogArr},
		{"stderr_path", stderrPath}, {"clock_pair_gap_ns", strconv.FormatInt(rfPairGapNs, 10)},
		{"go", runtime.Version()}, {"listen", listen},
	}
	parts := make([]string, len(setup))
	for i, kv := range setup {
		parts[i] = kv[0] + "=" + kv[1]
	}
	fmt.Fprintf(os.Stderr, "RF_SETUP %s\n", strings.Join(parts, " "))

	// 11. t0. The window's own messages are the only warm-up of the prefix
	// index.
	t0 := rfNow()
	t0Real := time.Now().UnixNano()
	var reply [rfReplySize]byte
	rfEncodeReply(reply[:], rfHelloReplyID, t0, t0Real, rfPairGapNs, 0, rfStatusOK)
	if _, err := conn.Write(reply[:]); err != nil {
		t.Fatalf("hello reply: %v", err)
	}
	fmt.Printf("RF_READY t0_mono_ns=%d t0_real_ns=%d\n", t0, t0Real)

	tl := rfTimeline(countS)
	writerDone := make(chan int64, 1)
	go rs.reader(conn)
	go rs.writer(bufio.NewWriterSize(conn, rfWriterBufSize), writerDone)
	spinDone := make(chan rfSpin, 1)
	if arm == "p1" {
		go func() {
			spinDone <- rfSpinner(t0+tl.spinStart, t0+tl.spinStop, 50*int64(time.Millisecond), 5*int64(time.Millisecond))
		}()
	}
	out := &rfTimelineOut{}
	timelineDone := make(chan struct{})
	go func() {
		defer close(timelineDone)
		rfSleepUntil(t0 + tl.k2)
		out.k2Ages, out.k2Missing, out.capacityPositive = rfRecords(mc, podNames, model)
		if out.f49, out.r49, out.err = rfCounters(); out.err != nil {
			return
		}
		rfSleepUntil(t0 + tl.guardA)
		if out.a, out.err = rfReadGuard(cg.dir, control); out.err != nil {
			return
		}
		rfSleepUntil(t0 + tl.guardB)
		if out.b, out.err = rfReadGuard(cg.dir, control); out.err != nil {
			return
		}
		out.complete = true
	}()

	// The drain (code design 3.6).
	deadline := t0 + tl.deadline
	until := func(at int64) <-chan time.Time { return time.After(time.Duration(at - rfNow())) }
	select {
	case <-rs.endCh:
	case <-until(deadline):
	}
	select {
	case <-rs.endCh:
	default:
		_ = conn.CloseRead() // no END by the deadline: stop the reader
	}
	readerFinished := false
	select {
	case <-rs.readerDone:
		readerFinished = true
	case <-until(deadline + int64(time.Second)):
	}
	// Wait for the handlers only once the reader has stopped adding them; a
	// reader still running is a K11 void.
	if readerFinished {
		wgDone := make(chan struct{})
		go func() { rs.wg.Wait(); close(wgDone) }()
		select {
		case <-wgDone:
		case <-until(deadline):
		}
	}
	rs.done <- rfFlushID
	writerReplies := int64(-1)
	select {
	case writerReplies = <-writerDone:
	case <-until(deadline + int64(time.Second)):
	}
	// out is read only after the timeline goroutine has finished.
	select {
	case <-timelineDone:
		if !out.complete {
			t.Fatalf("the timeline did not complete: %v", out.err)
		}
	case <-until(deadline + int64(time.Second)):
		t.Fatalf("the timeline did not complete by the deadline + 1 s")
	}
	// P1's spinner: its last burst starts before t0+7.2+C+0.2 s; -1 if it
	// has not finished by the deadline + 1 s.
	spin := rfSpin{}
	if arm == "p1" {
		select {
		case spin = <-spinDone:
		case <-until(deadline + int64(time.Second)):
			spin = rfSpin{bursts: -1, spunNs: -1, lateMaxNs: -1}
		}
	}

	// Step 3, in order: engine /stats (D), F_D and R_D, record ages,
	// strategy counts, the checks, the lines.
	d, err := rfRouteStats(control)
	require.NoError(t, err, "engine /stats in the drain")
	fD, rD, err := rfCounters()
	require.NoError(t, err, "the default registry in the drain")
	drainAges, _, _ := rfRecords(mc, podNames, model)
	stratOK, stratOther := rs.stratOK.Load(), rs.stratOther.Load()
	strategies := map[string]int64{rfExpectedStrategy: stratOK}
	if stratOther > 0 {
		strategies[rs.otherName] += stratOther
	}

	a, b := out.a, out.b
	spanNs := b.at - a.at
	rt, err := rfRuntimeDiff(a.rt, b.rt)
	require.NoError(t, err)
	engineResponses, err := rfPortSum(a.eng.PerPort, b.eng.PerPort, pods)
	require.NoError(t, err)
	portsAD, err := rfPortSum(a.eng.PerPort, d.PerPort, pods)
	require.NoError(t, err)
	cgd := b.cg.sub(a.cg)
	user, sys := b.user-a.user, b.sys-a.sys
	_, k2Median, k2Max := rfAgeSpread(out.k2Ages)
	drainMin, drainMedian, drainMax := rfAgeSpread(drainAges)
	rejections := rfRejectionDelta(out.r49, rD)
	fetchK2D := rfCounterDelta(out.f49, fD)
	closeRel := int64(-1)
	if arm != "on" && d.ClosedAtNs > 0 {
		closeRel = d.ClosedAtNs - t0
	}
	received, finished := rs.received.Load(), rs.finished.Load()
	endReceived := false
	select {
	case <-rs.endCh:
		endReceived = true
	default:
	}
	scrapesPerS := float64(engineResponses) / (float64(spanNs) / 1e9)
	targetPerS := float64(pods * rfPodRatePerS)

	res := rfRouteResult{
		Window: window, Case: kase, Round: round, CPUs: cpus, Pods: pods, Arm: arm,
		Position: position, Seed: seed, CountS: countS, GOMAXPROCS: gomaxprocs,
		CPUsAllowed: cpusAllowed, Klog: klogArr, ClockPairGapNs: rfPairGapNs,
		T0MonoNs: t0, T0RealNs: t0Real,
		N: int64(rs.n), Received: received, Finished: finished, Unfinished: received - finished,
		StatusErrors: rs.statusErrors.Load(), IDErrors: rs.idErrors.Load(),
		EndReceived: endReceived, EndCount: rs.endCount.Load(), WriterReplies: writerReplies,
		ResolvedStrategies: strategies,
		GuardARelNs:        a.at - t0, GuardBRelNs: b.at - t0,
		CPUUserS: user, CPUSysS: sys, Cores: (user + sys) / (float64(spanNs) / 1e9),
		CgUsageUsec: cgd.usageUsec, CgUserUsec: cgd.userUsec, CgSystemUsec: cgd.systemUsec,
		CgNrPeriods: cgd.nrPeriods, CgNrThrottled: cgd.nrThrottled, CgThrottledUsec: cgd.throttledUsec,
		CPUMax:   cg.cpuMax,
		GCCycles: rt.gcCycles, GCPauses: rt.gcPauses, GCPauseUpperNs: rt.gcPauseUpperNs, GCPauseInf: rt.gcPauseInf,
		GCCPUS: rt.gcCPU, GCAssistCPUS: rt.assistCPU, CPUClassesTotalS: rt.totalCPU,
		AllocBytes: rt.allocBytes, AllocObjects: rt.allocObjects, LiveHeapBytes: rt.liveHeap,
		HarnessHeapBytes:       rfHarnessHeapBytes(prompts, rs.n),
		SchedLatencyP99UpperNs: rt.schedP99UpperNs,
		EngineResponses:        engineResponses, ScrapesPerS: scrapesPerS, TargetPerS: targetPerS,
		OfTarget: scrapesPerS / targetPerS, FetchFailuresK2D: fetchK2D,
		K2Missing: out.k2Missing, K2AgeMSMedian: k2Median, K2AgeMSMax: k2Max,
		CapacityPositive: out.capacityPositive,
		DrainAgeMSMin:    drainMin, DrainAgeMSMedian: drainMedian, DrainAgeMSMax: drainMax,
		Rejections: rejections, RejectionsStale: rejections["stale"],
		CloseRelNs: closeRel, WindowPortResponsesAD: portsAD, ResponsesAfterClose: d.ResponsesAfterClose,
		SpinBursts: spin.bursts, SpinNs: spin.spunNs, SpinLateMaxNs: spin.lateMaxNs,
		PayloadModel: model, PayloadSHA256: payloadSHA, PromptPoolSHA256: promptSHA,
	}
	res.Checks = map[string]string{
		"k2":  rfCheckK2(out.k2Missing, k2Max, out.capacityPositive),
		"k4":  rfCheckK4(arm, fetchK2D),
		"k7":  rfCheckK7(cgd.usageUsec, spanNs, quotaCores, user, sys),
		"k9":  rfCheckK9(arm, portsAD),
		"k10": rfCheckK10(arm, rejections),
		"k11": rfCheckK11(rfK11Input{
			statusErrors: res.StatusErrors, idErrors: res.IDErrors, unfinished: res.Unfinished,
			readerUnfinished: !readerFinished, endReceived: endReceived, received: received, endCount: res.EndCount,
			writerReplies: writerReplies, finished: finished, stratOther: stratOther,
		}),
	}
	line, err := json.Marshal(res)
	require.NoError(t, err)
	fmt.Printf("RF_ROUTE_LOOP %s\n", line)
	words := make([]string, len(rfCheckKeys))
	for i, k := range rfCheckKeys {
		words[i] = k + "=" + rfCheckWord(res.Checks[k])
	}
	fmt.Printf("RF_CHECKS %s\n", strings.Join(words, " "))
}

// TestRFRouteProbe prints the quota the process runs under (V1, V2).
func TestRFRouteProbe(t *testing.T) {
	if os.Getenv("RF_ROUTE_PROBE") != "1" {
		t.Skip("opt-in: run by bench/scrape/run-route-loop.sh with RF_ROUTE_PROBE=1")
	}
	if runtime.GOOS != "linux" {
		t.Skip("Linux only")
	}
	cg, err := rfOwnCgroup()
	require.NoError(t, err)
	fmt.Printf("RF_PROBE cgroup=%s cpu_max=%s cpu_max_burst=%s gomaxprocs=%d num_cpu=%d cpus_allowed=%s uid=%d euid=%d\n",
		cg.path, strings.ReplaceAll(cg.cpuMax, " ", "_"), cg.cpuMaxBurst, runtime.GOMAXPROCS(0),
		runtime.NumCPU(), rfCPUsAllowed(t), os.Getuid(), os.Geteuid())
}

// TestRFRouteSpin spins RF_ROUTE_SPIN_THREADS goroutines for RF_ROUTE_SPIN_S
// seconds and prints the cores used (getrusage), the throttling (cgroup
// cpu.stat) and the run delay of its threads (V4, V5).
func TestRFRouteSpin(t *testing.T) {
	if os.Getenv("RF_ROUTE_SPIN") != "1" {
		t.Skip("opt-in: run by bench/scrape/run-route-loop.sh with RF_ROUTE_SPIN=1")
	}
	if runtime.GOOS != "linux" {
		t.Skip("Linux only")
	}
	seconds := rfEnvInt(t, "RF_ROUTE_SPIN_S")
	threads := rfEnvInt(t, "RF_ROUTE_SPIN_THREADS")
	cg, err := rfOwnCgroup()
	require.NoError(t, err)

	st0, err := rfReadCPUStat(cg.dir)
	require.NoError(t, err)
	u0, s0 := rfCPU(t)
	rd0, err := rfRunDelay()
	require.NoError(t, err)
	start := time.Now()
	var wg sync.WaitGroup
	for i := 0; i < threads; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for time.Since(start) < time.Duration(seconds)*time.Second {
			}
		}()
	}
	wg.Wait()
	elapsed := time.Since(start).Seconds()
	rd1, err := rfRunDelay()
	require.NoError(t, err)
	u1, s1 := rfCPU(t)
	st1, err := rfReadCPUStat(cg.dir)
	require.NoError(t, err)

	d := st1.sub(st0)
	fmt.Printf("RF_SPIN seconds=%.3f cores=%.4f nr_periods=%d nr_throttled=%d throttled_usec=%d run_delay_ns=%d\n",
		elapsed, (u1-u0+s1-s0)/elapsed, d.nrPeriods, d.nrThrottled, d.throttledUsec, rd1-rd0)
}

// rfGoProbe is the body of the goroutine whose start TestRFRouteLoopHelpers
// measures.
func rfGoProbe(wg *sync.WaitGroup) { wg.Done() }

func TestRFRouteLoopHelpers(t *testing.T) {
	rfClockInit()

	// M2's subtests of the copied helpers, unchanged.
	t.Run("payload model", func(t *testing.T) {
		one := "# HELP vllm:kv_cache_usage_perc usage\n" +
			"# TYPE vllm:kv_cache_usage_perc gauge\n" +
			"vllm:kv_cache_usage_perc{engine=\"0\",model_name=\"org/m-1\"} 0.5\n" +
			"vllm:num_requests_running{model_name=\"other\"} 1\n"
		name, err := rfPayloadModel(one)
		require.NoError(t, err)
		require.Equal(t, "org/m-1", name)

		_, err = rfPayloadModel("vllm:num_requests_running{model_name=\"m\"} 1\n")
		require.Error(t, err, "no kv_cache_usage_perc line")

		_, err = rfPayloadModel(one + "vllm:kv_cache_usage_perc{model_name=\"m2\"} 0.1\n")
		require.Error(t, err, "two model names")

		_, err = rfPayloadModel("# HELP vllm:kv_cache_usage_perc{model_name=\"m\"} x\n")
		require.Error(t, err, "a comment line is not a sample")
	})

	t.Run("nearest rank", func(t *testing.T) {
		ten := []float64{1, 2, 3, 4, 5, 6, 7, 8, 9, 10}
		require.Equal(t, 5.0, rfNearestRank(ten, 50))
		require.Equal(t, 10.0, rfNearestRank(ten, 99))
		require.Equal(t, 7.0, rfNearestRank([]float64{7}, 50))
		require.Equal(t, 7.0, rfNearestRank([]float64{7}, 99))
		require.Equal(t, 1.0, rfNearestRank([]float64{1, 2}, 50)) // the lower median
		require.Equal(t, 2.0, rfNearestRank([]float64{1, 2}, 99))
	})

	t.Run("record age", func(t *testing.T) {
		t0 := time.Unix(1000, 0)
		require.Equal(t, 1.5, rfAgeMS(t0.Add(1500*time.Microsecond), t0)) // 1.5 ms after the record
		require.Equal(t, 0.0, rfAgeMS(t0, t0))
	})

	t.Run("getrusage", func(t *testing.T) {
		// rfCPU reads this process's CPU time; spinning on the CPU for 20 ms
		// must raise it, and neither part may go down.
		u0, s0 := rfCPU(t)
		spins := 0
		for start := time.Now(); time.Since(start) < 20*time.Millisecond; {
			spins++
		}
		u1, s1 := rfCPU(t)
		require.Greater(t, spins, 0)
		require.GreaterOrEqual(t, u1, u0)
		require.GreaterOrEqual(t, s1, s0)
		require.Greater(t, u1+s1, u0+s0)
	})

	t.Run("counter delta", func(t *testing.T) {
		require.Equal(t, int64(2), rfCounterDelta(5, 7))
		require.Equal(t, int64(2), rfCounterDelta(5, 6.9999999)) // rounded, not truncated
		require.Equal(t, int64(0), rfCounterDelta(3, 3))
		require.Equal(t, int64(-2), rfCounterDelta(7, 5)) // after minus before, not the reverse
	})

	t.Run("cpu list", func(t *testing.T) {
		for list, want := range map[string][]int{"2-3": {2, 3}, "2,3": {2, 3}, "2": {2}, "0-1,3": {0, 1, 3}} {
			got, err := rfCPUList(list)
			require.NoError(t, err)
			require.Equal(t, want, got, list)
		}
		for _, bad := range []string{"", "a", "3-2", "1-"} {
			_, err := rfCPUList(bad)
			require.Error(t, err, bad)
		}
	})

	t.Run("fetch failures", func(t *testing.T) {
		// The counter the worker increments on a failed fetch is found in the
		// default registry and summed over its label values.
		before := rfFetchFailures(t)
		metrics.IncrementPodMetricsFetchFailure("vllm", metrics.PodMetricsFetchFailureReasonFetchError)
		metrics.IncrementPodMetricsFetchFailure("sglang", metrics.PodMetricsFetchFailureReasonFetchError)
		require.Equal(t, before+2, rfFetchFailures(t))
	})

	// M3's subtests.
	t.Run("frame layout", func(t *testing.T) {
		var b [rfFrameSize]byte
		f := rfFrame{kind: rfKindDecision, prompt: 4095, id: 0x0102030405060708, tSched: -2, tSend: 1 << 40}
		rfEncodeFrame(b[:], f)
		require.Equal(t, f, rfDecodeFrame(b[:]))
		require.Equal(t, []byte{1, 0, 0, 0, 0xff, 0x0f, 0, 0}, b[0:8])
		require.Equal(t, []byte{8, 7, 6, 5, 4, 3, 2, 1}, b[8:16])
		require.Equal(t, []byte{0xfe, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff}, b[16:24])
		require.Equal(t, []byte{0, 0, 0, 0, 0, 1, 0, 0}, b[24:32])
	})

	t.Run("reply layout", func(t *testing.T) {
		var b [rfReplySize]byte
		for i := range b {
			b[i] = 0xaa // the encoder must clear the padding
		}
		rfEncodeReply(b[:], 7, 10, 20, 30, 40, rfStatusEmpty)
		le := binary.LittleEndian
		require.Equal(t, uint64(7), le.Uint64(b[0:]))
		require.Equal(t, uint64(10), le.Uint64(b[8:]))
		require.Equal(t, uint64(20), le.Uint64(b[16:]))
		require.Equal(t, uint64(30), le.Uint64(b[24:]))
		require.Equal(t, uint64(40), le.Uint64(b[32:]))
		require.Equal(t, byte(2), b[40])
		require.Equal(t, make([]byte, 7), b[41:48])

		rfEncodeReply(b[:], rfHelloReplyID, 5, -1, 3, 0, rfStatusOK)
		require.Equal(t, ^uint64(0), le.Uint64(b[0:]))
		require.Equal(t, int64(-1), int64(le.Uint64(b[16:])))
	})

	t.Run("accept", func(t *testing.T) {
		rs := rfNewLoop(nil, "m", nil, 4)
		_, start, _ := rs.accept(rfFrame{kind: rfKindDecision, id: 0, prompt: 5}, 100)
		require.True(t, start)
		require.Equal(t, rfStamp{kind: rfKindDecision, prompt: 5, tRecv: 100}, rs.stamps[0])
		for _, bad := range []rfFrame{
			{kind: rfKindDecision, id: 0},               // repeated
			{kind: rfKindNoop, id: 4},                   // out of range
			{kind: rfKindDecision, id: 2, prompt: 4096}, // prompt out of range
			{kind: 7, id: 3},                            // unknown kind
			{kind: rfKindHello, id: 3},                  // a second hello
		} {
			_, start, end := rs.accept(bad, 1)
			require.False(t, start || end, "%+v", bad)
		}
		require.Equal(t, int64(5), rs.idErrors.Load())
		id, start, _ := rs.accept(rfFrame{kind: rfKindNoop, id: 3}, 200)
		require.True(t, start)
		require.Equal(t, uint32(3), id)
		_, _, end := rs.accept(rfFrame{kind: rfKindEnd, id: 9}, 300)
		require.True(t, end)
		require.Equal(t, int64(9), rs.endCount.Load())
		require.Equal(t, int64(2), rs.received.Load())
	})

	t.Run("reader and writer with no-ops", func(t *testing.T) {
		// Frames split across writes; one tRecv per Read; a frame after END is
		// an id error; every no-op gets one reply.
		const n = 5
		var stream []byte
		var b [rfFrameSize]byte
		for i := 0; i < n; i++ {
			rfEncodeFrame(b[:], rfFrame{kind: rfKindNoop, id: uint64(i)})
			stream = append(stream, b[:]...)
		}
		rfEncodeFrame(b[:], rfFrame{kind: rfKindEnd, id: n})
		stream = append(stream, b[:]...)
		rfEncodeFrame(b[:], rfFrame{kind: rfKindNoop, id: 0}) // after END
		stream = append(stream, b[:]...)

		rs := rfNewLoop(nil, "m", nil, n)
		go rs.reader(bytes.NewReader(stream)) // one Read returns every frame
		<-rs.readerDone
		rs.wg.Wait()
		require.Equal(t, int64(n), rs.received.Load())
		require.Equal(t, int64(n), rs.endCount.Load())
		require.Equal(t, int64(1), rs.idErrors.Load(), "the frame after END")
		for i := 1; i < n; i++ {
			require.Equal(t, rs.stamps[0].tRecv, rs.stamps[i].tRecv, "one tRecv per Read")
		}
		var out bytes.Buffer
		report := make(chan int64, 1)
		rs.done <- rfFlushID
		rs.writer(bufio.NewWriter(&out), report)
		require.Equal(t, int64(n), <-report)
		require.Equal(t, n*rfReplySize, out.Len())
		seen := map[uint64]bool{}
		for off := 0; off < out.Len(); off += rfReplySize {
			r := out.Bytes()[off:]
			id := binary.LittleEndian.Uint64(r)
			seen[id] = true
			tRecv := int64(binary.LittleEndian.Uint64(r[8:]))
			tStart := int64(binary.LittleEndian.Uint64(r[16:]))
			tEnd := int64(binary.LittleEndian.Uint64(r[24:]))
			require.True(t, tRecv > 0 && tRecv <= tStart && tStart <= tEnd, "id %d", id)
			require.Equal(t, byte(rfStatusOK), r[40])
		}
		require.Len(t, seen, n)

		// A reader that gets its frames split across reads: every frame
		// finished by one Read gets that Read's tRecv.
		rs3 := rfNewLoop(nil, "m", nil, n)
		pr, pw := io.Pipe()
		go rs3.reader(pr)
		_, _ = pw.Write(stream[:48])   // frame 0 and half of frame 1
		_, _ = pw.Write(stream[48:96]) // the rest of frame 1, all of frame 2
		_, _ = pw.Write(stream[96 : (n+1)*rfFrameSize])
		<-rs3.readerDone
		rs3.wg.Wait()
		require.NotEqual(t, rs3.stamps[0].tRecv, rs3.stamps[1].tRecv)
		require.Equal(t, rs3.stamps[1].tRecv, rs3.stamps[2].tRecv)
		require.Equal(t, rs3.stamps[3].tRecv, rs3.stamps[4].tRecv)
		require.Equal(t, int64(0), rs3.idErrors.Load())
		_ = pw.Close()
	})

	t.Run("writer flush sentinel", func(t *testing.T) {
		rs := rfNewLoop(nil, "m", nil, 3)
		for i := range rs.stamps {
			rs.stamps[i] = rfStamp{kind: rfKindNoop, tRecv: 1, tStart: 2, tEnd: 3}
		}
		var out bytes.Buffer
		report := make(chan int64, 1)
		go rs.writer(bufio.NewWriterSize(&out, rfWriterBufSize), report)
		rs.done <- 0
		rs.done <- 2
		rs.done <- rfFlushID
		require.Equal(t, int64(2), <-report)
		rs.done <- 1 // after the report: the writer has returned
		time.Sleep(20 * time.Millisecond)
		require.Equal(t, 2*rfReplySize, out.Len())
		require.Equal(t, uint64(2), binary.LittleEndian.Uint64(out.Bytes()[rfReplySize:]))
	})

	t.Run("zero allocations", func(t *testing.T) {
		const runs = 200
		rs := rfNewLoop(nil, "m", nil, 2*(runs+1))
		var frame [rfFrameSize]byte
		next := uint64(0)
		decode := testing.AllocsPerRun(runs, func() {
			rfEncodeFrame(frame[:], rfFrame{kind: rfKindNoop, id: next})
			next++
			if _, start, _ := rs.accept(rfDecodeFrame(frame[:]), rfNow()); !start {
				panic("not accepted")
			}
		})
		require.Zero(t, decode, "frame decode and stamp store")
		require.Zero(t, testing.AllocsPerRun(runs, func() { _ = rfNow() }), "rfNow")
		fin := uint32(0)
		require.Zero(t, testing.AllocsPerRun(runs, func() {
			rs.finish(fin, rfNow(), rfNow(), 0, rfStatusOK, 0)
			fin++
			<-rs.done
		}), "stamp store and channel send")
		bw := bufio.NewWriterSize(io.Discard, rfWriterBufSize)
		var reply [rfReplySize]byte
		require.Zero(t, testing.AllocsPerRun(runs, func() {
			rs.encodeReply(reply[:], 1)
			_, _ = bw.Write(reply[:])
		}), "reply encode")

		var wg sync.WaitGroup
		goAllocs := testing.AllocsPerRun(runs, func() {
			wg.Add(1)
			go rfGoProbe(&wg)
			wg.Wait()
		})
		t.Logf("RF_GO_ALLOCS %.2f", goAllocs) // measured, not asserted (D5)
	})

	t.Run("clock", func(t *testing.T) {
		rfClockInit()
		require.GreaterOrEqual(t, rfPairGapNs, int64(0))
		prev := rfNow()
		for i := 0; i < 100000; i++ {
			now := rfNow()
			require.GreaterOrEqual(t, now, prev)
			prev = now
		}
		var ts unix.Timespec
		require.NoError(t, unix.ClockGettime(unix.CLOCK_MONOTONIC, &ts))
		diff := rfNow() - ts.Nano()
		require.Less(t, math.Abs(float64(diff)), float64(10*time.Millisecond), "rfNow against CLOCK_MONOTONIC")
	})

	t.Run("prompt pool", func(t *testing.T) {
		prompts := rfPromptPool()
		require.Len(t, prompts, 4096)
		distinct := map[string]bool{}
		prefixes := map[string]bool{}
		firstBlocks := map[string]bool{}
		for g := 0; g < 64; g++ {
			prefix := prompts[g*64][:2048]
			prefixes[prefix] = true
			firstBlocks[prefix[:128]] = true
			for j := 0; j < 64; j++ {
				p := prompts[g*64+j]
				require.Len(t, p, 2816)
				require.Equal(t, prefix, p[:2048], "group %d prompt %d", g, j)
				require.Equal(t, -1, strings.IndexFunc(p, func(r rune) bool { return !strings.ContainsRune(rfPromptAlphabet, r) }))
				distinct[p] = true
				if j > 0 {
					require.NotEqual(t, prompts[g*64+j-1][2048:2048+128], p[2048:2048+128], "suffixes share a block")
				}
			}
		}
		require.Len(t, distinct, 4096)
		require.Len(t, prefixes, 64, "prefixes not shared across groups")
		require.Len(t, firstBlocks, 64, "groups share no first block")
		require.Equal(t, rfPromptPoolSHA256, rfPromptPoolSHA(prompts))
		require.Equal(t, rfPromptPoolSHA(prompts), rfPromptPoolSHA(rfPromptPool()), "deterministic")
	})

	t.Run("cgroup files", func(t *testing.T) {
		p, err := rfParseCgroup("0::/system.slice/rf-m3-main-r1-c1-p16-w1.scope\n")
		require.NoError(t, err)
		require.Equal(t, "/system.slice/rf-m3-main-r1-c1-p16-w1.scope", p)
		_, err = rfParseCgroup("12:cpu,cpuacct:/x\n")
		require.Error(t, err, "cgroup v1 only")

		q, per, err := rfParseCPUMax("100000 100000\n")
		require.NoError(t, err)
		require.Equal(t, [2]int64{100000, 100000}, [2]int64{q, per})
		q, per, err = rfParseCPUMax("max 100000")
		require.NoError(t, err)
		require.Equal(t, [2]int64{-1, 100000}, [2]int64{q, per})
		for _, bad := range []string{"", "100000", "x 100000", "100000 0", "0 100000"} {
			_, _, err = rfParseCPUMax(bad)
			require.Error(t, err, bad)
		}

		st, err := rfParseCPUStat("usage_usec 1000\nuser_usec 600\nsystem_usec 400\n" +
			"core_sched.force_idle_usec 0\nnr_periods 50\nnr_throttled 45\nthrottled_usec 9000\n" +
			"nr_bursts 0\nburst_usec 0\n")
		require.NoError(t, err)
		require.Equal(t, rfCPUStat{1000, 600, 400, 50, 45, 9000}, st)
		require.Equal(t, rfCPUStat{900, 500, 300, 40, 40, 8000}, st.sub(rfCPUStat{100, 100, 100, 10, 5, 1000}))
		_, err = rfParseCPUStat("usage_usec 1\nuser_usec 1\nsystem_usec 0\n")
		require.Error(t, err, "no throttling fields: no cpu controller")

		rd, err := rfParseSchedstat("123456 7890 12\n")
		require.NoError(t, err)
		require.Equal(t, int64(7890), rd)
		_, err = rfParseSchedstat("1\n")
		require.Error(t, err)
	})

	t.Run("checks", func(t *testing.T) {
		require.Equal(t, "ok", rfCheckK2(0, 1000, 0))
		require.Contains(t, rfCheckK2(1, 10, 0), "stop: ")
		require.Contains(t, rfCheckK2(0, 1000.1, 0), "stop: ")
		require.Contains(t, rfCheckK2(0, 10, 2), "stop: ")

		require.Equal(t, "ok", rfCheckK4("off", 500))
		require.Equal(t, "ok", rfCheckK4("on", 0))
		require.Contains(t, rfCheckK4("on", 1), "stop: ")

		// 1 CPU over 40 s: 40.8 s of usage is the limit; getrusage within 5 %.
		span := int64(40 * time.Second)
		require.Equal(t, "ok", rfCheckK7(40_800_000, span, 1, 39, 1.8))
		require.Contains(t, rfCheckK7(40_800_001, span, 1, 39, 1.800001), "above quota")
		require.Contains(t, rfCheckK7(20_000_000, span, 1, 21.1, 0), "differ")
		require.Equal(t, "ok", rfCheckK7(20_000_000, span, 1, 21, 0)) // exactly 5 %
		require.Contains(t, rfCheckK7(0, span, 1, 0, 0), "stop: ")

		require.Equal(t, "ok", rfCheckK9("on", 900))
		require.Equal(t, "ok", rfCheckK9("off", 0))
		require.Contains(t, rfCheckK9("p1", 1), "void: ")

		zero := map[string]int64{"stale": 0, "missing": 0, "invalid": 0, "lookup_error": 0}
		require.Equal(t, "ok", rfCheckK10("off", zero))
		require.Equal(t, "ok", rfCheckK10("on", map[string]int64{"stale": 40, "missing": 0}))
		require.Contains(t, rfCheckK10("off", map[string]int64{"stale": 1}), "void: ")
		require.Contains(t, rfCheckK10("p1", map[string]int64{"missing": 1}), "void: ")
		require.Contains(t, rfCheckK10("on", map[string]int64{"stale": 3, "missing": 1}), "1 missing")

		good := rfK11Input{endReceived: true, received: 10, endCount: 10, writerReplies: 10, finished: 10}
		require.Equal(t, "ok", rfCheckK11(good))
		for name, bad := range map[string]func(*rfK11Input){
			"status":   func(in *rfK11Input) { in.statusErrors = 1 },
			"id":       func(in *rfK11Input) { in.idErrors = 1 },
			"unfin":    func(in *rfK11Input) { in.unfinished = 1 },
			"no end":   func(in *rfK11Input) { in.endReceived = false },
			"count":    func(in *rfK11Input) { in.endCount = 11 },
			"replies":  func(in *rfK11Input) { in.writerReplies = -1 },
			"strategy": func(in *rfK11Input) { in.stratOther = 1 },
			"reader":   func(in *rfK11Input) { in.readerUnfinished = true },
		} {
			in := good
			bad(&in)
			require.Contains(t, rfCheckK11(in), "void: ", name)
		}

		require.Equal(t, "ok", rfCheckWord("ok"))
		require.Equal(t, "stop", rfCheckWord("stop: a; b"))
		require.Equal(t, "void", rfCheckWord("void: x"))
	})

	t.Run("rejections", func(t *testing.T) {
		str := func(s string) *string { return &s }
		f := func(v float64) *float64 { return &v }
		metric := func(reason, m string, v float64) *dto.Metric {
			return &dto.Metric{
				Label:   []*dto.LabelPair{{Name: str("metric"), Value: str(m)}, {Name: str("reason"), Value: str(reason)}},
				Counter: &dto.Counter{Value: f(v)},
			}
		}
		families := []*dto.MetricFamily{
			{Name: str("other_total"), Metric: []*dto.Metric{metric("stale", "gpu", 100)}},
			{Name: str(rfRejectFamily), Metric: []*dto.Metric{
				metric("stale", "gpu", 3), metric("stale", "cpu", 2), metric("missing", "gpu", 1), metric("invalid", "gpu", 0),
			}},
		}
		got := rfRejectionsFrom(families)
		require.Equal(t, map[string]int64{"stale": 5, "missing": 1, "invalid": 0}, got)
		require.Equal(t, map[string]int64{"stale": 2, "missing": 0, "invalid": 0, "lookup_error": -1},
			rfRejectionDelta(map[string]int64{"stale": 3, "missing": 1, "lookup_error": 1}, got))
		// The gateway registers the family in the default registry.
		require.Contains(t, rfRejections(t), "stale")

		// rfCounters reads what M2's rfFetchFailures and rfRejections read.
		metrics.IncrementPodMetricsFetchFailure("vllm", metrics.PodMetricsFetchFailureReasonFetchError)
		fetch, rej, err := rfCounters()
		require.NoError(t, err)
		require.Equal(t, rfFetchFailures(t), fetch)
		require.Equal(t, rfRejections(t), rej)
	})

	t.Run("histograms", func(t *testing.T) {
		inf := math.Inf(1)
		buckets := []float64{math.Inf(-1), 1e-6, 2e-6, 4e-6, inf}
		a := rfHist{counts: []uint64{0, 5, 1, 0}, buckets: buckets}
		b := rfHist{counts: []uint64{0, 105, 2, 3}, buckets: buckets}
		d, err := rfHistDelta(a, b)
		require.NoError(t, err)
		require.Equal(t, []uint64{0, 100, 1, 3}, d.counts)
		n, upper, nInf := rfPauseSummary(d)
		require.Equal(t, int64(104), n)
		require.Equal(t, int64(100*2000+1*4000), upper, "upper bounds 2 µs and 4 µs")
		require.Equal(t, int64(3), nInf)
		// p99 of 104: rank 103, in the +Inf bucket.
		require.Equal(t, int64(-1), rfHistP99UpperNs(d))
		d.counts[3] = 0 // p99 of 101: rank 100, in [1 µs, 2 µs)
		require.Equal(t, int64(2000), rfHistP99UpperNs(d))
		require.Equal(t, int64(-1), rfHistP99UpperNs(rfHist{counts: []uint64{0, 0, 0, 0}, buckets: buckets}))

		_, err = rfHistDelta(b, a)
		require.Error(t, err, "a count went down")
		_, err = rfHistDelta(a, rfHist{counts: []uint64{0, 0, 0}, buckets: buckets[:4]})
		require.Error(t, err, "shapes differ")

		// The runtime's own histograms read and subtract.
		s0, err := rfReadRuntime()
		require.NoError(t, err)
		runtime.GC()
		s1, err := rfReadRuntime()
		require.NoError(t, err)
		rd, err := rfRuntimeDiff(s0, s1)
		require.NoError(t, err)
		require.GreaterOrEqual(t, rd.gcCycles, int64(1))
		require.GreaterOrEqual(t, rd.gcPauses, int64(1))
		_, err = json.Marshal(rd.schedP99UpperNs)
		require.NoError(t, err)
	})

	t.Run("aibrix environment", func(t *testing.T) {
		on := rfExpectedAibrixEnv("on")
		require.Len(t, on, 10)
		require.NotContains(t, on, "AIBRIX_ROUTING_METRIC_STALE_THRESHOLD_MS")
		off := rfExpectedAibrixEnv("off")
		require.Equal(t, "600000", off["AIBRIX_ROUTING_METRIC_STALE_THRESHOLD_MS"])
		require.Equal(t, off, rfExpectedAibrixEnv("p1"))

		environ := []string{"PATH=/usr/bin:/bin", "REDIS_HOST=127.0.0.1", "RF_ROUTE_ARM=on"}
		for k, v := range on {
			environ = append(environ, k+"="+v)
		}
		require.Equal(t, on, rfAibrixEnv(environ))
		require.NotEqual(t, off, rfAibrixEnv(environ))
		require.NotEqual(t, on, rfAibrixEnv(append(environ, "AIBRIX_POD_BLACKLIST_ENABLED=false")), "one more name")
		require.Equal(t, "AIBRIX_A=1,AIBRIX_B=x=y", rfEnvString(map[string]string{"AIBRIX_B": "x=y", "AIBRIX_A": "1"}))
		require.Equal(t, 5050*time.Millisecond, rfExpectedThreshold("on"))
		require.Equal(t, 600*time.Second, rfExpectedThreshold("off"))
		require.Equal(t, 600*time.Second, rfExpectedThreshold("p1"))
	})

	t.Run("window identity", func(t *testing.T) {
		require.NoError(t, rfValidateWindow("main-r2-c1-p32-w3", "main", 2, 1, 32, "on", 3, 21032))
		require.NoError(t, rfValidateWindow("main-r2-c1-p32-w1-rerun", "main", 2, 1, 32, "off", 3, 21032))
		require.NoError(t, rfValidateWindow("selfcheck-r1-c1-p4-w2", "selfcheck", 1, 1, 4, "on", 2, 211004))
		require.NoError(t, rfValidateWindow("p1-r1-c1-p16-w1", "p1", 1, 1, 16, "p1", 1, 111016))
		require.NoError(t, rfValidateWindow("p1-r5-c1-p16-w2", "p1", 5, 1, 16, "off", 1, 151016))
		for _, bad := range [][]any{
			{"main-r2-c1-p32-w3", "main", 2, 1, 32, "off", 3, int64(21032)}, // arm against position
			{"main-r2-c1-p32-w3", "main", 2, 1, 32, "p1", 3, int64(21032)},  // p1 arm in main
			{"p1-r1-c1-p16-w1", "p1", 1, 1, 16, "on", 1, int64(111016)},     // on arm in p1
			{"main-r2-c1-p32-w3", "main", 2, 1, 32, "on", 3, int64(21033)},  // seed
			{"main-r2-c1-p32-w3", "main", 2, 2, 32, "on", 3, int64(22032)},  // id against cpus
			{"main-r0-c1-p32-w3", "main", 0, 1, 32, "on", 3, int64(1032)},   // round 0
			{"main-r2-c1-p32-w4", "main", 2, 1, 32, "on", 4, int64(21032)},  // window 4
			{"main-r2-c3-p32-w3", "main", 2, 3, 32, "on", 3, int64(23032)},  // 3 CPUs
		} {
			err := rfValidateWindow(bad[0].(string), bad[1].(string), bad[2].(int), bad[3].(int), bad[4].(int),
				bad[5].(string), bad[6].(int), bad[7].(int64))
			require.Error(t, err, "%v", bad)
		}
	})

	t.Run("endpoints and klog", func(t *testing.T) {
		require.Equal(t, "models:\n- name: \"org/m-1\"\n  endpoints:\n  - \"127.0.0.1:18000\"\n  - \"127.0.0.1:18001\"\n",
			rfEndpointsYAML("org/m-1", 18000, 2))
		require.Equal(t, rfKlogTmpfs, rfKlogArrangement(true, 0x01021994))
		require.Equal(t, rfKlogUnknown, rfKlogArrangement(false, 0x01021994))
		require.Equal(t, rfKlogUnknown, rfKlogArrangement(true, 0xEF53)) // ext4
	})

	t.Run("port sums and ages", func(t *testing.T) {
		s, err := rfPortSum([]int64{1, 2, 3, 100}, []int64{4, 2, 5, 900}, 3)
		require.NoError(t, err)
		require.Equal(t, int64(3+0+2), s, "only the window's ports")
		_, err = rfPortSum([]int64{1}, []int64{1, 2}, 2)
		require.Error(t, err)

		lo, med, hi := rfAgeSpread([]float64{30, 10, 20, 40})
		require.Equal(t, [3]float64{10, 20, 40}, [3]float64{lo, med, hi})
		lo, med, hi = rfAgeSpread(nil)
		require.Equal(t, [3]float64{-1, -1, -1}, [3]float64{lo, med, hi})
	})

	t.Run("timeline", func(t *testing.T) {
		s := float64(time.Second)
		for _, c := range []struct {
			countS                      int
			guardA, guardB, stop, drain float64
		}{{40, 7.05, 47.25, 47.4, 52.4}, {5, 7.05, 12.25, 12.4, 17.4}} {
			tl := rfTimeline(c.countS)
			require.Equal(t, int64(4.9*s), tl.k2)
			require.Equal(t, int64(7.0*s), tl.spinStart)
			require.Equal(t, int64(c.guardA*s), tl.guardA)
			require.Equal(t, int64(7.2*s), tl.countStart)
			require.Equal(t, int64(math.Round(c.guardB*s)), tl.guardB)
			require.Equal(t, int64(math.Round(c.stop*s)), tl.spinStop)
			require.Equal(t, int64(math.Round(c.drain*s)), tl.deadline)
		}
	})

	t.Run("spinner duty", func(t *testing.T) {
		// 5 ms in every 50 ms over 1 s: 20 bursts, 100 ms of spinning, each
		// burst timed from its wake-up however late that is.
		ms := int64(time.Millisecond)
		start := rfNow() + 10*ms
		u0, s0 := rfCPU(t)
		spin := rfSpinner(start, start+1000*ms, 50*ms, 5*ms)
		elapsed := rfNow() - start
		u1, s1 := rfCPU(t)
		require.Equal(t, 20, spin.bursts)
		require.GreaterOrEqual(t, spin.spunNs, 20*5*ms, "every burst spins 5 ms from its wake-up")
		require.Less(t, spin.spunNs, 20*50*ms)
		require.GreaterOrEqual(t, spin.lateMaxNs, int64(0))
		require.GreaterOrEqual(t, elapsed, 955*ms, "the last burst starts at 950 ms and lasts 5 ms")
		cpu := (u1 - u0 + s1 - s0) * 1e3 // ms
		// The spin is on the CPU unless the thread is descheduled; half of it
		// is a loose floor against that.
		require.Greater(t, cpu, 50.0, "about 100 ms of spinning")
		require.Less(t, cpu, 250.0, "about 100 ms of spinning")
	})

	t.Run("harness heap bytes", func(t *testing.T) {
		stamp := int64(reflect.TypeOf(rfStamp{}).Size())
		require.Equal(t, int64(40), stamp)
		require.Equal(t, int64(rfWriterBufSize+5+10*40+11*4), rfHarnessHeapBytes([]string{"ab", "cde"}, 10))
	})

	t.Run("result fields", func(t *testing.T) {
		typ := reflect.TypeOf(rfRouteResult{})
		var tags []string
		for i := 0; i < typ.NumField(); i++ {
			tags = append(tags, typ.Field(i).Tag.Get("json"))
		}
		require.Equal(t, rfResultFields, tags)
	})
}
