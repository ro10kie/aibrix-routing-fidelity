//go:build zmq

// The ingestion benchmark of docs/design.md, section 5.16, Q-B (a). It is not
// part of AIBrix: bench/run-profiles.sh copies it into an exported tree of the
// pinned commit, at pkg/kvevent, and builds it there with the zmq build tag.
//
// It replays KV-event batches captured from a vLLM engine
// (bench/capture_kv_batches.py) through what the gateway's ZMQ client does with
// a received batch (handleEventBatch, pkg/cache/kvcache/zmq_client.go):
// DecodeEventBatch, then for each event the event handler of pkg/kvevent into
// the sync index, and the client's two per-event metric calls. The client's
// sequence checks before that are left out.
//
// The handler is built from real components, as upstream's
// TestIntegrationEventHandlerWithRealComponents (pkg/kvevent/integration_test.go)
// builds it: a cache store with a real sync prefix index, the store's provider
// adapters, and a manager. The adapter reads the store's index on every event,
// so each pass gets a new, empty index through SetSyncIndexerForTest while the
// store, the manager and the handler are built once.
//
// The batches file is named by AIBRIX_RF_KV_BATCHES; without it the test and
// the benchmark are skipped.

package kvevent_test

import (
	"encoding/binary"
	"flag"
	"io"
	"os"
	"testing"
	"time"

	v1 "k8s.io/api/core/v1"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/klog/v2"

	"github.com/vllm-project/aibrix/pkg/cache"
	"github.com/vllm-project/aibrix/pkg/cache/kvcache"
	"github.com/vllm-project/aibrix/pkg/constants"
	"github.com/vllm-project/aibrix/pkg/kvevent"
	syncindexer "github.com/vllm-project/aibrix/pkg/utils/syncprefixcacheindexer"
)

const (
	ingestModel  = "smollm2-135m"
	ingestPodKey = "default/engine-0"
	// The indexes of this many passes are built, and closed, with the timer
	// stopped, so that the timer stops twice per chunk rather than per pass.
	ingestChunk = 256
)

// loadCapturedBatches reads the length-prefixed batches that
// bench/capture_kv_batches.py writes: a 4-byte big-endian length, then the bytes.
func loadCapturedBatches(tb testing.TB) [][]byte {
	tb.Helper()
	path := os.Getenv("AIBRIX_RF_KV_BATCHES")
	if path == "" {
		tb.Skip("AIBRIX_RF_KV_BATCHES is not set")
	}
	data, err := os.ReadFile(path)
	if err != nil {
		tb.Fatal(err)
	}
	var out [][]byte
	for i := 0; i < len(data); {
		if i+4 > len(data) {
			tb.Fatalf("%s: truncated length at byte %d", path, i)
		}
		n := int(binary.BigEndian.Uint32(data[i:]))
		if i+4+n > len(data) {
			tb.Fatalf("%s: truncated batch at byte %d", path, i)
		}
		out = append(out, data[i+4:i+4+n])
		i += 4 + n
	}
	if len(out) == 0 {
		tb.Fatalf("%s: no batches", path)
	}
	return out
}

// silenceIngestKlog keeps klog's output, such as the log line every new index
// writes, out of the measurement, as upstream's silenceKlog does for routing.
func silenceIngestKlog(tb testing.TB) {
	fs := flag.NewFlagSet("klog", flag.ContinueOnError)
	klog.InitFlags(fs)
	_ = fs.Set("logtostderr", "false")
	_ = fs.Set("alsologtostderr", "false")
	_ = fs.Set("stderrthreshold", "FATAL")
	klog.SetOutput(io.Discard)
	tb.Cleanup(func() {
		_ = fs.Set("logtostderr", "true")
		_ = fs.Set("stderrthreshold", "ERROR")
		klog.SetOutput(os.Stderr)
	})
}

type ingestPath struct {
	store   *cache.Store
	handler kvcache.EventHandler
	metrics *kvcache.ZMQClientMetrics
}

// newIngestPath builds the store, the manager and the handler once.
func newIngestPath(tb testing.TB) *ingestPath {
	tb.Helper()
	store := cache.NewForTest()
	cache.SetSyncIndexerForTest(store, syncindexer.NewSyncPrefixHashTable())
	pod := &v1.Pod{
		ObjectMeta: metav1.ObjectMeta{Name: "engine-0", Namespace: "default",
			Labels: map[string]string{constants.ModelLabelName: ingestModel}},
		Status: v1.PodStatus{PodIP: "10.0.0.1"},
	}
	store = cache.InitWithPods(store, []*v1.Pod{pod}, ingestModel)
	podProvider, syncProvider := cache.NewStoreProviderAdapter(store)
	manager := kvevent.NewManager(podProvider, syncProvider)
	_ = kvcache.InitializeMetrics() // as NewManager does with KV-event sync on; a second registration fails harmlessly
	return &ingestPath{
		store: store,
		// -1: no LoRA, as podEventIdentity (pkg/kvevent/manager.go) gives a pod without a LoRA label.
		handler: kvevent.NewEventHandlerForTest(manager, ingestPodKey, ingestModel, -1),
		metrics: kvcache.NewZMQClientMetrics(ingestPodKey),
	}
}

