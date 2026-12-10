// Unit tests of the sender. The runner runs them in the export before any
// measurement (bench/scrape/run-route-loop.sh); they also run on macOS, where
// clock_other.go stands in for the absolute sleep.
package main

import (
	"bytes"
	"encoding/binary"
	"encoding/json"
	"io"
	"math"
	"net"
	"reflect"
	"strconv"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

// putReply and getMsg are the test's side of the wire format (I6).
func putReply(b []byte, id uint64, tRecv, tStart, tEnd, delay int64, status uint8) {
	binary.LittleEndian.PutUint64(b[0:8], id)
	binary.LittleEndian.PutUint64(b[8:16], uint64(tRecv))
	binary.LittleEndian.PutUint64(b[16:24], uint64(tStart))
	binary.LittleEndian.PutUint64(b[24:32], uint64(tEnd))
	binary.LittleEndian.PutUint64(b[32:40], uint64(delay))
	b[40] = status
	for i := 41; i < replySize; i++ {
		b[i] = 0
	}
}

type msg struct {
	kind          uint8
	prompt        uint32
	id            uint64
	tSched, tSend int64
}

func getMsg(b []byte) msg {
	return msg{
		kind:   b[0],
		prompt: binary.LittleEndian.Uint32(b[4:8]),
		id:     binary.LittleEndian.Uint64(b[8:16]),
		tSched: int64(binary.LittleEndian.Uint64(b[16:24])),
		tSend:  int64(binary.LittleEndian.Uint64(b[24:32])),
	}
}

func initClock(t *testing.T) {
	t.Helper()
	if err := rfClockInit(); err != nil {
		t.Fatal(err)
	}
}

func TestClock(t *testing.T) {
	initClock(t)
	if rfPairGapNs < 0 {
		t.Fatalf("clock pair gap %d < 0", rfPairGapNs)
	}
	prev := rfNow()
	for i := 0; i < 100000; i++ {
		now := rfNow()
		if now < prev {
			t.Fatalf("rfNow went back by %d ns", prev-now)
		}
		prev = now
	}
	// rfNow is CLOCK_MONOTONIC within the pair's offset (and scheduling noise).
	m, err := monoNs()
	if err != nil {
		t.Fatal(err)
	}
	if d := rfNow() - m; d < -int64(time.Millisecond) || d > int64(time.Millisecond) {
		t.Fatalf("rfNow differs from CLOCK_MONOTONIC by %d ns", d)
	}
}

// Same seed, same schedule; the first values are pinned, so a change in the
// order of the draws shows. Seed 211004 is the self-check's (4 pods, C = 5).
func TestSchedule(t *testing.T) {
	end := scheduleEndNs(5)
	if end != 12_400_000_000 {
		t.Fatalf("schedule end %d, want 12.4 s", end)
	}
	a, b := makeSchedule(211004, 64, end), makeSchedule(211004, 64, end)
	if !reflect.DeepEqual(a, b) {
		t.Fatal("the same seed gave two schedules")
	}
	if c := makeSchedule(211005, 64, end); reflect.DeepEqual(a.at, c.at) {
		t.Fatal("two seeds gave the same times")
	}
	if len(a.at) != 1181 {
		t.Fatalf("n = %d, want 1181", len(a.at))
	}
	wantAt := []int64{5562261, 32406451, 33657872, 79154557}
	wantKind := []uint8{1, 2, 1, 1}
	wantPrompt := []uint16{1835, 0, 2541, 1852}
	if !reflect.DeepEqual(a.at[:4], wantAt) || !reflect.DeepEqual(a.kind[:4], wantKind) || !reflect.DeepEqual(a.prompt[:4], wantPrompt) {
		t.Fatalf("first values %v %v %v", a.at[:4], a.kind[:4], a.prompt[:4])
	}
	if len(a.at) != len(a.kind) || len(a.at) != len(a.prompt) || cap(a.at) != len(a.at) {
		t.Fatal("slices not sized to n")
	}
	for i := range a.at {
		if a.at[i] < 0 || a.at[i] >= end || (i > 0 && a.at[i] < a.at[i-1]) {
			t.Fatalf("time %d at %d out of order or range", a.at[i], i)
		}
		switch a.kind[i] {
		case kindDecision:
			if a.prompt[i] >= promptCount {
				t.Fatalf("prompt %d at %d", a.prompt[i], i)
			}
		case kindNoop:
			if a.prompt[i] != 0 {
				t.Fatalf("no-op %d has prompt %d", i, a.prompt[i])
			}
		default:
			t.Fatalf("kind %d at %d", a.kind[i], i)
		}
	}
}

// Rate within 5 % and the decision share within 1 % over about 10^5 arrivals;
// every prompt drawn.
func TestScheduleRateAndShare(t *testing.T) {
	rate := 1000
	end := int64(1e14 / (1.5 * float64(rate))) // ns; 10^5 arrivals expected at 1.5*rate a second
	s := makeSchedule(7, rate, end)
	n := len(s.at)
	if math.Abs(float64(n)/1e5-1) > 0.05 {
		t.Fatalf("%d arrivals, want 10^5 within 5 %%", n)
	}
	dec := 0
	seen := map[uint16]bool{}
	for i, k := range s.kind {
		if k == kindDecision {
			dec++
			seen[s.prompt[i]] = true
		}
	}
	if share := float64(dec) / float64(n); math.Abs(share/decisionShare-1) > 0.01 {
		t.Fatalf("decision share %.4f, want 2/3 within 1 %%", share)
	}
	if len(seen) != promptCount {
		t.Fatalf("%d distinct prompts, want %d", len(seen), promptCount)
	}
}

// The message's and the reply's byte offsets (I6).
func TestFrames(t *testing.T) {
	var b [msgSize]byte
	for i := range b {
		b[i] = 0xAA // putMsg must clear the zero bytes
	}
	putMsg(&b, kindDecision, 4095, 123456789, -5, 1<<62)
	want := make([]byte, msgSize)
	want[0] = 1
	binary.LittleEndian.PutUint32(want[4:], 4095)
	binary.LittleEndian.PutUint64(want[8:], 123456789)
	binary.LittleEndian.PutUint64(want[16:], uint64(1<<64-5))
	binary.LittleEndian.PutUint64(want[24:], 1<<62)
	if !bytes.Equal(b[:], want) {
		t.Fatalf("message bytes\n got %x\nwant %x", b, want)
	}
	if m := getMsg(b[:]); m != (msg{1, 4095, 123456789, -5, 1 << 62}) {
		t.Fatalf("round trip %+v", m)
	}

	r := make([]byte, replySize)
	putReply(r, helloReplyID, 11, 22, 33, 44, 2)
	if r[40] != 2 || binary.LittleEndian.Uint64(r[0:]) != ^uint64(0) || binary.LittleEndian.Uint64(r[32:]) != 44 {
		t.Fatalf("reply bytes %x", r)
	}
	if got := getReply(r); got != (reply{helloReplyID, 11, 22, 33, 44, 2}) {
		t.Fatalf("reply round trip %+v", got)
	}
}

// chunkReader hands out its data in the given chunk sizes, sleeping before
// each chunk and recording rfNow just before returning it.
type chunkReader struct {
	data   []byte
	sizes  []int
	before []int64 // rfNow before each Read returned
}

func (c *chunkReader) Read(p []byte) (int, error) {
	if len(c.sizes) == 0 {
		return 0, io.EOF
	}
	time.Sleep(2 * time.Millisecond)
	k := copy(p, c.data[:c.sizes[0]])
	c.data, c.sizes = c.data[k:], c.sizes[1:]
	c.before = append(c.before, rfNow())
	return k, nil
}

// One t_ack per Read, shared by every frame that read completes; a frame
// split across reads takes the time of the read that completes it.
func TestReadLoopOneAckPerRead(t *testing.T) {
	initClock(t)
	s := newSender(schedule{at: make([]int64, 5), kind: make([]uint8, 5), prompt: make([]uint16, 5)})
	data := make([]byte, 5*replySize)
	for id := 0; id < 5; id++ {
		putReply(data[id*replySize:], uint64(id), 100+int64(id), 200, 300, 400, 0)
	}
	// Read 1 completes frame 0 and half of 1; read 2 completes frames 1-3;
	// read 3 has 10 bytes of frame 4; read 4 completes it.
	sizes := []int{replySize + 24, 24 + 2*replySize + 10, 10, replySize - 20}
	cr := &chunkReader{data: data, sizes: sizes}
	s.readLoop(cr)
	completedBy := []int{0, 1, 1, 1, 3}
	for id, k := range completedBy {
		got := s.rec[id].tAck
		if got < cr.before[k] || (k+1 < len(cr.before) && got >= cr.before[k+1]) {
			t.Fatalf("frame %d: t_ack %d not from read %d", id, got, k)
		}
	}
	if s.rec[1].tAck != s.rec[2].tAck || s.rec[2].tAck != s.rec[3].tAck {
		t.Fatal("frames of one read have different t_ack")
	}
	if s.acked.Load() != 5 || s.badReplies != 0 || s.rec[3].tRecv != 103 || s.rec[3].delay != 400 {
		t.Fatalf("acked %d, bad %d, rec[3] %+v", s.acked.Load(), s.badReplies, s.rec[3])
	}
}

// An unknown or repeated id is a bad reply and changes no record.
func TestAckFramesBadReplies(t *testing.T) {
	s := newSender(schedule{at: make([]int64, 2), kind: make([]uint8, 2), prompt: make([]uint16, 2)})
	buf := make([]byte, 4*replySize+7)
	putReply(buf[0:], 1, 5, 6, 7, 8, 0)
	putReply(buf[replySize:], 1, 9, 9, 9, 9, 1)   // repeated
	putReply(buf[2*replySize:], 2, 9, 9, 9, 9, 0) // out of range
	putReply(buf[3*replySize:], helloReplyID, 9, 9, 9, 9, 0)
	if used := s.ackFrames(buf, 42); used != 4*replySize {
		t.Fatalf("used %d bytes, want %d (the 7 leftover bytes stay)", used, 4*replySize)
	}
	if s.badReplies != 3 || s.acked.Load() != 1 || s.rec[1] != (record{tAck: 42, tRecv: 5, tStart: 6, tEnd: 7, delay: 8}) {
		t.Fatalf("bad %d, acked %d, rec[1] %+v", s.badReplies, s.acked.Load(), s.rec[1])
	}
}

// The per-message code allocates nothing: encode, rfNow, reply decode and
// record store, the ack, and the overload rule.
func TestZeroAllocs(t *testing.T) {
	initClock(t)
	const n = 64
	s := newSender(schedule{at: make([]int64, n), kind: make([]uint8, n), prompt: make([]uint16, n)})
	buf := make([]byte, n*replySize)
	for id := 0; id < n; id++ {
		putReply(buf[id*replySize:], uint64(id), 1, 2, 3, 4, 0)
	}
	var b [msgSize]byte
	var sink int64
	cases := map[string]func(){
		"encode": func() { putMsg(&b, kindDecision, 7, 9, rfNow(), rfNow()) },
		"rfNow":  func() { sink += rfNow() },
		"decode": func() { sink += getReply(buf).tEnd },
		"record and ack": func() {
			for i := range s.rec {
				atomic.StoreInt64(&s.rec[i].tAck, 0)
			}
			s.ackFrames(buf, rfNow())
		},
		"overload rule": func() {
			s.sent, s.oldest = n, 0
			s.checkOverload(rfNow())
		},
	}
	for name, f := range cases {
		if a := testing.AllocsPerRun(100, f); a != 0 {
			t.Errorf("%s: %.1f allocations per run, want 0", name, a)
		}
	}
	_ = sink
}

func TestOverload(t *testing.T) {
	newN := func(n int) *sender {
		return newSender(schedule{at: make([]int64, n), kind: make([]uint8, n), prompt: make([]uint16, n)})
	}
	// 5,000 outstanding is allowed, 5,001 is overload.
	s := newN(6000)
	s.sent = 5000
	for i := range s.rec[:5000] {
		s.rec[i].tSend = 1
	}
	if s.checkOverload(2) || s.maxOutstanding != 5000 {
		t.Fatalf("5000 outstanding: overload %q, max %d", s.overloadReason, s.maxOutstanding)
	}
	s.sent = 5001
	if !s.checkOverload(2) || s.overloadReason != "outstanding" {
		t.Fatalf("5001 outstanding: reason %q", s.overloadReason)
	}

	// The oldest unacknowledged message: exactly 5 s is allowed, more is not.
	s = newN(3)
	s.sent = 3
	s.rec[0] = record{tSend: 10, tAck: 20}
	s.rec[1] = record{tSend: 100}
	s.rec[2] = record{tSend: 200}
	if s.checkOverload(100+overloadAgeNs) || s.oldest != 1 || s.maxUnackedAgeNs != overloadAgeNs {
		t.Fatalf("age 5 s: reason %q, oldest %d, max age %d", s.overloadReason, s.oldest, s.maxUnackedAgeNs)
	}
	if !s.checkOverload(101+overloadAgeNs) || s.overloadReason != "age" {
		t.Fatalf("age 5 s + 1 ns: reason %q", s.overloadReason)
	}
	// All acknowledged: no age, no overload.
	s = newN(2)
	s.sent = 2
	s.rec[0].tAck, s.rec[1].tAck = 1, 1
	s.acked.Store(2)
	if s.checkOverload(1e18) || s.oldest != 2 {
		t.Fatal("all acknowledged, yet overload")
	}
}

func TestNearestRank(t *testing.T) {
	v := make([]int64, 1000)
	for i := range v {
		v[i] = int64(i + 1)
	}
	for _, c := range []struct {
		vals     []int64
		num, den int
		want     int64
	}{
		{v, 50, 100, 500}, {v, 99, 100, 990}, {v, 999, 1000, 999}, {v, 1, 1, 1000},
		{v[:1], 999, 1000, 1}, {v[:3], 50, 100, 2}, {v[:101], 99, 100, 100}, {v[:999], 999, 1000, 999},
		{nil, 50, 100, -1},
	} {
		if got := nearestRank(c.vals, c.num, c.den); got != c.want {
			t.Errorf("n %d, %d/%d: %d, want %d", len(c.vals), c.num, c.den, got, c.want)
		}
	}
}

// synthetic is a finished window of 6 messages, C = 1, t0 = 10^12: ids 1-3
// are counted (t_sched in [7.2 s, 8.2 s)); id 4 was sent but not counted,
// id 5 was not sent.
func synthetic() (*sender, int64) {
	const t0 = int64(1e12)
	s := newSender(schedule{
		at:     []int64{1e9, 7_200_000_000, 7_200_001_000, 7_500_000_000, 8_200_000_000, 8_300_000_000},
		kind:   []uint8{1, 1, 2, 1, 2, 1},
		prompt: []uint16{5, 4095, 0, 17, 0, 3},
	})
	s.sent = 5
	for i := 0; i < 5; i++ {
		ts := t0 + s.sched.at[i] + 1000*int64(i+1) // lag 1000(i+1)
		s.rec[i] = record{tSend: ts, tRecv: ts + 100, tStart: ts + 200, tEnd: ts + 300, delay: 50, tAck: ts + 400 + int64(i)}
		s.acked.Add(1)
	}
	return s, t0
}

// shift moves every stamp of a record by d ns.
func shift(rc *record, d int64) {
	rc.tSend += d
	rc.tRecv += d
	rc.tStart += d
	rc.tEnd += d
	rc.tAck += d
}

func TestResult(t *testing.T) {
	s, t0 := synthetic()
	r := s.result("main-r1-c1-p16-w2", 11016, 256, 1, t0)
	want := senderResult{
		Window: "main-r1-c1-p16-w2", Seed: 11016, Rate: 256, CountS: 1, N: 6, NDecisions: 4, NNoops: 2,
		ClockPairGapNs: rfPairGapNs, Sent: 5, Acked: 5, CountedDecisions: 2, CountedNoops: 1,
		LagP50Ns: 3000, LagP99Ns: 4000, LagP999Ns: 4000, LagMaxNs: 4000,
		DecP50Ns: 401, DecP99Ns: 403, DecMaxNs: 403,
		MaxSendGapNs: 7_500_004_000 - 7_200_004_000,
		K11:          "ok", K12: "ok",
	}
	if r != want {
		t.Fatalf("result\n got %+v\nwant %+v", r, want)
	}
	if got := checksLine(r); got != "RF_SENDER_CHECKS k11=ok k12=ok lag_p99_ns=4000 dec_p99_ns=403" {
		t.Fatalf("checks line %q", got)
	}
}

// Each K11 and K12 cause voids its check, and the line says void.
func TestResultChecks(t *testing.T) {
	for _, c := range []struct {
		name     string
		change   func(*sender)
		k11, k12 string
	}{
		{"lost", func(s *sender) { s.rec[2].tAck = 0; s.acked.Add(-1) }, "void: lost 1", "ok"},
		{"bad reply", func(s *sender) { s.badReplies = 2 }, "void: bad replies 2", "ok"},
		{"reply to an unsent id", func(s *sender) { s.rec[5].tAck = 1 }, "void: bad replies 1", "ok"},
		{"status", func(s *sender) { s.rec[4].status = 2 }, "void: status errors 1", "ok"},
		{"t_send before t_sched", func(s *sender) { s.rec[0].tSend = 1e12 + 1e9 - 1 }, "void: negative 1", "ok"},
		{"t_recv before t_send", func(s *sender) { s.rec[1].tRecv = s.rec[1].tSend - 1 }, "void: negative 1", "ok"},
		{"t_start before t_recv", func(s *sender) { s.rec[1].tStart = s.rec[1].tRecv - 1 }, "void: negative 1", "ok"},
		{"t_end before t_start", func(s *sender) { s.rec[1].tEnd = s.rec[1].tStart - 1 }, "void: negative 1", "ok"},
		{"t_ack before t_end", func(s *sender) { s.rec[1].tAck = s.rec[1].tEnd - 1 }, "void: negative 1", "ok"},
		{"send failed", func(s *sender) { s.sendErr = io.ErrClosedPipe }, "void: send failed", "ok"},
		{"overload", func(s *sender) { s.overloadReason = "age" }, "ok", "void: overload age"},
		{"lag at the limit", func(s *sender) { shift(&s.rec[3], lagP999LimitNs-4000) }, "ok", "ok"},
		{"lag over the limit", func(s *sender) { shift(&s.rec[3], lagP999LimitNs-4000+1) },
			"ok", "void: lag p99.9 200001 ns over 200000"},
	} {
		s, t0 := synthetic()
		c.change(s)
		r := s.result("selfcheck-r1-c1-p4-w1", 211004, 64, 1, t0)
		if r.K11 != c.k11 || r.K12 != c.k12 {
			t.Errorf("%s: k11 %q k12 %q, want %q %q", c.name, r.K11, r.K12, c.k11, c.k12)
		}
		line := checksLine(r)
		if strings.Contains(line, "k11=void") != (c.k11 != "ok") || strings.Contains(line, "k12=void") != (c.k12 != "ok") {
			t.Errorf("%s: checks line %q", c.name, line)
		}
	}
}

func TestStampFile(t *testing.T) {
	s, t0 := synthetic()
	s.rec[2].tAck = 0 // counted, no reply
	var b bytes.Buffer
	if err := s.writeStamps(&b, t0, 1); err != nil {
		t.Fatal(err)
	}
	want := stampHeader +
		"1,1,4095,0,7200000000,7200002000,7200002100,7200002200,7200002300,7200002401,50\n" +
		"2,2,0,255,7200001000,7200004000,-1,-1,-1,-1,-1\n" +
		"3,1,17,0,7500000000,7500004000,7500004100,7500004200,7500004300,7500004403,50\n"
	if b.String() != want {
		t.Fatalf("stamp file\n got %q\nwant %q", b.String(), want)
	}
}

// The RF_SENDER fields, in order (I9; tests/test_routeloop.py checks the same
// list against harness/routeloop.py).
func TestResultFieldOrder(t *testing.T) {
	want := []string{"window", "seed", "rate", "count_s", "n", "n_decisions", "n_noops",
		"clock_pair_gap_ns", "sent", "acked", "lost", "bad_replies", "negative",
		"status_errors", "overload", "overload_reason", "max_outstanding",
		"max_unacked_age_ns", "counted_decisions", "counted_noops",
		"lag_p50_ns", "lag_p99_ns", "lag_p999_ns", "lag_max_ns",
		"dec_p50_ns", "dec_p99_ns", "dec_max_ns", "max_send_gap_ns", "k11", "k12"}
	typ := reflect.TypeOf(senderResult{})
	var got []string
	for i := 0; i < typ.NumField(); i++ {
		got = append(got, typ.Field(i).Tag.Get("json"))
	}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("fields\n got %v\nwant %v", got, want)
	}
	// JSON types: strings, ints and one bool, as I9 lists.
	line, err := json.Marshal(senderResult{})
	if err != nil {
		t.Fatal(err)
	}
	var m map[string]any
	if err := json.Unmarshal(line, &m); err != nil {
		t.Fatal(err)
	}
	for k, v := range m {
		switch k {
		case "window", "overload_reason", "k11", "k12":
			_, ok := v.(string)
			if !ok {
				t.Errorf("%s is not a string", k)
			}
		case "overload":
			if _, ok := v.(bool); !ok {
				t.Errorf("%s is not a bool", k)
			}
		default:
			if _, ok := v.(float64); !ok {
				t.Errorf("%s is not a number", k)
			}
		}
	}
}

