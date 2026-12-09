// M4 of docs/design.md, section 5.17. It is not part of AIBrix:
// bench/run-scrape-change.sh copies it into pkg/metrics of an exported tree,
// as zz_rf_familylines_synthetic_test.go next to familylines_test.go, and runs
// it before that file is used on captured bodies. It checks reportBody on a
// payload whose answer is known.
package metrics

import (
	"strings"
	"testing"
)

// A small payload in the shape vLLM's prometheus_client writes:
//   - a counter whose HELP and TYPE name ends in _total;
//   - that counter's _created series, a gauge family of its own;
//   - a histogram with _bucket, _sum and _count lines, and its _created family;
//   - a family the gateway does not read (python_info);
//   - a sample with no HELP or TYPE line before it.
const syntheticPayload = `# HELP vllm:request_success_total Count.
# TYPE vllm:request_success_total counter
vllm:request_success_total{finished_reason="stop"} 3.0
# HELP vllm:request_success_created Count.
# TYPE vllm:request_success_created gauge
vllm:request_success_created{finished_reason="stop"} 1.7e+09
# HELP vllm:time_to_first_token_seconds TTFT.
# TYPE vllm:time_to_first_token_seconds histogram
vllm:time_to_first_token_seconds_bucket{le="0.1"} 1.0
vllm:time_to_first_token_seconds_bucket{le="+Inf"} 2.0
vllm:time_to_first_token_seconds_count 2.0
vllm:time_to_first_token_seconds_sum 0.3
# HELP vllm:time_to_first_token_seconds_created TTFT.
# TYPE vllm:time_to_first_token_seconds_created gauge
vllm:time_to_first_token_seconds_created 1.7e+09
# HELP python_info Python.
# TYPE python_info gauge
python_info{version="3.12"} 1.0
untyped_sample 7
`

// Each read family gets exactly its own lines; _created lines and the unread
// family go nowhere; the sample with no HELP or TYPE line is always kept.
func TestRFFamilyLinesSynthetic(t *testing.T) {
	read := map[string]struct{}{
		"vllm:request_success_total":       {},
		"vllm:time_to_first_token_seconds": {},
		"vllm:kv_cache_usage_perc":         {}, // read, but absent from the payload
	}
	sorted := []string{"vllm:kv_cache_usage_perc", "vllm:request_success_total", "vllm:time_to_first_token_seconds"}
	report, err := reportBody([]byte(syntheticPayload), read, sorted)
	if err != nil {
		t.Fatal(err)
	}
	// The expected bytes are the lengths of the lines, newline included.
	want := map[string]int{
		"vllm:request_success_total": len("# HELP vllm:request_success_total Count.\n") +
			len("# TYPE vllm:request_success_total counter\n") +
			len("vllm:request_success_total{finished_reason=\"stop\"} 3.0\n"),
		"vllm:time_to_first_token_seconds": len("# HELP vllm:time_to_first_token_seconds TTFT.\n") +
			len("# TYPE vllm:time_to_first_token_seconds histogram\n") +
			len("vllm:time_to_first_token_seconds_bucket{le=\"0.1\"} 1.0\n") +
			len("vllm:time_to_first_token_seconds_bucket{le=\"+Inf\"} 2.0\n") +
			len("vllm:time_to_first_token_seconds_count 2.0\n") +
			len("vllm:time_to_first_token_seconds_sum 0.3\n"),
	}
	// Only present families are listed: not vllm:kv_cache_usage_perc.
	if len(report.Families) != len(want) {
		t.Fatalf("families %v, want %v", report.Families, want)
	}
	for name, n := range want {
		if report.Families[name].Bytes != n {
			t.Errorf("%s: %d bytes, want %d", name, report.Families[name].Bytes, n)
		}
	}
	always := len("untyped_sample 7\n")
	if report.AlwaysKept.Bytes != always {
		t.Errorf("always kept: %d bytes, want %d", report.AlwaysKept.Bytes, always)
	}
	// The parser gets the two read families and the always-kept line, and
	// nothing of the _created families or python_info.
	kept := want["vllm:request_success_total"] + want["vllm:time_to_first_token_seconds"] + always
	if report.KeptBytes != kept {
		t.Errorf("kept: %d bytes, want %d", report.KeptBytes, kept)
	}
	if report.BodyBytes != len(syntheticPayload) {
		t.Errorf("body: %d bytes, want %d", report.BodyBytes, len(syntheticPayload))
	}
}

// A change in one bucket changes that histogram's hash and no other.
func TestRFFamilyLinesOneBucketChanges(t *testing.T) {
	read := map[string]struct{}{"vllm:request_success_total": {}, "vllm:time_to_first_token_seconds": {}}
	sorted := []string{"vllm:request_success_total", "vllm:time_to_first_token_seconds"}
	before, err := reportBody([]byte(syntheticPayload), read, sorted)
	if err != nil {
		t.Fatal(err)
	}
	changed := strings.Replace(syntheticPayload, `{le="0.1"} 1.0`, `{le="0.1"} 2.0`, 1)
	if changed == syntheticPayload {
		t.Fatal("the replacement found nothing")
	}
	after, err := reportBody([]byte(changed), read, sorted)
	if err != nil {
		t.Fatal(err)
	}
	if before.Families["vllm:request_success_total"] != after.Families["vllm:request_success_total"] {
		t.Error("the counter changed")
	}
	if before.Families["vllm:time_to_first_token_seconds"] == after.Families["vllm:time_to_first_token_seconds"] {
		t.Error("the histogram did not change")
	}
	if before.AlwaysKept != after.AlwaysKept {
		t.Error("the always-kept lines changed")
	}
}
