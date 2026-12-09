// M4 of docs/design.md, section 5.17: how much of a scrape changes between
// scrapes. It is not part of AIBrix: bench/run-scrape-change.sh copies it into
// an exported tree of the AIBrix commit, at
// pkg/metrics/zz_rf_familylines_test.go, and runs it there.
//
// It assigns each line of each captured /metrics body to a metric family with
// the gateway's own line filter (familyLineFilter in family_filter.go), so that
// the bytes it counts are exactly the bytes the gateway's parser is given, and
// no second implementation of the family rules is needed.
//
// How a line is assigned. The filter is run over a copy of the body:
//   - once with no family kept: the lines kept anyway ("always kept"), that is,
//     families that begin with a sample line, and malformed lines the parser
//     must see to report an error;
//   - once per family F that the worker reads, keeping F alone: a line kept
//     here and not kept anyway is F's line;
//   - once with every read family kept: the bytes the parser is given.
//
// The filter decides a line's family the same way whatever it keeps (its
// `seen` map does not depend on the keep set), so each line belongs to at most
// one family. reportBody checks this: the parts must add up to the bytes kept
// for the whole set.
package metrics

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"sort"
	"testing"
)

// familyLines is what one scrape body holds of one family: the bytes of its
// lines, newlines included, and their sha256. Two scrapes hold the family
// unchanged when both fields are equal.
type familyLines struct {
	Bytes  int    `json:"bytes"`
	Sha256 string `json:"sha256"`
}

// bodyReport is one output line per scrape body.
type bodyReport struct {
	Index      int                    `json:"index"`       // position of the body in the bodies file
	BodyBytes  int                    `json:"body_bytes"`  // the whole body
	KeptBytes  int                    `json:"kept_bytes"`  // what the parser gets: all read families plus always kept
	AlwaysKept familyLines            `json:"always_kept"` // lines kept whatever the family set
	Families   map[string]familyLines `json:"families"`    // read families with at least one line
}

// keptLines runs the gateway's line filter over a copy of body, keeping the
// given families, and returns for each line of body whether the filter kept
// it.
//
// apply rewrites its input in place: a rejected line becomes a lone newline
// and a kept line is copied unchanged. So line i of its output is line i of
// the input, and a kept line is never empty (the filter never keeps a blank
// line).
func keptLines(body []byte, keep map[string]struct{}) []bool {
	text := append([]byte(nil), body...) // a copy: apply changes its input
	// Built exactly as parseFamilies builds it.
	f := familyLineFilter{keepFamilies: keep, seen: make(map[string]familyState, 128)}
	out := f.apply(text)
	lines := bytes.SplitAfter(out, []byte("\n"))
	kept := make([]bool, len(lines))
	for i, line := range lines {
		kept[i] = len(bytes.TrimRight(line, "\n")) > 0
	}
	return kept
}

// sumLines returns the bytes and the sha256 of the lines marked in pick, in
// their order in the body.
func sumLines(lines [][]byte, pick []bool) familyLines {
	h := sha256.New()
	n := 0
	for i, line := range lines {
		if pick[i] {
			h.Write(line)
			n += len(line)
		}
	}
	return familyLines{Bytes: n, Sha256: hex.EncodeToString(h.Sum(nil))}
}

// reportBody assigns the lines of one body to the families in read. sorted
// holds the same names in a fixed order, so the work is the same every run.
func reportBody(body []byte, read map[string]struct{}, sorted []string) (bodyReport, error) {
	lines := bytes.SplitAfter(body, []byte("\n"))
	always := keptLines(body, map[string]struct{}{})
	all := keptLines(body, read)
	if len(always) != len(lines) || len(all) != len(lines) {
		return bodyReport{}, fmt.Errorf("the filter's output has %d lines, the body %d", len(all), len(lines))
	}
	report := bodyReport{BodyBytes: len(body), Families: map[string]familyLines{}}
	report.KeptBytes = sumLines(lines, all).Bytes
	report.AlwaysKept = sumLines(lines, always)
	total := report.AlwaysKept.Bytes
	for _, name := range sorted {
		// The family's lines: kept for this family alone, and not kept anyway.
		mine := keptLines(body, map[string]struct{}{name: {}})
		for i := range mine {
			mine[i] = mine[i] && !always[i]
		}
		fl := sumLines(lines, mine)
		if fl.Bytes > 0 {
			report.Families[name] = fl
			total += fl.Bytes
		}
	}
	// Each line belongs to one family, so the parts add up to what the filter
	// keeps for the whole set. If they do not, the assignment is wrong.
	if total != report.KeptBytes {
		return report, fmt.Errorf("the families add up to %d bytes, the filter keeps %d", total, report.KeptBytes)
	}
	return report, nil
}

