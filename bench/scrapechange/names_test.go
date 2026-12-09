// M4 of docs/design.md, section 5.17: which metric names a worker scrape asks
// for. It is not part of AIBrix: bench/run-scrape-change.sh copies it into an
// exported tree of the AIBrix commit, at pkg/cache/zz_rf_names_test.go, and
// runs it there.
//
// It lives in package cache because getAllAvailableMetrics is unexported. The
// next step, rawFamiliesToParse, is unexported in package metrics, and a test
// in metrics cannot import cache (cache imports metrics), so the list is
// handed over in a file (familylines_test.go reads it).
package cache

import (
	"encoding/json"
	"os"
	"testing"
)

// TestRFPrintScrapeMetricNames writes the names that every worker scrape asks
// for, (*Store).getAllAvailableMetrics in cache_metrics.go, as a JSON list to
// the file named by AIBRIX_RF_METRIC_NAMES_OUT. It is skipped when that
// variable is not set, so a normal `go test ./...` does not run it.
func TestRFPrintScrapeMetricNames(t *testing.T) {
	out := os.Getenv("AIBRIX_RF_METRIC_NAMES_OUT")
	if out == "" {
		t.Skip("AIBRIX_RF_METRIC_NAMES_OUT is not set")
	}
	// getAllAvailableMetrics only appends package-level lists, so an empty
	// Store is enough: no cache has to be started.
	names := (&Store{}).getAllAvailableMetrics()
	if len(names) == 0 {
		t.Fatal("getAllAvailableMetrics returned no names")
	}
	data, err := json.Marshal(names)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(out, append(data, '\n'), 0o644); err != nil {
		t.Fatal(err)
	}
}
