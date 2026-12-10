// The sender of M3 (docs/design.md, section 5.18, S3-E (b)). It is not part
// of AIBrix: bench/scrape/run-route-loop.sh copies it into an exported tree of
// the AIBrix commit, at rf-route-sender/, and builds it there.
//
// It plays the proxy's part for one window of TestRFRouteLoop: an open-loop
// Poisson stream of routing decisions (rate R) and no-op messages (rate R/2)
// over one loopback TCP connection, sent at their scheduled times and never
// waiting for replies. A reader goroutine stamps every reply. The judged
// latency is t_ack - t_send, both on this process's clock.
//
// The runner starts it on CPU 0 with GOGC=off and GOMAXPROCS=2, then raises
// every thread to SCHED_FIFO 50 (`chrt -f -a -p 50`). The send loop blocks in
// clock_nanosleep holding one P; the other P's thread blocks in epoll_wait, so
// a reply wakes the reader at once.
//
// Usage:
//
//	route-sender -listen ADDR -window ID -seed N -rate R -count-s C -out FILE
//
// Output on stdout after the drain: one "RF_SENDER <json>" line (senderResult)
// and one "RF_SENDER_CHECKS ..." line; the stamps of the counted messages go
// to FILE. Exit 0 whenever the window ran (its outcomes are in the lines), 1
// on a set-up failure, 2 on a usage error.
package main

import (
	"bufio"
	"encoding/binary"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"math"
	"math/rand"
	"net"
	"os"
	"regexp"
	"runtime/debug"
	"slices"
	"sort"
	"strconv"
	"strings"
	"sync/atomic"
	"time"

	"golang.org/x/sys/unix"
)

// The wire format (one loopback TCP connection, little-endian).
const (
	msgSize   = 32 // sender -> test
	replySize = 48 // test -> sender

	kindHello    = 0
	kindDecision = 1
	kindNoop     = 2
	kindEnd      = 3

	helloReplyID = ^uint64(0) // the id of the hello reply

	statusNoReply = 255 // in the stamp file, for a message without a reply
)

// The window's timeline, in ns from t0 (5.18 "A window"); C is -count-s.
const (
	countStartNs   = 7_200_000_000 // counting covers [t0+7.2 s, t0+7.2+C s)
	scheduleTailNs = 200_000_000   // nothing is scheduled from t0+7.2+C+0.2 s
	drainNs        = 5_200_000_000 // replies are awaited until t0+7.2+C+5.2 s
)

// K12's overload rule and threshold (5.18 Checks).
const (
	overloadOutstanding = 5000
	overloadAgeNs       = 5_000_000_000
	lagP999LimitNs      = 200_000
)

// The schedule: one merged Poisson process at 1.5 R, two thirds decisions.
const (
	promptCount   = 4096
	decisionShare = 2.0 / 3
)

var windowRE = regexp.MustCompile(`^(main|p1|selfcheck)-r[1-9]-c[12]-p[0-9]+-w[123](-rerun)?$`)

// --- the clock ---------------------------------------------------------------

// The clock shared with the test (code design I5): one CLOCK_MONOTONIC pair
// around time.Now, then Go's monotonic clock with that offset, so a stamp is
// CLOCK_MONOTONIC in absolute ns without a syscall per stamp. The offset error
// is at most rfPairGapNs/2.
var (
	rfBaseAbs   int64
	rfBaseGo    time.Time
	rfPairGapNs int64
)

func monoNs() (int64, error) {
	var ts unix.Timespec
	if err := unix.ClockGettime(unix.CLOCK_MONOTONIC, &ts); err != nil {
		return 0, err
	}
	return ts.Nano(), nil
}

// rfClockInit keeps the tightest of 16 pairs.
func rfClockInit() error {
	best := int64(math.MaxInt64)
	for i := 0; i < 16; i++ {
		a, err := monoNs()
		if err != nil {
			return err
		}
		g := time.Now()
		b, err := monoNs()
		if err != nil {
			return err
		}
		if b-a < best {
			best = b - a
			rfBaseAbs, rfBaseGo = a+(b-a)/2, g
		}
	}
	rfPairGapNs = best
	return nil
}

func rfNow() int64 { return rfBaseAbs + int64(time.Since(rfBaseGo)) }

// --- the schedule ------------------------------------------------------------

