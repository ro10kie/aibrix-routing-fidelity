// The refresh-loop test of M2 (docs/design.md, section 5.17). It is not part
// of AIBrix: bench/scrape/run-scrape-loop.sh copies it into an exported tree of
// the AIBrix commit as pkg/cache/zz_rf_scrape_loop_test.go and builds it there.
// Every name in it starts with "rf" so that it cannot clash with upstream's
// names in package cache.
//
// It follows upstream's TestMetricFreshnessCollectionScale
// (pkg/cache/metric_freshness_scale_test.go): a Store with the real fetcher,
// ready pods made with newReadyMetricsPod, the real workers. It differs in:
//   - the two places 5.17 names: the refresh interval comes from
//     AIBRIX_POD_METRIC_REFRESH_INTERVAL_MS=50 in the environment, where
//     upstream's test requires 1 s; and a pod's record is read under the model
//     name the payload carries, where upstream's test reads its own payload's
//     "model";
//   - the scheduler is started by initMetricsCache, as the gateway starts it
//     (updatePodMetrics and updateModelMetrics on one ticker), not by a ticker
//     of the test's own;
//   - the engine is a separate process (bench/scrape/fakeengine) with one port
//     per pod and the real payload, and it adds no delay.
//
// TestRFScrapeLoop runs one case and prints two lines: "RF_SCRAPE_LOOP <json>",
// the result, and "RF_AGES ...", the record ages in words with the number of
// reads behind them, which the runner copies into its log. It is opt-in (AIBRIX_RF_SCRAPE_LOOP=1) and reads its settings from the
// environment, which the runner sets. TestRFScrapeLoopHelpers tests the small
// helpers and runs in well under a second.

package cache

import (
	"encoding/json"
	"fmt"
	"io"
	"math"
	"math/rand"
	"net/http"
	"os"
	"runtime"
	"sort"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/stretchr/testify/require"

	"github.com/vllm-project/aibrix/pkg/metrics"
	"github.com/vllm-project/aibrix/pkg/utils"
)

// rfSlot is the sampling period that 5.17 fixes: each pod's record is read
// once in every 100 ms slot.
const rfSlot = 100 * time.Millisecond

// rfEngineStats is what the fake engine's control port answers on /stats.
type rfEngineStats struct {
	Requests      int64   `json:"requests"`
	GzipRequests  int64   `json:"gzip_requests"`
	PayloadSHA256 string  `json:"payload_sha256"`
	Encoding      string  `json:"encoding"` // "gzip" or "plain", the engine's -encoding
	CPUUserS      float64 `json:"cpu_user_s"`
	CPUSysS       float64 `json:"cpu_sys_s"`
}