// readBodies reads the bodies file that harness/scrapechange.py writes: each
// body as a 4-byte big-endian length followed by its bytes (the format of
// bench/capture_kv_batches.py's .bin files).
func readBodies(t *testing.T, path string) [][]byte {
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var bodies [][]byte
	r := bytes.NewReader(data)
	for {
		var n uint32
		if err := binary.Read(r, binary.BigEndian, &n); err == io.EOF {
			return bodies
		} else if err != nil {
			t.Fatal(err) // a length cut short
		}
		body := make([]byte, n)
		if _, err := io.ReadFull(r, body); err != nil {
			t.Fatal(err) // a body cut short
		}
		bodies = append(bodies, body)
	}
}

// TestRFFamilyLines reports, for every body, the bytes and the hash of each
// read family's lines. Inputs, from the environment:
//   - AIBRIX_RF_METRIC_NAMES: the JSON list TestRFPrintScrapeMetricNames wrote;
//   - AIBRIX_RF_BODIES: the bodies file;
//   - AIBRIX_RF_OUT: the output file, JSON lines: first {"families": [...]},
//     the set the worker parses, then one bodyReport per body, in order.
//
// It is skipped when AIBRIX_RF_METRIC_NAMES is not set.
//
// The set comes from rawFamiliesToParse with engine type vLLM and preferOmni
// true, as the worker calls it: FetchAllTypedMetrics passes servedModel "",
// which makes preferOmni true (engine_fetcher.go), and the kind cluster's
// engine pods carry the label model.aibrix.ai/engine: vllm.
func TestRFFamilyLines(t *testing.T) {
	namesPath := os.Getenv("AIBRIX_RF_METRIC_NAMES")
	if namesPath == "" {
		t.Skip("AIBRIX_RF_METRIC_NAMES is not set")
	}
	outPath := os.Getenv("AIBRIX_RF_OUT")
	bodiesPath := os.Getenv("AIBRIX_RF_BODIES")
	if outPath == "" || bodiesPath == "" {
		t.Fatal("AIBRIX_RF_OUT and AIBRIX_RF_BODIES must be set too")
	}
	data, err := os.ReadFile(namesPath)
	if err != nil {
		t.Fatal(err)
	}
	var names []string
	if err := json.Unmarshal(data, &names); err != nil {
		t.Fatal(err)
	}
	read := rawFamiliesToParse(names, EngineNameVLLM, true)
	var sorted []string
	for name := range read {
		sorted = append(sorted, name)
	}
	sort.Strings(sorted)
	bodies := readBodies(t, bodiesPath)

	outFile, err := os.Create(outPath)
	if err != nil {
		t.Fatal(err)
	}
	defer outFile.Close()
	w := bufio.NewWriter(outFile)
	enc := json.NewEncoder(w)
	if err := enc.Encode(map[string][]string{"families": sorted}); err != nil {
		t.Fatal(err)
	}
	for index, body := range bodies {
		report, err := reportBody(body, read, sorted)
		if err != nil {
			t.Fatalf("body %d: %v", index, err)
		}
		report.Index = index
		if err := enc.Encode(report); err != nil {
			t.Fatal(err)
		}
	}
	// Flush before the test ends, so a write error fails the test.
	if err := w.Flush(); err != nil {
		t.Fatal(err)
	}
}