// schedule holds the messages in id order; ids are dense, 0 ... n-1.
type schedule struct {
	at     []int64  // t_sched relative to t0, ns, ascending
	kind   []uint8  // kindDecision or kindNoop
	prompt []uint16 // a decision's prompt index, 0-4095; 0 for a no-op
}

func scheduleEndNs(countS int) int64 {
	return countStartNs + int64(countS)*1_000_000_000 + scheduleTailNs
}

// makeSchedule draws the schedule from one math/rand source seeded with seed:
// per arrival an exponential gap at 1.5*rate a second, then whether it is a
// decision, then a decision's prompt. Two passes over the same draws: the
// first counts, so the slices are sized exactly before the second fills them.
func makeSchedule(seed int64, rate int, endNs int64) schedule {
	n := walkSchedule(seed, rate, endNs, nil)
	s := schedule{at: make([]int64, n), kind: make([]uint8, n), prompt: make([]uint16, n)}
	walkSchedule(seed, rate, endNs, &s)
	return s
}

func walkSchedule(seed int64, rate int, endNs int64, s *schedule) int {
	rng := rand.New(rand.NewSource(seed))
	perS := 1.5 * float64(rate)
	n, t := 0, int64(0)
	for {
		t += int64(rng.ExpFloat64() / perS * 1e9)
		if t >= endNs {
			return n
		}
		kind, prompt := uint8(kindNoop), uint16(0)
		if rng.Float64() < decisionShare {
			kind, prompt = kindDecision, uint16(rng.Intn(promptCount))
		}
		if s != nil {
			s.at[n], s.kind[n], s.prompt[n] = t, kind, prompt
		}
		n++
	}
}

// --- frames ------------------------------------------------------------------

// putMsg encodes a 32-byte message: kind, 3 zero bytes, u32 prompt, u64 id,
// i64 t_sched, i64 t_send.
func putMsg(b *[msgSize]byte, kind uint8, prompt uint32, id uint64, tSched, tSend int64) {
	b[0], b[1], b[2], b[3] = kind, 0, 0, 0
	binary.LittleEndian.PutUint32(b[4:8], prompt)
	binary.LittleEndian.PutUint64(b[8:16], id)
	binary.LittleEndian.PutUint64(b[16:24], uint64(tSched))
	binary.LittleEndian.PutUint64(b[24:32], uint64(tSend))
}

// reply is a decoded 48-byte reply: u64 id, i64 t_recv, t_start, t_end,
// routing delay, u8 status, 7 zero bytes. The hello reply carries t0 (mono),
// t0 (wall) and the test's clock gap in t_recv, t_start and t_end.
type reply struct {
	id                         uint64
	tRecv, tStart, tEnd, delay int64
	status                     uint8
}

func getReply(b []byte) reply {
	_ = b[replySize-1]
	return reply{
		id:     binary.LittleEndian.Uint64(b[0:8]),
		tRecv:  int64(binary.LittleEndian.Uint64(b[8:16])),
		tStart: int64(binary.LittleEndian.Uint64(b[16:24])),
		tEnd:   int64(binary.LittleEndian.Uint64(b[24:32])),
		delay:  int64(binary.LittleEndian.Uint64(b[32:40])),
		status: b[40],
	}
}

// --- the sender's state ------------------------------------------------------

// record is one message's stamps, absolute ns. Pointer-free; one pre-sized
// slice. tAck is 0 until the reply is read and is written and read atomically
// (the reader writes it, the send loop reads it for the overload rule); the
// other reply fields are read only after the reader has stopped.
type record struct {
	tAck                       int64
	tSend                      int64 // written by the send loop only
	tRecv, tStart, tEnd, delay int64
	status                     uint8
}

type sender struct {
	sched schedule
	rec   []record
	acked atomic.Int64

	badReplies int64 // the reader's; read after it has stopped

	// The send loop's.
	sent            int
	oldest          int // the oldest message that may be unacknowledged
	overloadReason  string
	maxOutstanding  int64
	maxUnackedAgeNs int64
	sendErr         error
}

func newSender(s schedule) *sender {
	return &sender{sched: s, rec: make([]record, len(s.at))}
}