// rfResult is the one line the test prints. A struct, not a map, so that the
// fields come out in this order.
type rfResult struct {
	Round          int     `json:"round"`
	Pods           int     `json:"pods"`
	GOMAXPROCS     int     `json:"gomaxprocs"`
	CPUsAllowed    string  `json:"cpus_allowed"` // "" off Linux
	IntervalMS     int64   `json:"interval_ms"`
	Workers        int     `json:"workers"`
	Queue          int     `json:"queue"`
	FetchTimeoutMS int64   `json:"fetch_timeout_ms"`
	WarmupS        float64 `json:"warmup_s"`
	WindowS        float64 `json:"window_s"` // measured, not the setting

	// The test process's CPU over the window, and in cores (CPU s / window s).
	CPUUserS float64 `json:"cpu_user_s"`
	CPUSysS  float64 `json:"cpu_sys_s"`
	Cores    float64 `json:"cores"`

	// Scrapes over the window. A completed scrape is a response the engine
	// finished writing that the gateway did not count as a fetch failure.
	EngineEncoding      string  `json:"engine_encoding"` // the fake engine's -encoding: gzip or plain
	EngineResponses     int64   `json:"engine_responses"`
	EngineGzipResponses int64   `json:"engine_gzip_responses"`
	FetchFailures       int64   `json:"fetch_failures"`
	ScrapesCompleted    int64   `json:"scrapes_completed"`
	CountWindowS        float64 `json:"count_window_s"` // between the two reads of the engine's count
	ScrapesPerS         float64 `json:"scrapes_per_s"`  // completed scrapes a second, over count_window_s
	TargetPerS          float64 `json:"target_per_s"`   // pods × 1000 / interval in ms

	// How the records were sampled, and the ages found (milliseconds). Both
	// percentiles are taken over the same reads, so age_samples is the number
	// of reads behind each of them.
	SampleJitter int     `json:"sample_jitter"` // 1: random offset in each slot; 0: slot starts
	SampleSeed   int64   `json:"sample_seed"`
	SampleSlots  int     `json:"sample_slots"`
	SlotsLate    int     `json:"slots_late"`  // slots skipped because the sampler ran past them
	AgeSamples   int     `json:"age_samples"` // reads that found a record: the N of p50 and p99
	AgeMissing   int     `json:"age_missing"`
	AgeP50MS     float64 `json:"age_p50_ms"`
	AgeP99MS     float64 `json:"age_p99_ms"`

	// The fake engine's CPU over the window (another process, other CPUs).
	EngineCPUS  float64 `json:"engine_cpu_s"`
	EngineCores float64 `json:"engine_cores"`

	// /proc/stat ticks of the CPUs the test may run on, over the window: busy
	// (user, nice, system, irq, softirq) by every process, and steal. -1 off
	// Linux. Recorded only, to show other load on the test's CPUs.
	TestCPUsBusyTicks  int64 `json:"test_cpus_busy_ticks"`
	TestCPUsStealTicks int64 `json:"test_cpus_steal_ticks"`

	PayloadModel  string `json:"payload_model"`
	PayloadSHA256 string `json:"payload_sha256"`
}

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