func TestParseFlags(t *testing.T) {
	ok := []string{"-listen", "127.0.0.1:17990", "-window", "main-r2-c1-p32-w3-rerun", "-seed", "21032",
		"-rate", "512", "-count-s", "40", "-out", "/dev/shm/rf-m3/x.stamps.csv"}
	c, err := parseFlags(ok)
	if err != nil || c != (config{"127.0.0.1:17990", "main-r2-c1-p32-w3-rerun", "/dev/shm/rf-m3/x.stamps.csv", 21032, 512, 40}) {
		t.Fatalf("%+v %v", c, err)
	}
	with := func(flag, value string) []string {
		a := append([]string(nil), ok...)
		for i := range a {
			if a[i] == flag {
				a[i+1] = value
			}
		}
		return a
	}
	for _, bad := range [][]string{
		with("-window", "main-r0-c1-p16-w1"), with("-window", "main-r1-c3-p16-w1"),
		with("-window", "main-r1-c1-p16-w4"), with("-window", "other-r1-c1-p16-w1"),
		with("-seed", "-1"), with("-rate", "0"), with("-count-s", "0"), with("-listen", ""),
		with("-out", ""), append(append([]string(nil), ok...), "extra"), {"-nope"},
	} {
		if _, err := parseFlags(bad); err == nil {
			t.Errorf("accepted %v", bad)
		}
	}
}