// ackFrames decodes every complete reply in buf, all stamped with tAck, the
// time of the one read that completed them, and returns the bytes used. An id
// out of range or already acknowledged counts as a bad reply. No syscall, no
// allocation.
func (s *sender) ackFrames(buf []byte, tAck int64) int {
	used := 0
	for len(buf)-used >= replySize {
		r := getReply(buf[used : used+replySize])
		used += replySize
		if r.id >= uint64(len(s.rec)) || atomic.LoadInt64(&s.rec[r.id].tAck) != 0 {
			s.badReplies++
			continue
		}
		rc := &s.rec[r.id]
		rc.tRecv, rc.tStart, rc.tEnd, rc.delay, rc.status = r.tRecv, r.tStart, r.tEnd, r.delay, r.status
		atomic.StoreInt64(&rc.tAck, tAck)
		s.acked.Add(1)
	}
	return used
}

// readLoop is the reply reader: one rfNow per Read, shared by every frame that
// read completes; leftover bytes move to the front. It returns when the
// connection is closed or fails.
func (s *sender) readLoop(r io.Reader) {
	buf := make([]byte, 65536)
	have := 0
	for {
		k, err := r.Read(buf[have:])
		if k > 0 {
			tAck := rfNow()
			have += k
			used := s.ackFrames(buf[:have], tAck)
			have = copy(buf, buf[used:have])
		}
		if err != nil {
			return
		}
	}
}

// checkOverload applies K12's overload rule before a send: more than 5,000
// messages unacknowledged, or the oldest unacknowledged one sent more than
// 5 s before now. It keeps the largest values seen.
func (s *sender) checkOverload(now int64) bool {
	out := int64(s.sent) - s.acked.Load()
	if out > s.maxOutstanding {
		s.maxOutstanding = out
	}
	for s.oldest < s.sent && atomic.LoadInt64(&s.rec[s.oldest].tAck) != 0 {
		s.oldest++
	}
	var age int64
	if s.oldest < s.sent {
		age = now - s.rec[s.oldest].tSend
		if age > s.maxUnackedAgeNs {
			s.maxUnackedAgeNs = age
		}
	}
	switch {
	case out > overloadOutstanding:
		s.overloadReason = "outstanding"
	case age > overloadAgeNs:
		s.overloadReason = "age"
	default:
		return false
	}
	return true
}

// send runs the window on conn after the hello: every message at t0 + its
// t_sched (absolute CLOCK_MONOTONIC sleep), then END, then waits until every
// sent message is acknowledged or drainEnd, then closes conn. On overload it
// stops sending and goes on to END. A write error stops the window.
// readerDone is closed when readLoop has returned.
func (s *sender) send(conn net.Conn, t0, drainEnd int64, readerDone <-chan struct{}) {
	var b [msgSize]byte
	for i := range s.rec {
		if s.checkOverload(rfNow()) {
			break
		}
		target := t0 + s.sched.at[i]
		// rfNow carries the pair's offset error, so one sleep to target in raw
		// CLOCK_MONOTONIC can end a few ns before rfNow reaches target.
		for rfNow() < target {
			sleepUntil(target)
		}
		tSend := rfNow()
		putMsg(&b, s.sched.kind[i], uint32(s.sched.prompt[i]), uint64(i), target, tSend)
		s.rec[i].tSend = tSend
		if _, err := conn.Write(b[:]); err != nil {
			s.sendErr = err
			break
		}
		s.sent = i + 1
	}
	if s.sendErr == nil {
		putMsg(&b, kindEnd, 0, uint64(s.sent), 0, rfNow())
		if _, err := conn.Write(b[:]); err != nil {
			s.sendErr = err
		}
	}
	// The wait ends early if the reader has stopped (the test closed the
	// connection).
	for s.acked.Load() < int64(s.sent) && rfNow() < drainEnd {
		select {
		case <-readerDone:
			_ = conn.Close()
			return
		default:
		}
		time.Sleep(time.Millisecond)
	}
	_ = conn.Close()
}

// --- the result --------------------------------------------------------------