// rfStats reads the fake engine's counts and CPU time.
func rfStats(t *testing.T, control string) rfEngineStats {
	t.Helper()
	var s rfEngineStats
	require.NoError(t, json.Unmarshal(rfGet(t, "http://"+control+"/stats"), &s))
	return s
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

// rfAgeSummary sorts the ages (in place) and returns how many there are, which
// is the number of reads behind both percentiles, and their nearest-rank
// median and 99th percentile. The ages must not be empty.
func rfAgeSummary(ages []float64) (samples int, p50, p99 float64) {
	sort.Float64s(ages)
	return len(ages), rfNearestRank(ages, 50), rfNearestRank(ages, 99)
}

// rfCPUOverWindow takes two readings of a process's CPU time (user and system
// seconds, at the start and at the end of the window) and the window's length
// in seconds. It returns the user and system seconds used in the window, and
// the cores: CPU seconds per second of window, (user + system) / window.
func rfCPUOverWindow(user0, sys0, user1, sys1, windowS float64) (user, sys, cores float64) {
	user = user1 - user0
	sys = sys1 - sys0
	return user, sys, (user + sys) / windowS
}

// rfCounterDelta is the increase of a Prometheus counter between two reads.
// The counter is a float64 holding a whole number, so the difference is
// rounded to the nearest integer.
func rfCounterDelta(before, after float64) int64 {
	return int64(math.Round(after - before))
}

// rfScrapeRate returns the completed scrapes in the window and their rate.
// A completed scrape is an engine response that the gateway did not count as
// a fetch failure: responses - failures. The rate is over countS, the seconds
// between the two reads of the engine's count.
func rfScrapeRate(responses, failures int64, countS float64) (completed int64, perS float64) {
	completed = responses - failures
	return completed, float64(completed) / countS
}

// rfTargetPerS is the scrape rate the loop aims at: every pod once per refresh
// interval, so pods × 1000 / interval in ms (20 per pod at 50 ms).
func rfTargetPerS(pods int, interval time.Duration) float64 {
	return float64(pods) * 1000 / float64(interval.Milliseconds())
}

// rfSlotTimes returns the start of sampling slot k (slots of rfSlot from the
// window start t0) and the time of its read. With rng nil the read is at the
// slot start. Otherwise it is at a uniformly random offset in [0, rfSlot) from
// the slot start, drawn from rng; one draw per slot, so the offsets depend on
// the seed only.
func rfSlotTimes(t0 time.Time, k int, rng *rand.Rand) (slotStart, read time.Time) {
	slotStart = t0.Add(time.Duration(k) * rfSlot)
	read = slotStart
	if rng != nil {
		read = slotStart.Add(time.Duration(rng.Int63n(int64(rfSlot))))
	}
	return slotStart, read
}

// rfSlotLate reports whether slot k's time has passed: now is after the slot's
// end (slotStart + rfSlot). Such a slot is skipped and counted as late. Exactly
// at the end is not late.
func rfSlotLate(now, slotStart time.Time) bool {
	return now.After(slotStart.Add(rfSlot))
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

// rfStatTicks sums, over the given CPUs, the busy and the steal ticks of the
// "cpuN" lines of /proc/stat. The fields after the name are user, nice,
// system, idle, iowait, irq, softirq, steal, ... (proc(5)). Busy is user +
// nice + system + irq + softirq; idle and iowait are not busy; guest time is
// already inside user.
func rfStatTicks(procStat string, cpus []int) (busy, steal int64, err error) {
	lines := map[string][]string{}
	for _, line := range strings.Split(procStat, "\n") {
		fields := strings.Fields(line)
		if len(fields) > 0 {
			lines[fields[0]] = fields[1:]
		}
	}
	for _, c := range cpus {
		f, ok := lines["cpu"+strconv.Itoa(c)]
		if !ok || len(f) < 8 {
			return 0, 0, fmt.Errorf("no complete cpu%d line in /proc/stat", c)
		}
		v := make([]int64, 8)
		for i := range v {
			if v[i], err = strconv.ParseInt(f[i], 10, 64); err != nil {
				return 0, 0, fmt.Errorf("bad cpu%d line in /proc/stat", c)
			}
		}
		busy += v[0] + v[1] + v[2] + v[5] + v[6]
		steal += v[7]
	}
	return busy, steal, nil
}

// rfTestCPUTicks reads /proc/stat for the given CPUs; -1, -1 off Linux.
func rfTestCPUTicks(t *testing.T, cpus []int) (busy, steal int64) {
	t.Helper()
	if runtime.GOOS != "linux" {
		return -1, -1
	}
	procStat, err := os.ReadFile("/proc/stat")
	require.NoError(t, err)
	busy, steal, err = rfStatTicks(string(procStat), cpus)
	require.NoError(t, err)
	return busy, steal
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

func TestRFScrapeLoop(t *testing.T) {
	if os.Getenv("AIBRIX_RF_SCRAPE_LOOP") != "1" {
		t.Skip("opt-in: run by bench/scrape/run-scrape-loop.sh with AIBRIX_RF_SCRAPE_LOOP=1")
	}

	// The settings 5.17 fixes. A wrong environment stops the case instead of
	// measuring something else.
	require.Equal(t, 50*time.Millisecond, podMetricRefreshInterval, "set AIBRIX_POD_METRIC_REFRESH_INTERVAL_MS=50")
	require.Equal(t, 5*time.Second, podMetricsFetchTimeout, "the default fetch timeout")
	workers := loadPodMetricsWorkerCount()
	queue := loadPodMetricsJobQueueSize(workers)
	require.Equal(t, 10, workers, "the default worker count")
	require.Equal(t, 100, queue, "the default queue size")
	require.Equal(t, rfEnvInt(t, "AIBRIX_RF_EXPECT_GOMAXPROCS"), runtime.GOMAXPROCS(0))
	cpusAllowed := rfCPUsAllowed(t)
	var testCPUs []int
	if want := os.Getenv("AIBRIX_RF_EXPECT_CPUS"); want != "" {
		require.Equal(t, want, cpusAllowed, "the test is not pinned to the expected CPUs")
		var err error
		testCPUs, err = rfCPUList(cpusAllowed)
		require.NoError(t, err)
	}

	// The case.
	round := rfEnvInt(t, "AIBRIX_RF_ROUND")
	pods := rfEnvInt(t, "AIBRIX_RF_PODS")
	basePort := rfEnvInt(t, "AIBRIX_RF_ENGINE_BASE_PORT")
	control := os.Getenv("AIBRIX_RF_ENGINE_CONTROL") // 127.0.0.1:<port>
	warmup := rfEnvDuration(t, "AIBRIX_RF_WARMUP")
	window := rfEnvDuration(t, "AIBRIX_RF_WINDOW")
	require.True(t, window >= rfSlot && window%rfSlot == 0, "AIBRIX_RF_WINDOW must be a multiple of 100ms")
	// The engine's encoding that the runner started it with; checked against
	// what the engine reports, so that the record says what was served.
	encoding := os.Getenv("AIBRIX_RF_EXPECT_ENCODING")
	require.Contains(t, []string{"gzip", "plain"}, encoding, "AIBRIX_RF_EXPECT_ENCODING must be gzip or plain")
	jitter := rfEnvInt(t, "AIBRIX_RF_SAMPLE_JITTER")
	require.Contains(t, []int{0, 1}, jitter, "AIBRIX_RF_SAMPLE_JITTER must be 0 or 1")
	var seed int64
	if jitter == 1 {
		seed = int64(rfEnvInt(t, "AIBRIX_RF_SAMPLE_SEED"))
	}

	model, err := rfPayloadModel(string(rfGet(t, "http://"+control+"/payload")))
	require.NoError(t, err)

	// The store, as upstream's test builds it, with the default worker count
	// and queue size.
	c := &Store{
		engineMetricsFetcher:  metrics.NewEngineMetricsFetcher(),
		podMetricsWorkerCount: workers,
		podMetricsJobs:        make(chan podMetricsJob, queue),
	}
	all := make([]*Pod, pods)
	for i := range all {
		name := fmt.Sprintf("rf-pod-%d", i)
		pod := newReadyMetricsPod(name, name)
		pod.Status.PodIP = "127.0.0.1"
		pod.Labels[MetricPortLabel] = strconv.Itoa(basePort + i) // a port per pod
		c.metaPods.Store(utils.GeneratePodKey(pod.Namespace, pod.Name), pod)
		all[i] = pod
	}

	// The workers, as the gateway starts them (cache_init.go), then the
	// scheduler. The job channel is never closed: the scheduler may still be
	// sending when the test ends, and a send on a closed channel panics. The
	// process exits after the test.
	for w := 0; w < c.podMetricsWorkerCount; w++ {
		go c.worker(c.podMetricsJobs)
	}
	stopCh := make(chan struct{})
	initMetricsCache(c, stopCh)
	defer close(stopCh)

	time.Sleep(warmup)

	// Window start. The counts are read just before the clock and the CPU, and
	// read again just after them at the end. Reading the failure counter takes
	// a few milliseconds with many pods, so the scrape rate is taken over the
	// time between the two reads of the engine's count (countS), not over the
	// CPU window.
	e0 := rfStats(t, control)
	tc0 := time.Now()
	f0 := rfFetchFailures(t)
	busy0, steal0 := rfTestCPUTicks(t, testCPUs)
	t0 := time.Now()
	u0, s0 := rfCPU(t)

	// Sampling: one read of every pod's record in each 100 ms slot of the
	// window. With jitter, the read falls at a random offset inside its slot
	// (fixed seed per case): the refresh ticker runs every 50 ms on the same
	// clock, so reads at the slot starts would all fall at one phase of it and
	// measure that phase rather than the loop. Without
	// jitter, the reads fall at the slot starts. A slot the sampler reaches only
	// after it has ended is skipped and counted as late. The age is taken at the
	// time of the read. A pod with no record yet counts as missing, not as an
	// age.
	slots := int(window / rfSlot)
	var rng *rand.Rand
	if jitter == 1 {
		rng = rand.New(rand.NewSource(seed))
	}
	var ages []float64
	missing, late := 0, 0
	for k := 0; k < slots; k++ {
		// The offset is drawn before the late check, so the offsets depend on
		// the seed only.
		slotStart, at := rfSlotTimes(t0, k, rng)
		if rfSlotLate(time.Now(), slotStart) {
			late++
			continue
		}
		time.Sleep(time.Until(at))
		for _, pod := range all {
			rec, err := c.GetMetricRecordByPodModel(pod.Name, pod.Namespace, model, metrics.KVCacheUsagePerc)
			if err != nil {
				missing++
				continue
			}
			ages = append(ages, rfAgeMS(time.Now(), rec.Timestamp))
		}
	}
	time.Sleep(time.Until(t0.Add(window))) // the last read may fall early in its slot

	// Window end, mirrored.
	u1, s1 := rfCPU(t)
	t1 := time.Now()
	busy1, steal1 := rfTestCPUTicks(t, testCPUs)
	f1 := rfFetchFailures(t)
	tc1 := time.Now()
	e1 := rfStats(t, control)

	responses := e1.Requests - e0.Requests
	failures := rfCounterDelta(f0, f1)
	require.Greater(t, responses, int64(0), "the engine served nothing in the window")
	require.NotEmpty(t, ages, "no record was read in the window")
	require.Equal(t, e0.PayloadSHA256, e1.PayloadSHA256)
	require.Equal(t, encoding, e0.Encoding, "the fake engine runs with another -encoding")
	gzipResponses := e1.GzipRequests - e0.GzipRequests
	if encoding == "plain" {
		require.Zero(t, gzipResponses, "a plain engine sent gzip")
	}

	windowS := t1.Sub(t0).Seconds()
	countS := tc1.Sub(tc0).Seconds()
	cpuUser, cpuSys, cores := rfCPUOverWindow(u0, s0, u1, s1, windowS)
	engineUser, engineSys, engineCores := rfCPUOverWindow(e0.CPUUserS, e0.CPUSysS, e1.CPUUserS, e1.CPUSysS, windowS)
	completed, scrapesPerS := rfScrapeRate(responses, failures, countS)
	ageSamples, ageP50, ageP99 := rfAgeSummary(ages)
	res := rfResult{
		Round:               round,
		Pods:                pods,
		GOMAXPROCS:          runtime.GOMAXPROCS(0),
		CPUsAllowed:         cpusAllowed,
		IntervalMS:          podMetricRefreshInterval.Milliseconds(),
		Workers:             workers,
		Queue:               queue,
		FetchTimeoutMS:      podMetricsFetchTimeout.Milliseconds(),
		WarmupS:             warmup.Seconds(),
		WindowS:             windowS,
		CPUUserS:            cpuUser,
		CPUSysS:             cpuSys,
		Cores:               cores,
		EngineEncoding:      e0.Encoding,
		EngineResponses:     responses,
		EngineGzipResponses: gzipResponses,
		FetchFailures:       failures,
		ScrapesCompleted:    completed,
		CountWindowS:        countS,
		ScrapesPerS:         scrapesPerS,
		TargetPerS:          rfTargetPerS(pods, podMetricRefreshInterval),
		SampleJitter:        jitter,
		SampleSeed:          seed,
		SampleSlots:         slots,
		SlotsLate:           late,
		AgeSamples:          ageSamples,
		AgeMissing:          missing,
		AgeP50MS:            ageP50,
		AgeP99MS:            ageP99,
		EngineCPUS:          engineUser + engineSys,
		EngineCores:         engineCores,
		TestCPUsBusyTicks:   -1,
		TestCPUsStealTicks:  -1,
		PayloadModel:        model,
		PayloadSHA256:       e0.PayloadSHA256,
	}
	if busy0 >= 0 && testCPUs != nil {
		res.TestCPUsBusyTicks = busy1 - busy0
		res.TestCPUsStealTicks = steal1 - steal0
	}
	line, err := json.Marshal(res)
	require.NoError(t, err)
	fmt.Printf("RF_SCRAPE_LOOP %s\n", line)
	// The same ages in words, with the number of reads behind them.
	fmt.Printf("RF_AGES round %d, GOMAXPROCS %d, %d pods: record age p50 %.1f ms and p99 %.1f ms, "+
		"each over the same %d reads (%d missing, %d late slots of %d)\n",
		res.Round, res.GOMAXPROCS, res.Pods, res.AgeP50MS, res.AgeP99MS,
		res.AgeSamples, res.AgeMissing, res.SlotsLate, res.SampleSlots)
}

func TestRFScrapeLoopHelpers(t *testing.T) {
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

	t.Run("age summary", func(t *testing.T) {
		// 1 to 100, in reverse: the summary sorts first. Nearest rank:
		// p50 is the 50th smallest (ceil(50 × 100 / 100) = 50), p99 the 99th.
		hundred := make([]float64, 100)
		for i := range hundred {
			hundred[i] = float64(100 - i)
		}
		n, p50, p99 := rfAgeSummary(hundred)
		require.Equal(t, 100, n)
		require.Equal(t, 50.0, p50)
		require.Equal(t, 99.0, p99) // not 100: an off-by-one in the rank shows here

		// 1 to 200, interleaved: 2, 1, 4, 3, ... p50 is the 100th smallest,
		// p99 the 198th (ceil(99 × 200 / 100) = 198).
		twoHundred := make([]float64, 0, 200)
		for v := 1; v <= 200; v += 2 {
			twoHundred = append(twoHundred, float64(v+1), float64(v))
		}
		n, p50, p99 = rfAgeSummary(twoHundred)
		require.Equal(t, 200, n)
		require.Equal(t, 100.0, p50)
		require.Equal(t, 198.0, p99)

		// Three reads: p50 is the 2nd smallest (ceil(1.5) = 2), p99 the 3rd.
		n, p50, p99 = rfAgeSummary([]float64{30, 10, 20})
		require.Equal(t, 3, n)
		require.Equal(t, 20.0, p50)
		require.Equal(t, 30.0, p99)
	})

	t.Run("cpu over window", func(t *testing.T) {
		// Start 1 s user and 0.25 s system, end 4 s and 1 s, over 15 s:
		// 3 s user, 0.75 s system, (3 + 0.75) / 15 = 0.25 cores.
		user, sys, cores := rfCPUOverWindow(1.0, 0.25, 4.0, 1.0, 15.0)
		require.Equal(t, 3.0, user)
		require.Equal(t, 0.75, sys)
		require.Equal(t, 0.25, cores)

		// Two cores' worth: 20 s of CPU in 10 s.
		_, _, cores = rfCPUOverWindow(0, 0, 15, 5, 10)
		require.Equal(t, 2.0, cores)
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

	t.Run("scrape rate", func(t *testing.T) {
		// 2,500 responses, 100 of them fetch failures, over 15 s:
		// 2,400 completed, 160 a second.
		completed, perS := rfScrapeRate(2500, 100, 15.0)
		require.Equal(t, int64(2400), completed)
		require.Equal(t, 160.0, perS)

		completed, perS = rfScrapeRate(500, 0, 0.5)
		require.Equal(t, int64(500), completed)
		require.Equal(t, 1000.0, perS)
	})

	t.Run("target rate", func(t *testing.T) {
		require.Equal(t, 20.0, rfTargetPerS(1, 50*time.Millisecond)) // 20 per pod at 50 ms
		require.Equal(t, 500.0, rfTargetPerS(25, 50*time.Millisecond))
		require.Equal(t, 1000.0, rfTargetPerS(50, 50*time.Millisecond))
		require.Equal(t, 3.0, rfTargetPerS(3, time.Second))
	})

	t.Run("slot times", func(t *testing.T) {
		t0 := time.Unix(1000, 0)

		// No jitter: the read is at the slot start, k × 100 ms after t0.
		for k := 0; k < 4; k++ {
			slotStart, read := rfSlotTimes(t0, k, nil)
			require.Equal(t, t0.Add(time.Duration(k)*100*time.Millisecond), slotStart)
			require.Equal(t, slotStart, read)
		}

		// Jitter with seed 7: the offsets are math/rand's Int63n(100,000,000)
		// draws for that seed, which Go keeps the same across releases.
		rng := rand.New(rand.NewSource(7))
		for k, offset := range []time.Duration{37043955, 52531224, 14473942} {
			slotStart, read := rfSlotTimes(t0, k, rng)
			require.Equal(t, t0.Add(time.Duration(k)*100*time.Millisecond), slotStart)
			require.Equal(t, slotStart.Add(offset), read, "slot %d", k)
		}

		// Over many slots: every read inside its slot, both halves of the
		// slot used (so the reads do not keep one phase of the 50 ms ticker),
		// and the same seed gives the same reads.
		a, b := rand.New(rand.NewSource(1)), rand.New(rand.NewSource(1))
		early, lateHalf := 0, 0
		for k := 0; k < 10000; k++ {
			slotStart, read := rfSlotTimes(t0, k, a)
			_, again := rfSlotTimes(t0, k, b)
			require.Equal(t, read, again)
			offset := read.Sub(slotStart)
			require.True(t, offset >= 0 && offset < rfSlot, "slot %d offset %v", k, offset)
			if offset < rfSlot/2 {
				early++
			} else {
				lateHalf++
			}
		}
		require.Greater(t, early, 4000)
		require.Greater(t, lateHalf, 4000)
	})

	t.Run("late slot", func(t *testing.T) {
		slotStart := time.Unix(1000, 0)
		require.False(t, rfSlotLate(slotStart, slotStart))
		require.False(t, rfSlotLate(slotStart.Add(99*time.Millisecond), slotStart))
		require.False(t, rfSlotLate(slotStart.Add(rfSlot), slotStart)) // exactly at the end
		require.True(t, rfSlotLate(slotStart.Add(rfSlot+time.Nanosecond), slotStart))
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

	t.Run("stat ticks", func(t *testing.T) {
		//                 user nice system idle iowait irq softirq steal guest guest_nice
		procStat := "cpu  9 9 9 9 9 9 9 9 0 0\n" +
			"cpu2 10 1 5 1000 7 2 3 4 0 0\n" +
			"cpu3 20 0 10 2000 0 0 0 6 0 0\n" +
			"intr 1 2 3\n"
		busy, steal, err := rfStatTicks(procStat, []int{2, 3})
		require.NoError(t, err)
		require.Equal(t, int64(10+1+5+2+3+20+10), busy)
		require.Equal(t, int64(4+6), steal)

		_, _, err = rfStatTicks(procStat, []int{1})
		require.Error(t, err, "an absent CPU")
	})

	t.Run("fetch failures", func(t *testing.T) {
		// The counter the worker increments on a failed fetch is found in the
		// default registry and summed over its label values.
		before := rfFetchFailures(t)
		metrics.IncrementPodMetricsFetchFailure("vllm", metrics.PodMetricsFetchFailureReasonFetchError)
		metrics.IncrementPodMetricsFetchFailure("sglang", metrics.PodMetricsFetchFailureReasonFetchError)
		require.Equal(t, before+2, rfFetchFailures(t))
	})
}