// pass is handleEventBatch for every batch, into whatever index the store holds.
func (p *ingestPath) pass(tb testing.TB, batches [][]byte) {
	for i, data := range batches {
		batch, err := kvcache.DecodeEventBatch(data, ingestModel, ingestPodKey)
		if err != nil {
			tb.Fatalf("batch %d: %v", i, err)
		}
		for _, e := range batch.Events {
			start := time.Now()
			if err := p.handler.HandleEvent(e); err != nil {
				tb.Fatalf("batch %d: %T: %v", i, e, err)
			}
			p.metrics.RecordEventProcessingLatency(time.Since(start))
			p.metrics.IncrementEventCount(string(e.GetType()))
		}
	}
}

// TestIngestCapturedBatches checks the data and the path the benchmark times:
//   - every batch decodes, and every event is handled without an error;
//   - every BlockStored's parent was stored earlier in the capture and not
//     removed since, so that a fresh index takes every event (an orphan is
//     skipped by ProcessBlockStored with a warning);
//   - the index then matches the tokens of the last stored chain from the
//     capture's start, for the engine's pod.
func TestIngestCapturedBatches(t *testing.T) {
	silenceIngestKlog(t)
	batches := loadCapturedBatches(t)
	p := newIngestPath(t)
	index := syncindexer.NewSyncPrefixHashTable()
	defer index.Close()
	cache.SetSyncIndexerForTest(p.store, index)

	live := map[int64]bool{}
	var root *kvcache.BlockStoredEvent
	stored, orphans := 0, 0
	for i, data := range batches {
		batch, err := kvcache.DecodeEventBatch(data, ingestModel, ingestPodKey)
		if err != nil {
			t.Fatalf("batch %d: %v", i, err)
		}
		for _, e := range batch.Events {
			switch ev := e.(type) {
			case *kvcache.BlockStoredEvent:
				stored++
				if ev.ParentBlockHash != nil && !live[*ev.ParentBlockHash] {
					orphans++
				}
				for _, h := range ev.BlockHashes {
					live[h] = true
				}
				if ev.ParentBlockHash == nil {
					root = ev
				}
			case *kvcache.BlockRemovedEvent:
				for _, h := range ev.BlockHashes {
					delete(live, h)
				}
			case *kvcache.AllBlocksClearedEvent:
				live = map[int64]bool{}
				root = nil
			}
		}
	}
	if stored == 0 {
		t.Fatal("no BlockStored events")
	}
	if orphans > 0 {
		t.Fatalf("%d of %d BlockStored events have a parent the capture never stored: the capture did not start from an empty cache", orphans, stored)
	}
	if root == nil {
		t.Fatal("no BlockStored from an empty prefix")
	}
	for _, h := range root.BlockHashes {
		if !live[h] {
			t.Fatal("the last root chain was removed later; pick the data again")
		}
	}

	p.pass(t, batches)

	var tokens []byte
	for _, b := range root.TokenIDs {
		tokens = append(tokens, b...)
	}
	scores, _ := index.MatchPrefix(ingestModel, -1, tokens, map[string]struct{}{ingestPodKey: {}})
	if scores[ingestPodKey] <= 0 {
		t.Fatalf("the index does not match the last root chain for %s: %v", ingestPodKey, scores)
	}
	t.Logf("%d batches, %d BlockStored events, 0 orphans, match %v", len(batches), stored, scores)
}

// BenchmarkIngestCapturedBatches times one pass over all captured batches per
// operation, and reports the time per batch as well.
//   - decode: DecodeEventBatch only;
//   - decode-handle: handleEventBatch's work for every batch, into a sync index
//     that is new for each pass.
func BenchmarkIngestCapturedBatches(b *testing.B) {
	silenceIngestKlog(b)
	batches := loadCapturedBatches(b)
	perBatch := func(b *testing.B) {
		b.ReportMetric(float64(b.Elapsed().Nanoseconds())/float64(b.N*len(batches)), "ns/batch")
	}

	b.Run("decode", func(b *testing.B) {
		b.ReportAllocs()
		for i := 0; i < b.N; i++ {
			for _, data := range batches {
				if _, err := kvcache.DecodeEventBatch(data, ingestModel, ingestPodKey); err != nil {
					b.Fatal(err)
				}
			}
		}
		perBatch(b)
	})

	b.Run("decode-handle", func(b *testing.B) {
		p := newIngestPath(b)
		b.ReportAllocs()
		b.ResetTimer()
		for done := 0; done < b.N; {
			n := min(ingestChunk, b.N-done)
			b.StopTimer()
			indexes := make([]*syncindexer.SyncPrefixHashTable, n)
			for i := range indexes {
				indexes[i] = syncindexer.NewSyncPrefixHashTable()
			}
			b.StartTimer()
			for _, index := range indexes {
				cache.SetSyncIndexerForTest(p.store, index)
				p.pass(b, batches)
			}
			b.StopTimer()
			for _, index := range indexes {
				index.Close()
			}
			b.StartTimer()
			done += n
		}
		perBatch(b)
	})
}