// senderResult is the RF_SENDER line; field order and names are fixed by the
// code design (I9) and checked by tests/test_routeloop.py.
type senderResult struct {
	Window           string `json:"window"`
	Seed             int64  `json:"seed"`
	Rate             int    `json:"rate"`
	CountS           int    `json:"count_s"`
	N                int    `json:"n"`
	NDecisions       int    `json:"n_decisions"`
	NNoops           int    `json:"n_noops"`
	ClockPairGapNs   int64  `json:"clock_pair_gap_ns"`
	Sent             int    `json:"sent"`
	Acked            int64  `json:"acked"`
	Lost             int64  `json:"lost"`
	BadReplies       int64  `json:"bad_replies"`
	Negative         int64  `json:"negative"`
	StatusErrors     int64  `json:"status_errors"`
	Overload         bool   `json:"overload"`
	OverloadReason   string `json:"overload_reason"`
	MaxOutstanding   int64  `json:"max_outstanding"`
	MaxUnackedAgeNs  int64  `json:"max_unacked_age_ns"`
	CountedDecisions int    `json:"counted_decisions"`
	CountedNoops     int    `json:"counted_noops"`
	LagP50Ns         int64  `json:"lag_p50_ns"`
	LagP99Ns         int64  `json:"lag_p99_ns"`
	LagP999Ns        int64  `json:"lag_p999_ns"`
	LagMaxNs         int64  `json:"lag_max_ns"`
	DecP50Ns         int64  `json:"dec_p50_ns"`
	DecP99Ns         int64  `json:"dec_p99_ns"`
	DecMaxNs         int64  `json:"dec_max_ns"`
	MaxSendGapNs     int64  `json:"max_send_gap_ns"`
	K11              string `json:"k11"`
	K12              string `json:"k12"`
}

// nearestRank is the nearest-rank percentile num/den of sorted values,
// k = ceil(num*n/den); -1 when there are none.
func nearestRank(sorted []int64, num, den int) int64 {
	n := len(sorted)
	if n == 0 {
		return -1
	}
	k := (num*n + den - 1) / den
	if k < 1 {
		k = 1
	}
	return sorted[k-1]
}

// counted returns the id range [lo, hi) of the counted messages that were
// sent: t_sched in [7.2 s, 7.2+C s) from t0. The schedule is sorted, so the
// range is contiguous.
func (s *sender) counted(countS int) (int, int) {
	at := s.sched.at[:s.sent]
	lo := sort.Search(len(at), func(i int) bool { return at[i] >= countStartNs })
	hi := sort.Search(len(at), func(i int) bool { return at[i] >= countStartNs+int64(countS)*1_000_000_000 })
	return lo, hi
}

func checkText(reasons []string) string {
	if len(reasons) == 0 {
		return "ok"
	}
	return "void: " + strings.Join(reasons, ", ")
}