// The send loop and the reader over loopback TCP against a stand-in for the
// test: every message arrives once, in id order, at or after its t_sched; END
// follows the last with the count; every message is acknowledged; the stamp
// file has one row per counted message.
func TestSendOverLoopback(t *testing.T) {
	initClock(t)
	const n, countS = 300, 1
	sch := schedule{at: make([]int64, n), kind: make([]uint8, n), prompt: make([]uint16, n)}
	for i := range sch.at {
		sch.at[i] = countStartNs + int64(i)*int64(time.Millisecond)
		sch.kind[i] = uint8(1 + i%2)
		if i%2 == 0 {
			sch.prompt[i] = uint16(i)
		}
	}
	s := newSender(sch)
	t0 := rfNow() - countStartNs + int64(20*time.Millisecond)

	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer ln.Close()
	got := make(chan []msg, 1)
	go func() { // the test's side: reply to each decision and no-op at once
		var msgs []msg
		defer func() { got <- msgs }()
		c, err := ln.Accept()
		if err != nil {
			return
		}
		defer c.Close()
		var in [msgSize]byte
		out := make([]byte, replySize)
		for {
			if _, err := io.ReadFull(c, in[:]); err != nil {
				return
			}
			tRecv := rfNow()
			m := getMsg(in[:])
			msgs = append(msgs, m)
			if m.kind == kindEnd {
				continue // keep the connection until the sender closes it
			}
			putReply(out, m.id, tRecv, rfNow(), rfNow(), 0, 0)
			if _, err := c.Write(out); err != nil {
				return
			}
		}
	}()

	conn, err := net.Dial("tcp", ln.Addr().String())
	if err != nil {
		t.Fatal(err)
	}
	readerDone := make(chan struct{})
	go func() {
		s.readLoop(conn)
		close(readerDone)
	}()
	s.send(conn, t0, rfNow()+int64(5*time.Second), readerDone)
	<-readerDone
	msgs := <-got

	if len(msgs) != n+1 {
		t.Fatalf("%d frames, want %d", len(msgs), n+1)
	}
	for i, m := range msgs[:n] {
		if m.id != uint64(i) || m.kind != sch.kind[i] || m.prompt != uint32(sch.prompt[i]) ||
			m.tSched != t0+sch.at[i] || m.tSend < m.tSched {
			t.Fatalf("frame %d: %+v", i, m)
		}
	}
	if end := msgs[n]; end.kind != kindEnd || end.id != n || end.tSched != 0 || end.tSend < msgs[n-1].tSend {
		t.Fatalf("END frame %+v", end)
	}
	r := s.result("selfcheck-r1-c1-p4-w1", 211004, 64, countS, t0)
	if r.Sent != n || r.Acked != n || r.Lost != 0 || r.Negative != 0 || r.BadReplies != 0 || r.K11 != "ok" ||
		r.CountedDecisions != n/2 || r.CountedNoops != n/2 || r.LagP50Ns < 0 || r.DecP99Ns <= 0 || r.Overload {
		t.Fatalf("result %+v", r)
	}
	var b bytes.Buffer
	if err := s.writeStamps(&b, t0, countS); err != nil {
		t.Fatal(err)
	}
	rows := strings.Split(strings.TrimSuffix(b.String(), "\n"), "\n")
	if len(rows) != n+1 || rows[0]+"\n" != stampHeader {
		t.Fatalf("%d stamp rows", len(rows))
	}
	for i, row := range rows[1:] {
		f := strings.Split(row, ",")
		if len(f) != 11 || f[0] != strconv.Itoa(i) || f[3] != "0" {
			t.Fatalf("row %q", row)
		}
	}
}