// result evaluates the window after the reader has stopped. The integrity
// counts (lost, bad replies, negative differences, status errors) cover every
// sent message; lag, decision latency and send gaps cover the counted ones.
func (s *sender) result(window string, seed int64, rate, countS int, t0 int64) senderResult {
	r := senderResult{
		Window: window, Seed: seed, Rate: rate, CountS: countS, N: len(s.rec),
		ClockPairGapNs: rfPairGapNs, Sent: s.sent, BadReplies: s.badReplies,
		Overload: s.overloadReason != "", OverloadReason: s.overloadReason,
		MaxOutstanding: s.maxOutstanding, MaxUnackedAgeNs: s.maxUnackedAgeNs,
	}
	for _, k := range s.sched.kind {
		if k == kindDecision {
			r.NDecisions++
		} else {
			r.NNoops++
		}
	}
	for i := 0; i < s.sent; i++ {
		rc := &s.rec[i]
		neg := rc.tSend < t0+s.sched.at[i]
		if rc.tAck != 0 {
			r.Acked++
			if rc.status != 0 {
				r.StatusErrors++
			}
			neg = neg || rc.tRecv < rc.tSend || rc.tStart < rc.tRecv || rc.tEnd < rc.tStart || rc.tAck < rc.tEnd
		}
		if neg {
			r.Negative++
		}
	}
	r.Lost = int64(s.sent) - r.Acked
	// A reply to an id that was never sent is a bad reply too; ackFrames
	// cannot tell, since sent is the send loop's.
	for i := s.sent; i < len(s.rec); i++ {
		if s.rec[i].tAck != 0 {
			r.BadReplies++
		}
	}

	lo, hi := s.counted(countS)
	lags := make([]int64, 0, hi-lo)
	decs := make([]int64, 0, hi-lo)
	for i := lo; i < hi; i++ {
		rc := &s.rec[i]
		lags = append(lags, rc.tSend-(t0+s.sched.at[i]))
		if i > lo && rc.tSend-s.rec[i-1].tSend > r.MaxSendGapNs {
			r.MaxSendGapNs = rc.tSend - s.rec[i-1].tSend
		}
		if s.sched.kind[i] != kindDecision {
			r.CountedNoops++
			continue
		}
		r.CountedDecisions++
		if rc.tAck != 0 {
			decs = append(decs, rc.tAck-rc.tSend)
		}
	}
	slices.Sort(lags)
	slices.Sort(decs)
	r.LagP50Ns, r.LagP99Ns, r.LagP999Ns = nearestRank(lags, 50, 100), nearestRank(lags, 99, 100), nearestRank(lags, 999, 1000)
	r.LagMaxNs = nearestRank(lags, 1, 1)
	r.DecP50Ns, r.DecP99Ns, r.DecMaxNs = nearestRank(decs, 50, 100), nearestRank(decs, 99, 100), nearestRank(decs, 1, 1)

	var k11, k12 []string
	if r.Lost > 0 {
		k11 = append(k11, fmt.Sprintf("lost %d", r.Lost))
	}
	if r.BadReplies > 0 {
		k11 = append(k11, fmt.Sprintf("bad replies %d", r.BadReplies))
	}
	if r.Negative > 0 {
		k11 = append(k11, fmt.Sprintf("negative %d", r.Negative))
	}
	if r.StatusErrors > 0 {
		k11 = append(k11, fmt.Sprintf("status errors %d", r.StatusErrors))
	}
	if s.sendErr != nil {
		k11 = append(k11, "send failed")
	}
	if r.Overload {
		k12 = append(k12, "overload "+r.OverloadReason)
	}
	if r.LagP999Ns > lagP999LimitNs {
		k12 = append(k12, fmt.Sprintf("lag p99.9 %d ns over %d", r.LagP999Ns, lagP999LimitNs))
	}
	r.K11, r.K12 = checkText(k11), checkText(k12)
	return r
}

func checksLine(r senderResult) string {
	short := func(v string) string {
		if v == "ok" {
			return "ok"
		}
		return "void"
	}
	return fmt.Sprintf("RF_SENDER_CHECKS k11=%s k12=%s lag_p99_ns=%d dec_p99_ns=%d",
		short(r.K11), short(r.K12), r.LagP99Ns, r.DecP99Ns)
}

// stampHeader is the stamp file's first line (I9).
const stampHeader = "id,kind,prompt,status,t_sched,t_send,t_recv,t_start,t_end,t_ack,delay\n"

// writeStamps writes one row per counted message that was sent, in id order,
// times in ns relative to t0; a message without a reply has status 255 and -1
// in t_recv, t_start, t_end, t_ack and delay.
func (s *sender) writeStamps(w io.Writer, t0 int64, countS int) error {
	bw := bufio.NewWriterSize(w, 1<<16)
	if _, err := bw.WriteString(stampHeader); err != nil {
		return err
	}
	lo, hi := s.counted(countS)
	line := make([]byte, 0, 256)
	for i := lo; i < hi; i++ {
		rc := &s.rec[i]
		status, tRecv, tStart, tEnd, tAck, delay := int64(statusNoReply), int64(-1), int64(-1), int64(-1), int64(-1), int64(-1)
		if rc.tAck != 0 {
			status, tRecv, tStart, tEnd, tAck, delay = int64(rc.status), rc.tRecv-t0, rc.tStart-t0, rc.tEnd-t0, rc.tAck-t0, rc.delay
		}
		line = strconv.AppendInt(line[:0], int64(i), 10)
		for _, v := range [...]int64{int64(s.sched.kind[i]), int64(s.sched.prompt[i]), status,
			s.sched.at[i], rc.tSend - t0, tRecv, tStart, tEnd, tAck, delay} {
			line = append(line, ',')
			line = strconv.AppendInt(line, v, 10)
		}
		line = append(line, '\n')
		if _, err := bw.Write(line); err != nil {
			return err
		}
	}
	return bw.Flush()
}

// --- main --------------------------------------------------------------------

type config struct {
	listen, window, out string
	seed                int64
	rate, countS        int
}

func parseFlags(args []string) (config, error) {
	var c config
	fs := flag.NewFlagSet("route-sender", flag.ContinueOnError)
	fs.StringVar(&c.listen, "listen", "", "the test's address, host:port (required)")
	fs.StringVar(&c.window, "window", "", "the window id (required)")
	fs.Int64Var(&c.seed, "seed", -1, "the schedule's seed (required, at least 0)")
	fs.IntVar(&c.rate, "rate", 0, "decisions a second, R; no-ops come at R/2 (required, at least 1)")
	fs.IntVar(&c.countS, "count-s", 0, "the counting interval in seconds, C (required, at least 1)")
	fs.StringVar(&c.out, "out", "", "the stamp file (required)")
	if err := fs.Parse(args); err != nil {
		return c, err
	}
	switch {
	case fs.NArg() != 0:
		return c, errors.New("unexpected arguments")
	case c.listen == "" || c.out == "":
		return c, errors.New("-listen and -out are required")
	case !windowRE.MatchString(c.window):
		return c, fmt.Errorf("-window %q is not a window id", c.window)
	case c.seed < 0 || c.rate < 1 || c.countS < 1:
		return c, errors.New("-seed (at least 0), -rate and -count-s (at least 1) are required")
	}
	return c, nil
}

// fail reports a set-up failure and exits 1. Messages name no file path.
func fail(format string, args ...any) {
	fmt.Fprintf(os.Stderr, "route sender: "+format+"\n", args...)
	os.Exit(1)
}

func main() {
	cfg, err := parseFlags(os.Args[1:])
	if err != nil {
		fmt.Fprintf(os.Stderr, "route sender: %v\n", err)
		os.Exit(2)
	}
	// GOGC=off in the environment makes the GC percent -1 from the start.
	if prev := debug.SetGCPercent(-1); prev != -1 {
		fail("GOGC is not off (GC percent was %d)", prev)
	}
	if err := rfClockInit(); err != nil {
		fail("clock_gettime: %v", err)
	}
	s := newSender(makeSchedule(cfg.seed, cfg.rate, scheduleEndNs(cfg.countS)))

	// The runner raises every thread to SCHED_FIFO 50 after the start.
	for deadline := time.Now().Add(10 * time.Second); ; time.Sleep(10 * time.Millisecond) {
		ok, err := schedFIFO50()
		if err != nil {
			fail("sched_getattr: %v", err)
		}
		if ok {
			break
		}
		if time.Now().After(deadline) {
			fail("not SCHED_FIFO 50 within 10 s")
		}
	}

	var conn net.Conn
	for deadline := time.Now().Add(30 * time.Second); ; time.Sleep(50 * time.Millisecond) {
		if conn, err = net.Dial("tcp", cfg.listen); err == nil {
			break
		}
		if time.Now().After(deadline) {
			fail("no connection within 30 s: %v", err)
		}
	}
	// Go's TCP connections have TCP_NODELAY set by default.

	var hello [msgSize]byte
	putMsg(&hello, kindHello, 0, uint64(len(s.rec)), cfg.seed, 0)
	if _, err := conn.Write(hello[:]); err != nil {
		fail("hello not sent: %v", err)
	}
	var hb [replySize]byte
	if _, err := io.ReadFull(conn, hb[:]); err != nil {
		fail("no hello reply: %v", err)
	}
	hr := getReply(hb[:])
	if hr.id != helloReplyID || hr.tRecv <= 0 {
		fail("bad hello reply")
	}
	t0 := hr.tRecv

	readerDone := make(chan struct{})
	go func() {
		s.readLoop(conn)
		close(readerDone)
	}()
	s.send(conn, t0, t0+countStartNs+int64(cfg.countS)*1_000_000_000+drainNs, readerDone)
	<-readerDone

	res := s.result(cfg.window, cfg.seed, cfg.rate, cfg.countS, t0)
	line, err := json.Marshal(res)
	if err != nil {
		fail("result: %v", err)
	}
	fmt.Printf("RF_SENDER %s\n%s\n", line, checksLine(res))

	f, err := os.Create(cfg.out)
	if err != nil {
		fail("cannot create the stamp file: %v", err)
	}
	if err := s.writeStamps(f, t0, cfg.countS); err != nil {
		fail("cannot write the stamp file: %v", err)
	}
	if err := f.Close(); err != nil {
		fail("cannot close the stamp file: %v", err)
	}
}
