# Worklog

Dated entries, newest first. Failed attempts stay in the log.

Entry headings carry the local date of the work, and times inside entries are UTC, so an event near midnight UTC can carry two dates.

## 2026-12-31 — The heap of kept scrapes with many labels: the engines read, nothing proposed upstream for now

The first precondition of the future work of 2026-12-28 was checked by reading (`docs/design.md`, section 5.24, "The first of those checked on 2026-12-31"). No engine was run and nothing was measured. Times are of 2027-01-01, UTC: the sources were read between 00:05Z and 00:40Z.

- **Upstream's main, `a1e6580a`:** the two limits are as merged. #4125 removed `family_reuse_test.go`; the tests of the series limit are in `family_filter_test.go` now. #4113 added two histograms of scrape time. No issue or pull request is about what a kept scrape holds, outside #3818 and #3993.
- **vLLM and TensorRT-LLM:** two or three fixed labels a series, and no option that adds any. vLLM's one read series of many labels is `vllm:cache_config_info`, one for each engine index, with 22 labels in upstream's sample.
- **SGLang:** five to seven labels on the scheduler's series, and two or three on the request series, one more with `is_streaming`. Two server options add more: `--extra-metric-labels` puts each of its pairs on every series, and the allowed custom labels and the priority get their values from each request, so they add series.
- **The `gen_ai_server_*` names** are in the gateway's registry, and a pod's scrape does not ask for them. Their exporter gives each series the labels of the engine's own and none more.
- **vllm-omni:** by its documentation, one label on the two families that are read. **xLLM:** its source was not found; two families are read for it.
- **A first reading was wrong in one point:** it took every family of the registry as read, and so counted the `gen_ai_server_*` families, `sglang:num_requests_total` and `trtllm_request_success_total` in. A pod's scrape asks only for the 46 names of three lists in `pkg/cache/cache_metrics.go`, and no name among them maps to any of these.
- **What follows, by reasoning:** no engine read here has about a thousand one-line series of some twenty labels, which is what the measured 2.90 MB are. What adds series in SGLang adds them to histograms of 18 to 23 bounds, so such a page meets the bound on the lines long before it has 1,024 series, and over that bound nothing is kept.
- **Chosen:** nothing is proposed upstream for now. The item stays future work.
- **Not verified:** no page of a running SGLang or TensorRT-LLM engine was captured; the engines were read at the head of their main branches, not at a release.

## 2026-12-29 — #3818 closed

The RFC was closed as completed at 13:05Z, by hand, nine hours after the merge of #4082 (`docs/design.md`, section 5.25, "The merge"). Nothing of it is open upstream: its four changes and the test cleanup are merged. The README states the cleanup as merged and the RFC as closed.

## 2026-12-29 — #4082 merged: the series of #3818 is on upstream's main

Read at 12:55Z (`docs/design.md`, section 5.25, "The merge").

- **Merged at 03:58Z** as one commit, `61db396e`, forty-two minutes after it was opened: two test files, +513 −540. The approval has no text, and there was no review comment.
- **Every check of the head passed,** `Go Lint and Unit Tests` among them: the first run of the two files on x86-64 Linux. The first build, which compared written percentiles by their bits, would have failed there.
- **The series:** #3828, #3893, #3973, #3993 and #4082 are merged. No test of the series holds a copy of replaced code any more.
- **A correction** to the entry of 2026-12-28 on the opening of #4082, which says that its merge closes the RFC: it did not. #3818 is open. `Fixes #3818` linked the pull request as closing the issue, and upstream did not close the issue at the merge; #3728 was likewise closed some hours after the merge of #3774.
- **What follows:** the RFC waits for a maintainer to close it. Nothing upstream is waited for by the future work recorded on 2026-12-28, the heap of kept scrapes whose series carry many labels.

## 2026-12-28 — #3818, the last pull request: opened as #4082

Opened on 2026-12-29 at 03:16Z (`docs/design.md`, section 5.25, "The pull request"; `runs/pr3818-5/posted/`).

- **What is open:** #4082, the fork's commit `680b1f4d` on upstream's main `7a2a25fe`: one commit, two test files, +513 −540. It links #3818 with `Fixes`, so its merge closes the RFC.
- **The text as posted** is the drafted title and description; one sentence of the description lost its two numbers.
- **The checks** had just started when read at 03:19Z: the DCO check passed, the others were queued or running.
- **Not verified:** the result of upstream's CI, which runs the two files on x86-64 Linux for the first time. Here they ran for x86-64 only under Rosetta on the laptop.

## 2026-12-28 — #3818, the last pull request: committed in the fork, and its text is drafted

The patch is the fork's commit `680b1f4d` on a branch from upstream's main `7a2a25fe`, which holds #3993; it is not pushed (`docs/design.md`, section 5.25, "The commit in the fork" and "The pull request's text"). Times are of 2026-12-29, UTC.

- **One comment more** after the rework: the constants' comment named "-0", which no cell writes. The final patch is `3a0f559e…`, +513 −540 over the two files.
- **On upstream's main itself:** the export of `7a2a25fe` with the patch has the commit's tree. There `gofmt`, `go vet` and `go build ./...` are clean; `pkg/metrics` and `pkg/cache` pass plain and under `-race`; the nine tests pass ten times, shuffled, and compiled for x86-64.
- **Coverage:** the package's tests reach the same 279 of 305 blocks of `types.go`, `custom_metrics.go` and `engine_series.go` before and after.
- **Deliberate bugs, both lists together:** 96; the two files' tests failed for 82 before and fail for 87 now. One is caught no longer (an extra copy, allocations only), six are caught now and were not, eight fail neither. Two of the eight are gaps that are older than this change: the histogram collector's `Set` with a negative count and with a bound that has spaces, which no test of the package states.
- **The text:** title and description by upstream's template, `Fixes #3818`, `not_required` for the cluster. 82 of its statements are checked by a script against the commit, the files and the logs; 26 altered statements each fail it.
- **Not verified:** nothing on upstream's CI yet; the branch is not pushed.

## 2026-12-28 — #3818, the last pull request: the rework passes on both architectures

The two test files after the rework, checked a second time on fresh exports (`docs/design.md`, section 5.25, "The rework and the second check of it"; `runs/pr3818-5/verify-1b/`). The patch is `1feab7c9…`: +514 −540 over the two files. Times are of 2026-12-29, UTC.

- **What changed:** a written percentile is required within a relative 1e-12 (NaN as NaN, infinities and zeros exactly); 13 cells hold the exact decimal of their arithmetic, 0.988 for 0.9880000000000001; the export test requires one histogram series and nothing gathered beside the histogram and its gauges; a thirteenth row of bodies, a family without the `engine` label.
- **On both architectures:** the nine tests of the two files pass on arm64 and, compiled for x86-64, under Rosetta, on `4a68531a` and on its merge with #3993's commit; on `5303a54b` the histogram file passes on both; on `b443880f` the same two requirements fail on both, as they should.
- **The table by another route:** 119 written cells computed again in Python. Every error and special value is what the file writes; 36 values equal the exact rational result of their arithmetic and 20 are a bound returned as it is; all are within a relative 4.1e-16 of the float64 results of both architectures.
- **Deliberate bugs:** 33 of the second check's 34 fail a test of the two files; the 34th cannot change what is exported. The build's 62: none passes the comparison within rounding that failed the comparison by bits.
- **Not verified:** the patch on upstream's main `d0218f20` itself, since the fork's clone is not synchronised; the two files and the code under test are the same blobs there. Not yet read line by line.

## 2026-12-28 — #3818, the last pull request: the first build passes on the laptop and fails on x86-64

The two test files were rewritten without the copies and checked a second time on fresh exports (`docs/design.md`, section 5.25, "The first build and what the second check found"; `runs/pr3818-5/verify-1/`). Times are of 2026-12-29, UTC.

- **What held:** the patch on `4a68531a` and on its merge with #3993's commit, with the tests of `pkg/metrics` and `pkg/cache` plain and under `-race`; the new histogram file on `5303a54b` as it is; on `b443880f` only the two requirements that came later fail.
- **What failed:** compiled for x86-64 and run under Rosetta, `TestGetPercentileOnEdgeCases` fails in six rows, nine cells. The written values are the laptop's: go1.22.6 fuses the interpolation's multiply with its add and subtract on arm64 (`FMADDD`, `FNMSUBD`) and not on amd64, so the last bit differs. Upstream's CI is x86-64, so the pull request would have failed its unit tests.
- **How it was found:** not by a test. The table was computed again in Python from the algorithm's description, and 9 of 108 cells differed in their last digits; the run for x86-64 then failed in exactly those. The old tests compared the code with a copy on the same machine and could not show it.
- **Deliberate bugs, 34 of the second check's own:** the new tests fail for all that the old tests failed for, but one, which only the allocation test saw: a family without the `engine` label merged like the others. Four fail the new tests and passed the old: they are in helpers that the copy called too.
- **What follows:** the build goes back once (`runs/pr3818-5/brief-1b.md`): written percentiles compared to within rounding, a row for the family without the label, two requirements of the old export test restored, and a run for x86-64 in every check from now on.

## 2026-12-28 — #3993 merged: the four changes of #3818 are on upstream's main

Read on 2026-12-29 at 01:30Z (`docs/design.md`, section 5.24, "The merge").

- **Merged on 2026-12-28 at 23:53Z** by the maintainer as one commit, `d0218f20`, on `6fce1066`: nine files, +1,829 −17.
- **The checks of the merged head passed,** `Go Lint and Unit Tests` among them: the unit tests of `pkg/metrics` ran on upstream's CI with the round's code for the first time. The installation's end-to-end tests passed too.
- **The series:** #3828, #3893, #3973 and #3993 are merged. #3818 is open; the test-only pull request for the reference copies is to close it.
- **For that pull request:** on the new main its two files, the code they test and the sample are unchanged, so what is built on `4a68531a` applies there. The fork is not synchronised yet.
- **Its brief went to the build session** (`runs/pr3818-5/brief-1.md`); nothing of the build is checked yet.

## 2026-12-28 — #3818, the last pull request: what is chosen

All five by `docs/design.md`, section 5.25: P5-A (a), P5-B (a), P5-C (a), P5-D (a) and P5-E (a). Nothing is built.

- **In the place of the comparison with a copy (P5-A (a)):** written-out expectations for the 43 values and the 11 bodies; for the sample, the export held to `GetPercentile`, and a page of several engines held to the one-engine page it was built from.
- **The two fuzz targets leave with the copies (P5-B (a)),** as #3973's did. Upstream's CI runs no `-fuzz`, so a target is its seeds there. One seed is another change's test input, the `http_requests_total` body of #3927, and stays as a row of the table.
- **The allocation test of the merge leaves (P5-C (a)).** That a lone series' value is not copied is still required by a test.
- **`Fixes #3818` (P5-D (a)),** since the pull request is opened after #3993's merge.
- **The deliberate bugs of the two builds run again against the new tests (P5-E (a)).**
- **What shows that the written numbers are the replaced code's:** the new files run on the trees before the two changes, `5303a54b` and `b443880f`.
- **A correction to the reading:** `custom_metrics.go` is not the same blob at #3993's head and on main; main's `980dd4c0` changed its counter code. The histogram export is the same in both.

## 2026-12-28 — #3993: the maintainer merged main into the branch, and the checks run again

Read at 23:38Z (`docs/design.md`, section 5.24, "The branch updated").

- **At 23:27Z the maintainer merged main `6fce1066` into the pull request's branch on GitHub.** The new head is `8c9a05ae`, a merge commit whose first parent is `f686d698`. The pull request's own diff is unchanged, +1,829 −17 over nine files.
- **The approval stands** at the new head.
- **The checks run again.** At 23:38Z four had passed and one was skipped; `Go Lint and Unit Tests` and the installation's end-to-end tests were running. It is the first run of the unit tests of `pkg/metrics` on upstream's CI with the round's commit.
- **Not merged.** Nothing is pushed; the laptop's clone of the fork has the branch one commit behind GitHub's.

## 2026-12-28 — #3993: upstream's main is fixed, and the head's failed check has not run again

Read at 23:16Z, forty-seven minutes after the approval (`docs/design.md`, section 5.24, "After the approval").

- **Upstream's #4069 was merged at 23:06Z;** main is `6fce1066`.
- **Main since `4a68531a`,** the commit of the local merge check: eight commits, none under `pkg/metrics` or `pkg/cache`, and none in the module files, the lint configuration, the Makefile or a workflow.
- **The head's checks:** `Go Lint and Unit Tests` still shows the failed run on the merge with the earlier main. The installation's end-to-end tests passed, so every other check of the head passed or was skipped.
- **Not merged.** The review decision reads `APPROVED`, and nothing is pushed.
- **What follows:** the failed check needs a run on a merge with the main that holds the fix; the unit tests of `pkg/metrics` have still not run on upstream's CI at this head.

## 2026-12-28 — #3818, the last pull request: the reference copies, read and proposed

The test-only pull request that takes the copies of replaced code out of the tests of the first two changes is prepared while #3993 waits for its merge (`docs/design.md`, section 5.25). Nothing is built.

- **Agreed upstream:** on #3828 on 2026-12-11, the copy of `GetPercentile` leaves in the last pull request of the series and the edge cases stay as ordinary tests; on #3993 on 2026-12-24, the cleanup is a test-only pull request of its own.
- **What the two files hold** at `4a68531a`, and at upstream's main of 23:04Z: `histogram_export_test.go`, 543 lines, with two copies, a comparing test of 43 values, another of the sample's 21 histogram series, a concurrency test that takes its expectations from the copies, and a fuzz target; `engine_series_test.go`, 471 lines, with two copies, a comparing test of 11 bodies, another of the sample as one, two and four engines, an allocation test against the copy, and a fuzz target. One test of the second file uses no copy.
- **A copy has already been in the way:** #3927 changed the merge for `http_requests_total` on 2026-12-21 and had to take that family out of the comparison, because the copy still merges it.
- **The trees before the two changes** can run new tests: `5303a54b` has `GetPercentile` and the export but not the two functions the first change added; `b443880f` has the merge's two functions, copies a lone series' value and still merges `http_requests_total`. So written-out expectations can be shown to hold on the code they were taken from.
- **Nothing else upstream meets it:** #3993 changes neither file, and of 68 open pull requests none does.
- **Proposed, not chosen:** written-out expectations for the edge cases, and for the sample comparisons that need no copy (P5-A (a)); the fuzz targets kept, on properties that need no copy (P5-B (b)); the allocation test dropped (P5-C (a)); `Fixes #3818` (P5-D (a)); the earlier deliberate bugs run again against the new tests (P5-E (a)). It is opened after #3993's merge.

## 2026-12-28 — #3993: the heap of series with many labels is kept as future work

What the limit on the series leaves open is kept as a piece of work for later (`docs/design.md`, section 5.24, "Kept as future work on 2026-12-28", and section 7). It is not started and not part of #3993.

- **Known:** 1,024 series keep 0.64 MB with three labels each, 1.72 MB with 12 and 2.90 MB with 21 (`results/scrape/pr45/`); by the laptop probe 22 labels still fit under the bound on the lines, with 3.01 MB.
- **Upstream:** the approving review calls it worth monitoring and not worth more complexity in that pull request.
- **Before any change:** whether an engine exports such families at all, what it costs at the shipped settings, and an issue that upstream accepts.
- **When:** after the merge of #3993 and after the test-only pull request for the reference copies.

## 2026-12-28 — #3993 approved at the second round's commit

The maintainer approved the pull request at `f686d698` on 2026-12-28 at 22:29Z, eighteen minutes after the round's push (`runs/pr3818-4/review-round-2/approval.md`; read at 22:34Z).

- He verified the limit on the series, the release of the cache and the reuse for an idle engine on his own, and finds 1,024 series beside 256 KiB reasonable for the engines that are expected.
- **The heap of series with many labels stays as it is:** worth monitoring, in his words, and not worth more complexity in this pull request. The estimate that the reply offered is not asked for.
- **The failed check** he finds unrelated and reproducible on main, to be resolved apart from this pull request before the merge.
- Not merged at 22:34Z: main is `f4fdc06e`, which does not compile its gateway tests, and upstream's #4069 is open.

**Next.** The merge, once main compiles and the check has run again; then the test-only pull request that takes the reference copies of the first two changes out.

## 2026-12-28 — #3993, second review round: one check fails, on a compile error of upstream's main

`Go Lint and Unit Tests` failed on the round's head `f686d698` (`runs/pr3818-4/review-round-2/ci/`). The cause is not in the pull request.

- **What ran.** GitHub's merge of the head with main `f4fdc06e`, `b05adb40`.
- **What fails.** `pkg/plugins/gateway/validate_request_test.go:3645`: three variables for the four values that `validateResponsesRequest` returns. #4035 gave the function its fourth value on 2026-12-28 at 03:30Z, and `fb80bb26`, merged at 20:17Z, added a test written for three. Main has not compiled its gateway tests since. The pull request changes no file of that package.
- **In the job.** The lint has that one issue and no other. The unit-test step stops at `go vet` on the same line, so no unit test ran in it, the ones of `pkg/metrics` included; `pkg/cache` ran in the ZMQ step and passed. The other finished checks passed, and the installation's end-to-end tests were still running at 22:29Z.
- **Upstream's fix** is #4069, one line, opened at 21:54Z and open.
- The local merge check of this round ran on `4a68531a`, before the break, and passed.

**Next.** Nothing is pushed for it. The check has to run again on the pull request once main compiles.

## 2026-12-28 — #3993, second review round: pushed

The round's commit `f686d698` is on the pull request's branch, one commit on `e87ba821`, pushed without a forced update at about 22:11Z. The description is the round's text, and the reply is posted.

Read through `gh api` at 22:15Z:

- The head is `f686d698`, with four commits. The description is the draft byte for byte once the line ends are set alike, 60,116 characters.
- The reply was posted at 22:14Z: the draft, with a mention of the reviewer before its first word.
- A review is still requested from the reviewer.
- The DCO check and the envoy contracts had passed on the new head; the lint and unit tests, the integration tests and the two installation checks were still running.
- #3818 has no new reference.

Before the push: upstream's main was `f4fdc06e`, seven commits past the one of the local merge check, with no change under `pkg/metrics` or `pkg/cache`; `CONTRIBUTING.md` had changed in its community links only.

**Next.** The reviewer's answer. Nothing more is pushed before it, a fix of CI apart.

## 2026-12-28 — #3993, second review round: the text and the reply are drafted

The pull request's description for the round's commit and the reply to the second review are drafted (`runs/pr3818-4/review-round-2/pr-description-round2.md`, 60,116 characters, and `reply-3.md`). Not posted.

- **Built and checked as in the first round.** The tables come from the placed files (`runs/pr3818-4/verify-round2/build-description.py`); a checker of its own sets 253 points against their sources and leaves no number of the prose unchecked (`check-description.py`). 24 altered numbers each fail it.
- **The loop's figures need no caveat for the idle engine.** The loop's `idle` workload serves a response of the capture's load phase. Neither it nor any of the 1,200 replayed responses declares a family without a sample line (`verify-round2/capture/pages.log`). The entry on what is chosen and section 5.24's R4-V assumed that the round's second point changes the idle workload's allocations; it changes nothing the loop measures.
- **The offer of 128 KiB is dropped.** The first round's description said that the tests pass with 64 and with 128 KiB in the constant's place. The round's two new tests are sized for 256 KiB and stop at their own size requirements with a smaller bound (`verify-round2/bound-64-128.log`). The sentence is gone, and the reply says so.
- **On the captured idle engine the kept scrape now stays.** The capture's replay through the round's code, a laptop probe: each of the 1,199 idle scrapes after the first leaves the kept scrape the object it was, where none did at `e87ba821` (`verify-round2/capture/probe.log`).

**Next.** The texts are read and edited; then the round's one push, the description and the reply.

## 2026-12-28 — #3993, second review round: the cluster comparison at the round's commit passed

The last measurement of the round (R4-V (b)), by the protocol of section 5.20: the gateway built from the base `09b0f620` and the one built from the round's commit `f686d698`, one after the other on the same engines. The result is `results/gateway-export/pr44/` (`11d845d`).

**The run**, on 2026-12-28 from 21:22Z to 21:23Z, in one session (`runs/gwexport-8`), with no repeat and every command at exit 0. The harness was at `57c7c5f`. The node was started at 21:20Z and stopped at 21:24Z.

1. The engines were recreated as `cluster/vllm/vllm.yaml` has them: two new pods, restart count 0.
2. S0 under the base's image, then under the head's: 235 histogram lines for each engine pod and no percentile line, both times.
3. 20 requests with `random`, all 200, 11 served by one engine and 9 by the other. The engines' histogram lines stayed unchanged for 10 s after 10.5 s.
4. S1 under the head's image, then under the base's: 241 histogram lines and 36 percentile lines for each engine pod, both times. The head's gateway pod was the one of S0.
5. The gateway was set back to the pinned commit's image, and the node was stopped.

**The result.** Both states are valid and neither has a difference. The two reductions of S0 are byte-identical: 470 lines in 11 families, every value 0. So are the two of S1: 554 lines in 12 families, 72 of them percentile lines, 502 with a value other than 0.

**The idle path ran on real pages.** In S0 each engine's page declares `http_requests_total` and `http_request_duration_seconds` without a sample, the case the round's second point is about.

**Checked a second time** with the first round's script, which shares no code with the harness (`runs/gwexport-8-log/recheck.py`): each of the four reductions it makes is the placed file, line for line; the pods, the images and the order of the steps are as the protocol has them; with one value altered in a copy it reports the difference. No placed file holds a private string or an address.

**The image.** The head's is `sha256:7dc87145…`, built on 2026-12-28 at 21:19Z with the clone at `f686d698` and no tracked change. Its gateway binary (sha256 `082d6de4…`) differs from the one of `e87ba821` and has the same function names, as a round that adds no function gives.

**Not reached by the comparison:** an engine's page here has 51 to 57 KB, far under both limits, and no engine pod is deleted. The round's tests cover the limits.

**Next.** The pull request's text with the round's numbers, the reply, and the round's push.

## 2026-12-28 — #3993, second review round: the measurements on the rented machine

Three bundles made at `436f2e2`, one after the other on the GCP n2-standard-8 of the earlier runs, go1.22.6, ten rounds each, all finished ok: `pr44` from 20:18Z to 20:27Z, `pr45` from 20:30Z to 20:37Z, `pr46` from 20:38Z to 20:44Z. The results are placed in `results/scrape/pr44/`, `pr45/` and `pr46/` (`6b94a64`, `c04efc0`, `f0c1346`); the tables are in `docs/design.md`, section 5.24, "The result at the round's commit".

- **A scrape at the round's commit `f686d698`** (`pr44`, against the base `09b0f620`, 1 CPU): the unchanged sample takes 574.8 µs against 1,648.9 µs, 65.14 % less, with 2,383 allocations against 12,294. The patterns: `unchanged` 65.49 % less, `generating` 55.64 % less, `request_end` 7.44 % less, `all` 4.17 % more. At `e87ba821` they were 65.23 %, 56.03 %, 7.70 % and 3.64 %: the round's commit costs a scrape what the first round's head did, within the spread between two runs.
- **The heap a cache keeps at the limit** (`pr45`, at `8750863b`): 582,662 B for 937 series of three labels, where the review measured 584 KB; 642,468 B for 1,024; nothing for 1,025. And what the limit leaves open: 1,722,187 B for 1,024 series of 12 labels and 2,901,074 B for 1,024 series of 21 labels.
- **A scrape of a body over the limit** (`pr46`, 1,861 series): 4,611.6 µs with a cache, 4,543.1 µs with a closed cache and 4,538.3 µs without one, so 1.61 % and 1.51 % more time, and 8.08 % more bytes. Less than the 3.64 % of the pattern `all` that the choice of the limit assumed.
- **The tooling takes one head-only benchmark for a bundle,** so the benchmark file's two benchmarks each have a bundle, and each bundle repeats the comparison of the unchanged sample: 65.18 % and 65.31 % less time at `8750863b`.
- **Checked:** the import's checks passed; every cell of the three tables was recomputed from the raw files with a script of its own, 86, 54 and 46 cells and counts with no difference, and an altered copy is reported; each table is regenerated byte for byte; no steal tick and no apt or dpkg process in any round; no private string in a placed file.
- **The import's repository.** The import verifies a commit with `git rev-parse`, which is not run in the fork's clone. It was given a repository of its own that holds the three commits with their trees, copied out of the clone with `git cat-file` and `git ls-tree`, each object checked against its hash (`runs/pr3818-4/verify-round2/copy_commits.py.txt`).

**Next.** The cluster comparison at `f686d698`, then the pull request's text and the reply.

## 2026-12-28 — #3993, second review round: committed in the fork, and checked on a merge with main

- **The round's commit** is `f686d698`, made on 2026-12-28 at 20:05Z on `e87ba821`: the two files of `runs/pr3818-4/pr4-round2.patch`, +263 −18, one sign-off, no issue number. Its tree is `73005de2…`, the tree the patch gave on a new export in a repository of its own.
- **The benchmark file** is a commit of its own on it, `8750863b`, tree `b7a0acd0…`, for measuring and not for the pull request.
- **Where they are.** On two branches of the fork outside the pull request, pushed on 2026-12-28. The pull request's branch stays at `e87ba821` until the round's one push.
- **On a merge with upstream's main `4a68531a`** (`runs/pr3818-4/verify-9b/merge-main/`): no conflict, git merges `pkg/cache/informers.go` itself; `go vet` is clean; 36 package results pass plain, and `pkg/metrics` and `pkg/cache` under `-race`. The merge was made in a repository of its own from three exports, each with the tree of its commit.

**Next.** The measurements of R4-V (b): the single scrape at `f686d698` and the two benchmarks of `8750863b` on the rented machine, and the cluster comparison at `f686d698`.

## 2026-12-28 — #3993, second review round: built and checked

The round's code and tests are built on an export of `e87ba821`: `runs/pr3818-4/pr4-round2.patch`, sha256 `173402f8…`, `pkg/metrics/family_filter.go` +33 −9 and `pkg/metrics/family_reuse_test.go` +230 −9. Not a commit yet (`docs/design.md`, section 5.24, "As built on 2026-12-28").

- **The limit:** `maxKeptScrapeSeries = 1024`. After the parse `parseReusing` adds up the series of the families the next kept scrape would hold; over the limit it returns the complete result and releases what was kept. 1,024 series are kept, 1,025 are not.
- **The idle engine:** the kept scrape stays the object it is when every kept family is unchanged and no other read family has series. A declaration without series is parsed at every scrape and not kept.
- **Tests:** three new ones, among them the regression test the review sketches, with 1,861 series in 131,056 bytes and the published total 1,861; one row of the table of sequences changed and two added.
- **Two existing tests had to change.** The test of the bound on the lines used a body of 13,795 series, which the new limit no longer keeps: its bodies get a long label, 929 series each, and its steps and expectations stay. The test on random text counted repeats only on a kept scrape that is not nil, 275 before and 109 now, under its floor of 240: it now requires of every repeat that the kept scrape is the object it was, nil included, and counts 558 of them, 75 with a kept family, which get a floor of their own.
- **Checks on the final files:** 36 package results plain and 36 under `-race`; ten minutes of fuzzing, 6,918,192 executions, no failing input; `golangci-lint` 0 issues. Of 53 deliberate bugs 52 fail a test in both of two runs; the one that fails none is the first round's unchanged family that is parsed again, whose results are right.
- **Checked a second time** (`runs/pr3818-4/verify-9b/`): the patch applied to a new export gives the built tree; the tests pass plain and under `-race`; 13 other deliberate bugs each fail a test; two minutes of fuzzing, 1,299,828 executions, find nothing.
- **The review's figures on the round's code,** by the laptop probe, which is no result: 937 series kept with 584.1 KB, 1,861 and 3,707 series not kept, and 0 of 100 replacements for the idle body.
- **Worse than the choice assumed:** the limit bounds series and not their labels. 1,024 series keep 0.64 MB with three labels each, 1.73 MB with 12 and 2.90 MB with 21, which still fits under the bound on the lines. So a pod can keep more than 3 MB under the two limits, above the review's 2.33 MB, if its series carry over twenty labels. The entry below names 1.7 MB, the figure for 12 labels, and not the most. The sample's read families have 94 label pairs for 34 series.
- **A benchmark file beside the patch,** not in the pull request (`pr4-series-bench.patch`), measures the heap at the limit, for 12 and 21 labels too, and what a scrape over the limit costs. Its first smoke ran into `go test`'s ten-minute timeout at `-benchtime 100x`, because one iteration of the largest body is 200 scrapes of 231 KB; it passes with a longer timeout.

**Next.** The review of the patch line by line, the commit in the fork, then the measurements of R4-V.

## 2026-12-28 — #3993, second review round: what is chosen

Chosen on 2026-12-28 (`docs/design.md`, section 5.24, "The second review round").

- **A limit of 1,024 series on a kept scrape,** beside the bound of 256 KiB on its lines (R4-R (a), R4-S). It is counted on the parse when the next kept scrape is built; over it the result is returned as parsed, nothing is kept and what was kept is released. By the probe of the entry below, series of the review's kind then keep 0.64 MB at most, about what a pod of eight engines keeps, which has 202 series. Left open and to be said in the round's reply: the heap of a series grows with its labels, to 1.7 MB at the limit with 12 labels a series.
- **The kept scrape stays when only declarations without series differ from it** (R4-T (a)), as the review describes it: such a family is parsed at every scrape and not kept.
- **No answer in the thread before the push** (R4-U (b)). The two points are taken as what the review asks for; the round's reply says what was built.
- **The evidence at the new head** (R4-V (b)): the single scrape and the cluster comparison again; the loop's figures stay those of `e87ba821`, and the text says so. What the limit costs a pod over it, and the heap at the limit, are measured with a benchmark file beside the patch, not in the pull request.
- `runs/pr3818-4/work/` is the tree of `e87ba821` file for file, 3,172 files compared by their blobs. The round's code and tests are the build's task 9 (`runs/pr3818-4/brief-9.md`).

## 2026-12-28 — #3993, second review round: the review, and what is proposed

The maintainer answered the first round in two comments on 2026-12-28, at 08:33Z and 08:35Z (`runs/pr3818-4/review-round-2/reviews.md`). No new review is submitted; the one of 2026-12-23 that asks for changes stands.

- **The reuse by family stays.** He takes the loaded replay's figures as the case for it, and the tests and the four changing-scrape benchmarks passed for him locally.
- **A first point, which he ranks first: the kept parse of a body of high cardinality.** The bound counts the bytes of the lines. On bodies of `http_requests_total` series with three labels and a handler of its own each, he measures 584 KB of live heap a pod for 937 series in 65,515 bytes, 1.17 MB for 1,861 series and 2.33 MB for 3,707 series in 262,122 bytes, which is under the bound; 3,721 series are over it and keep nothing. He asks for a limit on the number of series or a budget on an estimate of the parsed memory, with a regression test.
- **A second point, which he calls non-blocking: the kept scrape of an engine without requests,** which is built again at every scrape (the entry of 2026-12-25 on it). He measures 0 of 100 replacements of the kept scrape for one gauge, and 100 of 100 for the same gauge with two `TYPE` lines without series.

**Checked.**

- A laptop probe on a scratch export of `e87ba821`, which is no result (`runs/pr3818-4/review-round-2/probe/`), gives his figures: 584.1, 1,169.5 and 2,333.8 KB and nothing for the fourth body, and 0 of 100 and 100 of 100. The sample keeps 2.5 to 2.7 bytes of heap for a byte of read lines, his bodies 8.9, and series with 12 labels 12.4. A pod of eight engines keeps 588.9 KB with 202 series.
- The first round measured no body of higher cardinality than the sample's, and its description gives the sample's ratio only.
- `http_requests_total` is a family the worker reads (`pkg/metrics/metrics.go:277` at `e87ba821`).
- Upstream's main is `4a68531a`, 20 commits past `a4c3e742`. One of the pull request's files changed there, `pkg/cache/informers.go` (#4010), outside the body of the function that holds the pull request's lines, and GitHub reports the pull request as mergeable. Not checked: its tests on a merge with that commit.
- Every check of the head `e87ba821` passed; the installation's end-to-end tests finished on 2026-12-25 at 15:19Z. Upstream's rule files are the blobs of 2026-12-25.

**Proposed, not chosen** (`docs/design.md`, section 5.24, "The second review round"): a limit of 1,024 series on a kept scrape beside the bound on the lines (R4-R (a), R4-S); the kept scrape stays when only declarations without series differ from it (R4-T (a)); a short answer in the thread before the build (R4-U (a)); the single scrape and the cluster comparison again at the new head, and the loop's figures left at `e87ba821` (R4-V (b)).

## 2026-12-25 — #3993, first review round: pushed

The round's commit `e87ba821` is on the pull request's branch, one commit on `f7cc36a8`, pushed without a forced update. The description is the round's text and the two replies are posted.

Read through `gh api` at 15:06Z:

- The pull request's head is `e87ba821`, with three commits, and its description is the draft byte for byte, 49,249 characters.
- The reply to the bot's comment was posted at 15:02Z and the reply to the review at 15:04Z, each the draft as it was. A review was requested again at 15:04Z.
- Five checks had passed on the new head: the lint and unit tests, the integration tests, the Helm installation smoke, the envoy contracts and the DCO check. One was skipped, and the installation's end-to-end tests were still running.
- #3818 has no new reference.

**Before the text was posted,** the lengths of the loop's warm-ups were added to the description: 5 s, and at 1 s 30 s with 500 pods and 60 s with 1,000. The check of that sentence reads them from the run's records. Four smaller points stay unsaid in the texts: the scrapes a second and the cores at 1 s as a table, the plan's 0.75 MB at the bound against the measured 0.65 MB, that no payload of higher cardinality was measured, and the one changed line of the random-text test.

**Next.** The reviewer's answer. Nothing more is pushed before it, a fix of CI apart.

## 2026-12-25 — #3993, first review round: the kept scrape of an engine without requests stays as built

Chosen on 2026-12-25: R4-Q (a) (`docs/design.md`, section 5.24). On an engine that has served no request, an unchanged scrape still builds and stores a new kept scrape, because two of its read families have no series and such a family is never kept. That stays as built, for 4 allocations of 2,387 a scrape, and the round's commit `e87ba821` with everything measured at it stays the head. The reply to the review says so, names the two families, and asks whether the maintainer wants it handled.

**Next.** The reading of the three drafts, and the round's push.

## 2026-12-25 — #3993, first review round: the text and the replies are drafted

The pull request's description for the head `e87ba821`, the reply to the review and the reply to the bot's suggestion are drafted (`runs/pr3818-4/review-round-1/pr-description-round1.md`, `reply-2.md`, `reply-bot.md`). Nothing is posted.

- **Made by scripts.** The prose is in templates; every table and both blocks of `benchstat` come from the placed files (`runs/pr3818-4/verify-round1/build-description.py`). A second script checks each number of the three texts against its source, 241 checks, and leaves no number of the prose without one (`check-description.py`). It fails for each of six numbers altered in a copy.
- **The capture again, at the round's tree.** Its 2,400 scrapes through one kept scrape, with the worker's list of metrics, by a test that is not in the patch: every scrape returns what the parse without a cache returns, and the fetcher returns the same result with and without the cache. Idle, all 1,199 scrapes after the first reuse every family; under load 350 do, and 84.6 % of the kept bytes are reused.
- **How far two scrapes are apart decides what is reused.** In the capture's load phase the share of the kept bytes in unchanged families is 84.6 % for scrapes 50 ms apart, 77.3 % at 100 ms, 56.6 % at 250 ms, 27.0 % at 500 ms and 11.3 % at 1 s. At 1 s every pair has a changed family, where at 50 ms 350 of 1,199 have none.
- **Found: on an engine that has served no request, R4-C never applies.** In the capture's idle phase each of the 1,199 unchanged scrapes reuses every family and still builds and stores a new kept scrape. The engine's page declares two read families without a series, `http_requests_total` and `http_request_duration_seconds`, and a family without series is never kept, as R4-C's text has it. Against the first commit, which built one at every scrape, that is 4 allocations of 2,387 and about 2 KiB a scrape. It is proposed as R4-Q: as built, and said in the reply.
- **Corrected in section 5.24:** at 1 s with 1,000 pods the loop makes 11.3 to 11.5 % of the target, not 11 %.
- **Also checked for the text:** `make licensecheck` on the round's tree; and, outside the protocol, the other series of the session's pages: 28 in S0 with the same values under both images, and in S1 a difference in the gateway's own drain-rate gauge only.

**Next.** The choice of R4-Q, the reading of the three drafts, and the round's push.

## 2026-12-25 — #3993, first review round: the pull request stays by family

Chosen on 2026-12-25: R4-P (a) (`docs/design.md`, section 5.24). The review asked for the simpler approach's numbers to judge the family-level bookkeeping by. With them in, the pull request stays by family, with the round's commit `e87ba821` as its head. The reply gives both columns, says where the simpler approach is ahead (a scrape of an idle engine takes 7 to 11 % less CPU, and its code outside the tests is +108 −8 against +232 −17), and offers the switch if the maintainer weighs the smaller change more.

**Upstream** at 13:57Z: main is `a4c3e742`, seven commits past the pull request's base `09b0f620`, and none of them changes a file under `pkg/metrics` or `pkg/cache`. #3993 is open at `f7cc36a8` with no comment after 2026-12-24 at 00:24Z. `CONTRIBUTING.md`, `AGENTS.md`, `CLAUDE.md` and the pull-request template are the files of 2026-12-23, byte for byte.

**Next.** The pull request's text with the round's numbers, the replies, and the round's push.

## 2026-12-24 — #3993, first review round: the cluster comparison at the round's head passed

The last measurement of the round (R4-I), by the protocol of section 5.20: the gateway built from the base `09b0f620` and the one built from the round's head `e87ba821`, one after the other on the same engines. The result is `results/gateway-export/pr41/` (`b98466b`).

**The run**, on 2026-12-24 from 18:54Z to 18:56Z, in one session (`runs/gwexport-7`), with no repeat and every command at exit 0. The harness was at `cc2d0c6`. The node had been started at 18:52Z and was stopped at 18:56Z.

1. The engines were recreated as `cluster/vllm/vllm.yaml` has them: two new pods, restart count 0.
2. S0 under the base's image, then under the head's: 235 histogram lines for each engine pod and no percentile line, both times.
3. 20 requests with `random`, all 200, 11 served by one engine and 9 by the other. The engines' histogram lines stayed unchanged for 10 s after 10.5 s.
4. S1 under the head's image, then under the base's: 241 histogram lines and 36 percentile lines for each engine pod, both times. The head's gateway pod was the one of S0, so its kept scrapes had gone through the requests.
5. The gateway was set back to the pinned commit's image, and the node was stopped.

**The result.** Both states are valid and neither has a difference. The two reductions of S0 are byte-identical: 470 lines in 11 families, every value 0. So are the two of S1: 554 lines in 12 families, 72 of them percentile lines, 503 with a value other than 0.

**Checked a second time** from the session's pages, with a script that shares no code with the harness (`runs/gwexport-7-log/recheck.py`): each of the four reductions it makes is the placed file, line for line; the engine pods are the same two, by UID, in the four readings, with no restart; each reading's gateway pod ran the local image of its tag; the times follow the steps. With one value altered in a copy of a placed file it reports the difference. No placed file holds a private string or an address.

**Images.** The base's is `sha256:4204c85e…`, built on 2026-12-23 at 16:50Z. The head's is `sha256:d7bcd931…`, built on 2026-12-24 at 18:50Z from `e87ba821`, `linux/arm64`, go1.22.12. Its first 15 layers are those of the image of `f7cc36a8`, and the last three differ. Its gateway binary (sha256 `f0b63c88…`) has two function names that the binary of `f7cc36a8` lacks, `(*ScrapeCache).Close` and `(*ScrapeCache).HasKeptScrape` under `pkg/metrics`, the two the round adds, and it lacks none of that binary's names (`runs/gwexport-7-log/image-names.log`).

**Not reached by the comparison:** no engine pod is deleted while the head's gateway runs, so the session does not exercise the close of R4-B, and an engine's page here has 51 to 57 KB, far under the bound of R4-A. The round's tests cover both.

**Next.** The pull request's text with the round's numbers, the replies, and the round's push.

## 2026-12-24 — #3993, first review round: the refresh loop at 100, 500 and 1,000 pods

The run of R4-H: the bundle `pr41` of the kind M2 (`runs/rf-scrape-bundle-pr41-m2.tar.gz`, made at `f91eba3`), with the base `09b0f620`, the simpler variant `f2bd73d6` and the round's head `e87ba821`. On the same GCP n2-standard-8, go1.22.6, from 15:49Z to 18:24Z, finished ok: 270 cases, five rounds of the three commits at 50 ms and 1,000 ms, with idle, replayed and completing engines and with 100, 500 and 1,000 pods. The test had two CPUs and the default 10 workers and queue of 100. The import's checks passed and the result is placed in `results/scrape/pr41/m2-scale-09b0f620/` (`46589f5`). Every figure is a median of five from its `table.md`; the tables are in `docs/design.md`, section 5.24, "The result of R4-H".

The CPU of a scrape against the base's, over the three numbers of pods:

| Interval | Workload | Simpler variant, the whole text | Round's head, by family |
|---|---|---|---|
| 50 ms | idle | 66 to 68 % less | 63 to 65 % less |
| 50 ms | replay | 15.7 % less with 100 pods, 3.7 % and 2.8 % with 500 and 1,000 | 52.4 %, 33.6 % and 23.5 % less |
| 50 ms | completing | 3.0 % more to 0.3 % less | 12 to 14 % less |
| 1 s | idle | 64 to 66 % less | 61 to 62 % less |
| 1 s | replay | 1.2 % more to 2.9 % less | 5 to 10 % less |
| 1 s | completing | 3.9 % more to 0.9 % less | 12.5 to 12.8 % less |

- **At the shipped 50 ms with 100 pods** the base reaches 59 % of the target with both CPUs in use. With idle engines the variant and the head reach the target with 1.12 and 1.23 cores. Under the replayed load the head reaches it, 99.9 %, with 1.60 cores, and the variant reaches 70.3 %. With a finished request before every scrape the head reaches 67.7 % and the variant 58.1 %.
- **With 500 and 1,000 pods at 50 ms** no commit keeps up under load. The head makes 46 % and 30 % more scrapes than the base under the replayed load, the variant 4 % and 3 % more. With idle engines the queue bounds the variant and the head at 2,090 to 2,162 scrapes a second, with 1.31 to 1.49 of the two CPUs in use.
- **At 1 s the queue bounds every commit** with 500 and 1,000 pods, as R4-M has it: 113 to 116 scrapes a second, and record ages with medians of 2.7 to 6.5 s and 99th percentiles of 15 to 41 s, whatever the commit.
- **The heap after a collection at 1 s** is 85 to 88 KB a pod above the base's with 500 and 1,000 pods, for the variant and the head alike: 224.7 MB against 137.6 MB at the head with 1,000 idle pods. `HeapInuse` is 104 to 197 KB a pod above the base's.
- **Worse than hoped:** at 1 s under the replayed load the head saves 5 to 10 % of a scrape's CPU. An unchanged scrape takes 8 to 12 % more CPU at the head than at the simpler variant. After the warm-up of 60 s, six of the 45 rounds with 1,000 pods at 1 s still have reads that found a pod without a record, at most 1.5 % of a round's reads, where R4-M's estimate was fewer than one pod in a thousand; the rounds are counted as they are.

**Checked:** a script that shares no code with the harness computed every cell of the table again from `raw.jsonl`, 1,026 cells and 684 ratios, and none differs (`runs/pr3818-4/verify-m2/`). No fetch failed, no slot was late and no steal was read in any record. No placed file holds a private string or an address.

**Next.** The cluster comparison at the round's head `e87ba821` (R4-I).

## 2026-12-24 — #3993, first review round: a single scrape at the round's head and with the simpler variant

Two more runs on the same GCP n2-standard-8, go1.22.6, ten rounds each, with the bundles made at `f91eba3`. Both finished ok, their imports' checks passed, and they are placed (`d9640f9`, `c019ffc`).

- `pr41`, from 15:27Z to 15:36Z: the base `09b0f620` against the round's head `e87ba821` (R4-I), in `results/scrape/pr41/`.
- `pr42`, from 15:36Z to 15:44Z: the base against the simpler variant `f2bd73d6` (R4-G), in `results/scrape/pr42/`.

A scrape at 1 CPU, in µs, each against its run's base:

| Body | Base | Round's head, by family | Simpler variant, the whole text |
|---|---|---|---|
| `BenchmarkPodMetricsScrape`, unchanged | 1,641.3 | 569.8, −65.28 % | 513.9, −68.73 % |
| `generating`, 13.02 % of the read bytes | 1,658.4 | 729.3, −56.03 % | 1,687, +2.18 % |
| `request_end`, 83.12 % | 1,646 | 1,519, −7.70 % | 1,676, +1.93 % |
| `all` | 1,646 | 1,706, +3.64 % | 1,681, +2.13 % |

- **The round's head against the first commit:** `pr4` had −64.80 % for an unchanged scrape and −55.13 %, −7.40 % and +4.66 % for the three patterns. The round changes little, and nothing for the worse.
- **The simpler variant** is 10 % faster than the round's head when nothing changed and saves nothing once a family has changed: it is then 2 % slower than the base, with 9 % more bytes.
- **The memory of a kept scrape:** 104,203 B at the round's head and 101,964 B for the simpler variant.

**Checked:** no placed file of either run holds a private string or an address.

**Running** since 15:49Z: the loop at 100, 500 and 1,000 pods for the base, the simpler variant and the round's head (`runs/rf-scrape-bundle-pr41-m2.tar.gz`), about 175 minutes.

## 2026-12-24 — #3993, first review round: the bound stays 256 KiB

Chosen on 2026-12-24 at about 15:23Z: R4-O (a). The bound keeps every pod that the comparison measured, and a smaller one would lower nothing for a pod of one engine. So the round's commit `e87ba821` is its final head.

**Next.** The runs that remain, with `e87ba821` as the head: the base against it, the base against the simpler variant `f2bd73d6`, and the loop at 100, 500 and 1,000 pods for the three.

## 2026-12-24 — #3993, first review round: the comparison of bounds ran

The first run of the round, R4-L: the bundle `pr43`, made at `a67d00a`, with the pull request's base `09b0f620` and the variant `aff5f10a` (`bench/make-scrape-bundle.sh pr pr43 <base> <variant> <fork url> --head-bench pkg/cache/pod_metrics_scrape_bound_benchmark_test.go BenchmarkPodMetricsScrapeBound`). On a GCP n2-standard-8, four CPUs online, one thread a core, go1.22.6, from 14:52Z to 15:12Z, finished ok. The import's checks passed and the result is placed in `results/scrape/pr43/` (`c47fea2`).

**The benchmark of the bounds,** at the variant, 1 CPU, ten rounds, medians (`m1-compare-BenchmarkPodMetricsScrapeBound-modes.txt`). A scrape of an unchanged body, in ms:

| Engines | Read lines | Cache closed | 64 KiB | 128 KiB | 256 KiB | Heap of a kept scrape |
|---|---|---|---|---|---|---|
| 1 | 35.3 KiB | 1.615 | 0.562 | 0.564 | 0.565 | 94.7 KiB |
| 2 | 63.7 KiB | 2.632 | 0.739 | 0.737 | 0.737 | 165.1 KiB |
| 4 | 120.3 KiB | 4.511 | 4.542, not kept | 0.951 | 0.956 | 305.3 KiB |
| 8 | 233.6 KiB | 8.292 | 8.299, not kept | 8.317, not kept | 1.363 | 581.0 KiB |

- A bound changes nothing for a pod within it, and a pod over it gets nothing: its scrape takes what it takes with the cache closed.
- The saving grows with the pod, from 65 % of an unchanged scrape for one engine to 84 % for eight. In the pattern `request_end` it is 8 % to 12 %.
- The heap figures are for the families the worker reads, so one engine keeps 94.7 KiB here, where the pull request's memory benchmark has 104 KB for two families more.

**The bundle's first benchmark,** the base against the variant on upstream's sample: 1,607.2 µs against 561.5 µs at 1 CPU, 65.06 % less, as `pr4` had it for the first commit (64.80 %).

**Checked:** the medians were computed again from `raw-BenchmarkPodMetricsScrapeBound.txt`, 44 sub-benchmarks of ten rounds each, and agree with the placed table. No placed file, the profiles decompressed included, holds a private string or one of the machine's addresses.

**Proposed** in section 5.24 as R4-O: the bound stays 256 KiB, which keeps every measured pod; 128 KiB is the smallest of the three that keeps four engines, by 6 %.

**Next.** The choice of R4-O; then the base against the final head, the base against the simpler variant, and the loop at 100, 500 and 1,000 pods.

## 2026-12-24 — #3993, first review round: the round's commit and the two variants are in the fork

Three commits, made and pushed to the fork on 2026-12-24 at about 14:22Z, on branches outside the pull request. The pull request's branch is still at `f7cc36a8`: it gets the round's commit in the round's one push, after the measurements.

- `e87ba821`, the round (R4-A to R4-E), on `f7cc36a8`: five files, +344 −26, tree `b9abeb88…`.
- `f2bd73d6`, the simpler approach for measuring, on `e87ba821`: three files, +119 −243, tree `351a5624…`.
- `aff5f10a`, the settable bound and its benchmark for measuring, on `e87ba821`: two files, +264 −1, tree `c7567cdf…`.

**Checked** with `git log` and `git show` in the fork and through `gh api`: each tree is the one a rehearsal in a scratch repository gave (`runs/pr3818-4/rehearsal-trees.txt`), and the rehearsal's files equal the directories that were built and tested; each message is the prepared text with one sign-off, no issue number and no other trailer; the fork has the three branches at these commits. At 14:23Z the pull request and the issue had no new reference and no new comment.

**Upstream** at 14:20Z: main is at `ace7b1ed`, three commits past the pull request's base. They change documentation, `pkg/controller/stormservice` and `pkg/plugins/gateway/algorithms/prefixcache`, none of this change's files. `CONTRIBUTING.md`, `AGENTS.md`, `CLAUDE.md`, the pull-request template, the issue templates and `test/README.md` are the blobs read before.

**Next.** The runs on a rented machine: the bounds first, then the value of the bound, then the rest at the final head.

## 2026-12-24 — #3993, first review round: the warm-up at 1 s is built

R4-M (b) is in the runner (`2707678`): a case's warm-up is 5 s, but at 1,000 ms 30 s with 500 pods and 60 s with 1,000. The settings line states the rule, the import checks each record's warm-up against it, and a case has 3 minutes. A full run is now about 160 minutes.

- **A laptop smoke with the run's warm-ups,** no result (`runs/pr3818-4/t8/smoke7.log`): 1,000 ms, the idle workload, one round, the three commits. With 500 and with 1,000 pods each commit made 116 scrapes a second, 23 % and 12 % of the target. After the warm-up no read found a pod without a record, but for one commit at 1,000 pods: 58 of 150,000 reads.
- **The bundle for the bounds on the pull request's base** (R4-N (a)) went through the maker, the runner, the import and the table in a laptop smoke (`runs/pr3818-4/t8/smoke8.log`). Its command line needs no tool change.
- **Checks.** The suite passes: 2,227 passed, 1 skipped. The placed tables of M2 and of `pr4` are made again byte for byte.
- **Upstream** at 13:28Z: main is one commit past `530ac167`, at `ace7b1ed` (#3998), which changes two files under `pkg/controller/stormservice` and none of this change's. The pull request has no new comment.

**Not run.** Anything on Linux or on a rented machine; the rule with the replay and the completing workloads.

**Next.** The commits in the fork: the round's, and the two variants on branches outside the pull request. Then the runs.

## 2026-12-24 — #3993, first review round: the warm-up at 1 s and the base of the bundle for the bounds

Chosen on 2026-12-24 at about 13:25Z, each as section 5.24 recommends:

- R4-M (b): the default queue stays, and at 1 s the cases with 500 and 1,000 pods get a warm-up of 30 s and 60 s, so that every pod has been scraped before the window. These cases compare what a scrape costs, not the scrapes a second. The reply corrects the plan's sentence that both commits keep up at 1 s.
- R4-N (a): the bundle for the bounds has the pull request's base `09b0f620` as its base.

The runner has a warm-up of 5 s for every case, so R4-M (b) is not built yet.

**Next.** The warm-up in the runner; the commits in the fork; the runs.

## 2026-12-23 — #3993, first review round: the variants and the measuring tools are built

Built on 2026-12-24 (UTC), on the round's tree and in this repository.

- **The simpler approach** (R4-G), `runs/pr3818-4/whole.patch` (sha256 `f9abc35e…`, against the round's tree): the cache keeps the filtered text of the last scrape that parsed and its parse, and a scrape with the same filtered text gets that parse. Its code outside the tests is +108 −8 against the base, where the round's is +232 −17.
- **The variant for the bounds** (R4-L), `runs/pr3818-4/bound.patch` (sha256 `f3af1376…`): the bound as a variable with a function that sets it, and `BenchmarkPodMetricsScrapeBound` with 44 sub-benchmarks: the sample with 1, 2, 4 and 8 engines, a closed cache and the three bounds, two patterns, and the heap of a kept scrape.
- **The measuring tools** (`37282ae`, `1ec7197`): a bundle for three commits, `m2pr`; the loop test's settings for the interval and for a workload, with the window's allocations, the figures of a scrape and the heap after a collection; the fake engine's three workloads from the capture; the runner, the import and the table. A full run is 270 cases, about 100 minutes.
- **Checks.** The suite passes with the tools: 2,218 passed, 1 skipped. Both variants' trees pass the four package groups plain and under `-race`. The placed tables of M2 and of `pr4` are made again byte for byte. The second check of the variants and of the tools is in `runs/pr3818-4/verify-6b/` and in section 5.24, "As built".

**Found by the build: at 1 s the queue bounds the loop.** R4-H says that at 1 s both commits keep up. With the default ten workers and queue of 100, a tick starts about 110 to 130 scrapes (`pkg/cache/cache_metrics.go:337`, `:382` at `09b0f620`), so at 500 and 1,000 pods no commit reaches its target, whatever the CPU. In a laptop smoke, which is no result, 1,000 pods at 1 s had 128 to 129 scrapes a second for each of the three commits, and more than a third of the window's reads found a pod that had not been scraped yet (`runs/pr3818-4/t7/smoke-scale/smoke-scale.log`). The plan posted in the thread has the same wrong sentence.

**Found in the checks: two sets of families.** The pull request's memory benchmark reads 28 of the sample's families, 38,609 bytes, and the worker 26, 36,190 bytes (`runs/pr3818-4/verify-6b/family-sets.log`). So the 104 KB a pod of the pull request's text is the kept scrape of two families more than a gateway reads.

**Proposed** in section 5.24: R4-M, a warm-up at 1 s in which every pod is scraped first, 30 s at 500 pods and 60 s at 1,000, with the default queue; and R4-N, the pull request's base as the base of the bundle for the bounds, because the machine fetches a base from upstream and the round's head is not there before the push.

**Not run.** Nothing on Linux or on a rented machine. The loop ran on the laptop with 8 pods in every case, and with 100 and 1,000 pods for one workload at 1 s.

**Next.** The choices of R4-M and R4-N; the commits in the fork; the runs.

## 2026-12-23 — #3993, first review round: two more choices

Chosen on 2026-12-24 at about 01:45Z, each as section 5.24 recommends:

- R4-K (a): a scrape over the bound that fails to parse leaves the kept scrape as it was, which is what is built.
- R4-L (a): the three bounds are compared by one benchmark of a pod's scrape, in a variant outside the pull request that has the bound as a variable, on the sample written with 1, 2, 4 and 8 engines. The bound's value is chosen after that benchmark has run.

**Next.** The two variants, the simpler approach of R4-G and the one for the bounds, and the measuring tools of R4-H.

## 2026-12-23 — #3993, first review round: the plan is answered, and three bounds are to be compared

The maintainer answered the plan on 2026-12-24 at 00:24Z (`runs/pr3818-4/review-round-1/answer-to-plan.md`, read at 00:47Z).

- Go ahead with the proposed changes and benchmarks; the handling of a deletion and the comparison with the simpler approach "sound good".
- The reference copies of the first two changes leave in a test-only pull request of their own, as P4-F (b) has it.
- **New:** before 256 KiB is settled, 64, 128 and 256 KiB are to be compared on scrapes of several sizes, "including multi-engine or higher-cardinality payloads": the share of scrapes that go past the cache, the CPU of a scrape and the heap kept for a pod. He prefers the smallest bound that keeps most of the saving.

**What the sample says about it** (a laptop probe, no result; `runs/pr3818-4/verify-5b/engine-sizes.log`). The sample is one engine and has 35.3 KiB of read lines. Written with the series of more engines, as a data-parallel vLLM server writes them (`pkg/metrics/engine_series.go:26` to `:28` at `f7cc36a8`), it has 63.7 KiB with two engines, 120.3 KiB with four and 233.6 KiB with eight. So the three bounds hold two, four and eight engines of this sample, the first with 340 bytes to spare.

**Proposed** in section 5.24 as R4-L: one benchmark of a pod's scrape, outside the pull request, with the bound as a variable, for the sample with 1, 2, 4 and 8 engines and each of the three bounds. The value of R4-A is open until it has run. With 64 or with 128 KiB as the constant the cache's tests pass unchanged (`runs/pr3818-4/verify-5b/bound-64-128.log`).

**Upstream** at 00:47Z: main is still `530ac167`, and the pull request is open at `f7cc36a8` with no new review.

**Next.** The choice of R4-L.

## 2026-12-23 — #3993, first review round: the code and its tests are built

The answer of R4-J was posted in the thread on 2026-12-23 at 22:26Z (`runs/pr3818-4/review-round-1/reply-1-posted.md`). R4-A to R4-E are built on an export of the head `f7cc36a8`: `runs/pr3818-4/pr4-round1.patch`, sha256 `846c842a…`, five files, +344 −26. Section 5.24 has it under "As built" in the round's part.

- **The code** is `pkg/metrics/family_filter.go` (+61 −14) and three lines in `pkg/cache/informers.go`: the bound `maxKeptScrapeLines` of 256 KiB; `Close` and `HasKeptScrape` on `ScrapeCache`, with both stores as compare-and-swaps against the kept scrape that `parseFamilies` loads before it reads the body; no new kept scrape when nothing changed; one loop over the blocks; and the call of `Close` in `deletePodLocked`.
- **The tests:** three new ones, for the bound, for a fetch in flight when its cache is closed, and for a scrape in flight when its pod is deleted or replaced. The table of sequences states for every step whether the kept scrape is the object it was. The benchmark's line loop takes a last line without a newline, and the benchmark requires the sample to end with one.
- **An existing test changed.** With R4-C, `TestParseFamiliesWithCacheOnRandomText` counted 213 repeated texts where it requires more than 240 of itself; no requirement on a result failed. Its bookkeeping noted the last text only when the kept object had changed. It now notes it after every parse, and the count is 275, where it was 558 at `f7cc36a8`. The threshold is unchanged.
- **The build's checks** (`runs/pr3818-4/checks-5.log`, `fuzz-round1.log`, `lint-5.log`, `verify-5/run-round1.log`): the four package groups pass plain and under `-race`; ten minutes of fuzzing, 8,330,695 executions, find no failing input; `golangci-lint` v2.13.1 under Go 1.22 reports no issue, after its one finding in the new test of `pkg/cache` was taken (`pod.Pod.DeepCopy()` became `pod.DeepCopy()`). Of 37 deliberate bugs, the 22 of the build and 15 for the round, 35 fail a test in both of two runs.
- **Two deliberate bugs fail no test.** An unchanged family parsed again changes the work only, as before: in a laptop smoke a scrape of an unchanged body makes 2,480 allocations without the bug and 12,359 with it. An empty kept scrape stored by a first scrape without a read family changes no result.
- **Not shown.** The test in `pkg/cache` removes the pod before the scrape has loaded the kept scrape, so there the closed cache stops the scrape and not the compare-and-swap. The test in `pkg/metrics` reaches the swap: a plain store in its place fails that test and no other.
- **Checked a second time** (`runs/pr3818-4/verify-5b/`, on 2026-12-24 from 00:41Z to 00:53Z): the patch applied to a new export of `f7cc36a8` gives the built tree; 36 package results pass plain and 36 under `-race`, with no data race; the new and changed tests pass 20 times plain and 5 times under `-race`; `go doc -all` shows `Close` and `HasKeptScrape` as the only new names; twelve other deliberate bugs each fail a test; three minutes of fuzzing, 1,807,354 executions, find no failing input; and a last line without a newline goes through the line loop, where the head's loop runs into the test's timeout. The linter was not run a second time. All of it ran on `darwin/arm64`.
- **One case had been left open** and is proposed in section 5.24 as R4-K: a scrape over the bound that fails to parse. As built it leaves the kept scrape, by the issue's rule that the cache is updated only from a successful parse.

**Next.** The choice of R4-K; the round's commit; the variant and the measuring tools.

## 2026-12-23 — #3993, first review round: the choices

Chosen on 2026-12-23, each as section 5.24 recommends ("The first review round"):

- R4-A: a constant bound of 256 KiB on the bytes of a scrape's read lines. A scrape over it is parsed without reuse, nothing is kept, and the cache is emptied.
- R4-B: `ScrapeCache` gets a method that closes it for good, called where the store removes a pod's object, and a scrape stores its next kept scrape with a compare-and-swap.
- R4-C, R4-D and R4-E as the review asks: no new kept scrape when nothing changed, one loop over the blocks, and a line loop that cannot hang.
- R4-F: the bot's suggestion is not taken.
- R4-G: the simpler approach is built as a variant outside the pull request and measured beside the base and the head.
- R4-H: M2's loop test at 100, 500 and 1,000 pods, at 50 ms and at 1 s, with three workloads: idle, the capture's load phase in real time, and a finished request before every scrape.
- R4-I: every part of the evidence again at the round's commit.
- R4-J: a short answer in the thread before the build, with the bound's value and the plan of the measurement.

Nothing is built yet.

**Next.** The answer in the thread; the build of the round's code, of the variant and of the measuring tools.

## 2026-12-23 — #3993, first review round: what is asked

The pull request was reviewed eight minutes after it was opened, and changes are requested (`runs/pr3818-4/review-round-1/reviews.md`, read at 22:07Z and again at 22:14Z).

- **Asked first:** a bound on a pod's kept scrape, with an oversized scrape parsed and not kept; and the kept scrape released when its pod is deleted or replaced, also against a scrape in flight.
- **Asked second:** no new kept scrape when nothing changed; and a benchmark of a simpler approach, one comparison of the whole filtered text.
- **Validation:** CPU, live heap and allocations before and after at 100, 500 and 1,000 pods, idle and busy.
- **A second comment, non-blocking:** the changing benchmark's line loop hangs on a sample without a last newline, and the two loops over the blocks can be one.
- **A bot's suggestion** for `addLine` was measured, and it makes the function worse: 1 allocation for a block of 40 lines as it is, 40 as suggested (`runs/pr3818-4/review-round-1/bot-suggestion/`, go1.22.6).

Two of the points take back what section 5.24 had chosen: a kept scrape without a bound, and a deleted pod's kept scrape left to the store's grace period. The benchmark that is asked for is option (b) of P4-A. Neither comment names the reference copies of the first two changes.

**The checks** at 22:14Z: all had passed but the installation tests, which were running. The lint and unit tests are among those that passed; the entries below had the linter under Go 1.22 only, and upstream's check lints with its own version. The issue has its line that links the pull request, posted at 22:06Z.

**Proposed** in section 5.24, "The first review round": R4-A to R4-J, with their options. Nothing is chosen and nothing is built.

**Next.** The choices.

## 2026-12-23 — #3818, fourth change: the pull request is open, vllm-project/aibrix#3993

Opened on 2026-12-23 at 21:52Z, ready for review, from `f7cc36a8` on `09b0f620`: two commits, eight files, +1,266 −17. The text says "Part of #3818 (change 4 of 4)" and carries the two comparisons of `results/scrape/pr4/` and the table of `results/gateway-export/pr4/`. It states what the issue had not: the worst case, in which a scrape takes 4.66 % longer; the memory of a kept scrape; that a deleted pod's kept scrape goes a minute or more late; and that the ModelClaim path is not covered. It says that the reference copies in the tests of the first two changes would leave in a test-only pull request after this one.

**The text as posted** is `runs/pr3818-4/pr-description.md` with its two boxes ticked. One sentence left the draft before it was posted: the one that set the tests beside the issue's words "against a copy of the current code". The text still says what every comparison is made with, the parse without a kept scrape.

**Upstream main had moved** by two commits since the base, to `530ac167`: #3990, which changes documentation, and #3954, which changes `pkg/plugins/gateway/algorithms/prefixcache/preble.go` and its test. Neither touches a file of this change, another file under `pkg/metrics` or `pkg/cache`, or a rule file, and the rule files are those read before the second commit. The branch was not rebased: its head is the commit the cluster comparison ran at.

**Read at 21:53Z.** The DCO check had passed. The Go lint and unit tests, the Go integration tests, the installation tests, the installation smoke and the Envoy contracts were running. The repository's workflow "AIBrix Bot" ended in `startup_failure`, as on the three pull requests before; so did the nine other runs for pull requests among its last twelve. The pull request has no label, and a review is requested from one maintainer.

**Records.** The README's status line and contribution table, the blog draft's state paragraph and section 5.24 of `docs/design.md` name the pull request. The README's results table has no row for this change.

**Next.** The checks and the review.

## 2026-12-23 — #3818, fourth change: the deliberate bugs on the final tree, and the numbers of the text

- **The 22 deliberate bugs of the build ran again on the tree of `f7cc36a8`,** twice, with the fuzz target's seeds among the tests (`runs/pr3818-4/verify-4b/run-final.log` and `run-final-2.log`; the build's runner with the target's name added to its list). 20 fail a test in both runs, and each fails the same tests in both. The two that change only the work fail none, as before. The seeds of the fuzz target fail for ten of the 20.
- **Two things are not the same on every run.** The test in `pkg/cache` failed for the kept lines stored as a view of the scrape buffer in the build's run (the entry on that test, below) and in neither of these two: whether a pooled buffer is used again in time is not fixed. The six tests of `pkg/metrics` that fail for that bug fail in all three. And for the returned family object also being kept, the race detector reports a data race in one of the two runs, while the tests fail in both.
- **`runs/pr3818-4/work` is the tree of `f7cc36a8`:** its 3,172 files compared blob by blob, none missing, differing or extra. So what was checked there is checked for the head. `make licensecheck` passes on it.
- **The numbers of the pull request's text** (`runs/pr3818-4/pr-description.md`) are checked by a script against the placed results, the session's files, the logs and the fork's files at the head: 68 checks pass (`runs/pr3818-4/verify-4b/check-description.py`). The two blocks of `benchstat` are the placed files byte for byte, the evidence rows are the rows of `results/gateway-export/pr4/table.md`, and no number of the prose is left without a check.
- **Upstream** at 21:24Z: main is still `09b0f620`, and #3818 is open with `triage/accepted` and no new comment.

**Next.** The text is read and explained back; then the pull request.

## 2026-12-23 — #3818, fourth change: the cluster comparison passed

Part 5 of the evidence of section 5.24 (P4-E), by the protocol of section 5.20: the gateway built from the base `09b0f620` and the one built from the branch's head `f7cc36a8`, one after the other on the same engines. The result is `results/gateway-export/pr4/`.

**The run**, on 2026-12-23 from 21:05Z to 21:07Z, in one session (`runs/gwexport-6`), with no repeat and every command at exit 0. The harness was at `1f17764`. The node had been started at 21:02Z and was stopped at 21:07Z.

1. The engines were recreated as `cluster/vllm/vllm.yaml` has them: two new pods, restart count 0.
2. S0 under the base's image, then under the head's: 235 histogram lines for each engine pod and no percentile line, both times.
3. 20 requests with `random`, all 200, 14 served by one engine and 6 by the other. The engines' histogram lines stayed unchanged for 10 s after 10.6 s.
4. S1 under the head's image, then under the base's: 241 histogram lines and 36 percentile lines for each engine pod, both times. The head's gateway pod was the one of S0, so its kept scrapes had gone through the requests.
5. The gateway was set back to the pinned commit's image, and the node was stopped.

**The result.** Both states are valid and neither has a difference. The two reductions of S0 are byte-identical: 470 lines in 11 families, every value 0. So are the two of S1: 554 lines in 12 families, 72 of them percentile lines, 503 with a value other than 0.

**Checked a second time** from the session's pages, with a script that shares no code with the harness: each of the four reductions it makes is the placed file, line for line; the engine pods are the same two, by UID, in the four readings, with no restart; each reading's gateway pod ran the local image of its tag.

**Images.** The base's is `sha256:4204c85e…`, built on 2026-12-23 at 16:50Z. The head's is `sha256:4bad4122…`, built at 20:58Z from `f7cc36a8`. Its 18 layers are those of the image of `457177cf`, and the gateway binary in the two is one file (sha256 `40eeb64a…`): the second commit changes a test file only. Under `pkg/metrics` the head's binary has twelve names that the base's lacks: `ScrapeCache`, `keptScrape`, `keptFamily`, `familyBlock`, `shareFamily`, `lastLineTerminated`, the `addLine`, `keepFamily` and `parseReusing` of `familyLineFilter`, and the fetcher's `FetchAllTypedMetricsWithCache` and `fetchMetricsFromURLWithCache` with its closure. The base's has one that the head's lacks, the closure of `fetchMetricsFromURL`.

**Outside of the protocol,** read from the session's pages as on 2026-12-22: in S0 the engine pods' other series, 16 gauge lines and 12 counter lines, are the same under both images with their values. In S1 the 30 series that both pages have differ in the two pods' drain-rate gauge only, and the head's page has 21 lines more of the gateway's own request metrics: its pod routed the requests.

**What it does not show.** That a scrape reused a kept parse: no line of the page says so. The benchmarks show the reuse (the entry on the measurement, below); this comparison shows that the head exports what the base exports.

**The cluster** is the one of 2026-12-21: AIBrix installed from `1d3b1b00`, engines `vllm/vllm-openai-cpu:v0.34.0-arm64`.

**Next.** The text of the pull request.

## 2026-12-23 — #3818, fourth change: the cluster comparison takes the second commit as its head

The comparison of section 5.24, P4-E, part 5 runs with `09b0f620` as its base and `f7cc36a8` as its head, with an image built from that commit. The pull-request template asks for the cluster run "from the PR head" and for the "PR head SHA and image tag" (`.github/PULL_REQUEST_TEMPLATE.md:37` and `:56` at `09b0f620`), and the head is the second commit since the entry below. The other option was the image of `457177cf`, which is built: no new image, and a sentence in the text that the head adds a test file only. The measurement stays the one at `457177cf`.

**Next.** The image of `f7cc36a8`, then the comparison.

## 2026-12-23 — #3818, fourth change: the fuzz target is the branch's second commit

- **The commit** is `f7cc36a8`, made on 2026-12-23 at 20:45Z on `457177cf`. It adds the 56 lines of `FuzzParseFamiliesWithCache` to `pkg/metrics/family_reuse_test.go` and changes no other file. Its tree is `49444c96…`: the tree that `runs/pr3818-4/pr4-fuzz.patch` (sha256 `b476203f…`) gave on a new export of `457177cf`, and the one the checks of the entry below ran on. The message is `runs/pr3818-4/commit-message-fuzz.txt` with one sign-off, and no other trailer.
- **On the fork.** The branch was pushed, and GitHub shows it at `f7cc36a8`, one commit and that one file ahead of `457177cf`. No pull request is open for it.
- **#3818's timeline has a reference to this commit.** GitHub added it at 20:45:37Z, with the push: the message says "Part of #3818". The entry on the first commit, below, said that this line becomes a reference when a pull request is opened from the branch. That was wrong: this push made one with no pull request open. The first commit, pushed with the new branch, has none to this day. `f93b2311`, pushed onto the branch of the first pull request on 2026-12-12, has one since that push.
- **Upstream** at 20:47Z: main is still `09b0f620`. `CONTRIBUTING.md`, `AGENTS.md`, `CLAUDE.md` and `.github/PULL_REQUEST_TEMPLATE.md` there are the fork's files at `09b0f620`, blob for blob; they were read again before the commit. #3818 is open and carries `triage/accepted`.
- **Where the evidence stands.** The measurement ran at `457177cf`. The second commit changes a `_test.go` file only, and such a file is not in the gateway's binary. The pull-request template asks for a cluster run "from the PR head" and for the "PR head SHA and image tag" (`.github/PULL_REQUEST_TEMPLATE.md:37` and `:56` at `09b0f620`). The head is `f7cc36a8` now; the images in local Docker are those of `09b0f620` and `457177cf`.

**Next.** The cluster comparison (section 5.24, P4-E, part 5), which has not run.

## 2026-12-23 — #3818, fourth change: the fuzz target, built and checked

`FuzzParseFamiliesWithCache` is built on the tree of `457177cf`: 56 added lines in `pkg/metrics/family_reuse_test.go`, and no line of the code changes (`runs/pr3818-4/pr4-fuzz.patch`, sha256 `b476203f…`). It is not in the fork yet.

**What it does.** Its inputs are two texts and sixteen bits that choose the read set. It puts the first text, the first again, the second and the first again through one cache. At each step it requires:

- what the parse without a cache returns, the families or the error;
- after a step that failed, the kept scrape that was there before;
- for a family that is returned and kept, another object than the kept one;
- for every kept family, a new parse of its kept lines.

**A first version had seeds that missed their point.** It could read only the fifteen names of the test on generated text, and two of its seven seeds were about families outside them.

- The seed with a malformed line had it in `b_total`, which was not among the names: the line was blanked with its family and no step failed.
- The two-engine text has four families, none of them among the names: nothing was kept and nothing reused.
- A third seed, for the path without a cache, held two texts without a last newline. Such a text fails to parse, so every step failed.

The first version still caught the three deliberate bugs tried on it, one of them only through the fuzzing, after about 1 s. `b_total` is the sixteenth name now, the seeds are written for the names, and each was traced step by step: the third step of the malformed seed fails, and its fourth step reuses all three families of the second.

**Fuzzing.** On the laptop, 10 workers, from an empty corpus each time.

- The built version: 10 minutes, 8,277,646 executions, no failing input.
- The first version: two runs of 10 minutes, 8,390,730 and 8,194,277 executions, none.
- Checked a second time on a new export: 3 minutes, 2,472,642 executions, none.

**Deliberate bugs.**

- Five of the build's fail on the seeds: only the length compared; a changed family's new lines kept with its old parse; a blanked line losing its newline; the kept family object itself returned; the kept scrape replaced after a failed parse.
- One that no seed has: a family with fewer lines than kept is taken as unchanged. The seeds pass. The fuzzing finds it within 3 s and cuts the input down to a family declared without a series, then with one, then without again: the last step returns the kept family where the parse without a cache returns none.

**What it does not show.** Nothing in it requires that a family is reused, so a cache that reused nothing would pass it; the table of sequences states the reuse step by step. It runs no merge and no conversion.

**Checked a second time** on a new export of `457177cf`: the patch applies in a repository of its own and gives the built tree; the tests of the four package groups pass plain and under `-race`; the linter finds nothing on empty caches. The linter ran under Go 1.22, and upstream's CI lints with Go 1.26.

**Next.** The second commit in the fork; then the cluster comparison.

## 2026-12-23 — #3818, fourth change: checked against the issue's own words; a fuzz target was missing

The issue's text says what its four changes keep and how each is shown, and what the fourth must keep. Each point was set beside what is built at `457177cf`.

**Holds.**

- The scrape result is the same: the table of 13 sequences, the 600 chains of generated text, the comparison through the fetcher, and the capture's 2,400 scrapes.
- The cache's records and their timestamps: nothing after the parse changed, and the test in `pkg/cache` requires every record stored again with its value after each scrape.
- `-race`: the 36 packages pass under it, and one test runs two scrapes on one cache.
- The benchmark before and after: `results/scrape/pr4/`.
- For the fourth change: only families byte-identical to the pod's last scrape are reused; conversion, records and export run on every scrape; a bad response gives the same error and line; the kept scrape is replaced only after a parse that succeeded.

**Holds with a remark.**

- "Differential tests against a copy of the current code": the tests are differential, and they hold no copy. The reference is the parse without a kept scrape, which stays in the code. The review of #3973 asked for tests without copies of old code. The pull request's text says so.
- "Dropped on pod deletion or IP change": at once for an update, which a new IP is; a minute or more late for a delete (section 5.24, "As built"). The pull request's text says so.
- "The exported series identical": the export's code is unchanged and gets the same values. The cluster comparison, which shows it on a cluster, has not run.

**Did not hold: fuzzing.** The issue names fuzzing beside the differential tests. Section 5.24's list of tests left it out, the build's brief followed that list, and nothing was fuzzed. The chains of generated text come from a fixed seed, which is the same input on every run. Chosen on 2026-12-23: a fuzz target is added. It takes two texts and a read set, puts them through one cache, and requires what the parse without a cache returns. It changes the test file only, so it becomes a second commit on `457177cf`, and the measurement stands for the code.

**Next.** The fuzz target and its run; then the cluster comparison.

## 2026-12-23 — #3818, fourth change: the worst case goes into the pull request as it is

P4-G of `docs/design.md`, section 5.24, is chosen: (a).

- **The case.** With every read family changed in every scrape, a scrape is 4.66 % slower at the head and allocates 9.97 % more (`results/scrape/pr4/`). Section 5.24 had this discussed before a pull request.
- **Chosen.** The change stays as it is, without a guard that stops the comparison for a pod whose scrapes reuse nothing. The pull request's text has to state the worst case: the row of the table, where the time and the bytes go, and that no scrape of the capture was in that state.
- **Not taken.** A guard first, which would add state and logic and have the tests, the measurement and the cluster comparison run again; a question on the issue first.

**Next.** The cluster comparison; then the pull request's text.

## 2026-12-23 — Correction to the entry below on the measurement

The entry says that 11 of the sample's 26 read families did not change at all under the capture's load. That is wrong. Eleven is the number of read families outside the `request_end` pattern, and four of those changed in the capture when a request started: the two prefix-cache counters, the prompt tokens and the time to the first token. What the capture shows (`results/scrape/m4-20865462-2/table.md`, and the count of 2026-12-22 on its sha256 values): the most that changed between two scrapes was 15 families, in 94 of the 1,199 pairs, and five families, with 8.8 % of the read bytes, never changed under its load. So no scrape of the capture was in the state of the `all` pattern, which is what the sentence was there to say. Section 5.24 has the corrected sentence.

## 2026-12-23 — #3818, fourth change: the measurement

P4-E of `docs/design.md`, section 5.24, parts 1 to 4. The result is `results/scrape/pr4/` (`7fbf88e`).

**The run**, on 2026-12-23 from 16:37:58Z to 16:48:39Z, finished ok. A new GCP `n2-standard-8` in `us-central1-a`: Intel Ice Lake, 4 CPUs online, one thread per core, 31.4 GiB, Debian 12, kernel `6.1.0-59-cloud-amd64`, go1.22.6. The bundle was made at `483b0ba`. The base `09b0f620` came from upstream and the head `457177cf` from the fork. It is the first run of the new code of the machine's script and of the runner on Linux: the two `pkg/cache` binaries were built first, then the second benchmark's two, then the head's for the memory; 10 rounds of each of the three followed, with the two profiles after the first.

**Upstream's benchmark,** whose body never changes: 1,704.3 µs to 600.0 µs at one CPU (−64.80 %), −59.91 % at 2 and −59.16 % at 4; bytes −70.8 %; allocations 12,294 to 2,387 (−80.58 %). n = 10, every p = 0.000.

**The benchmark with a changing body,** at one CPU, n = 10, every p = 0.000:

| Pattern | Read bytes that change | Time | Bytes | Allocations |
|---|---:|---:|---:|---:|
| `unchanged` | 0 % | −65.01 % | −70.77 % | −80.58 % |
| `generating` | 13.02 % | −55.13 % | −60.40 % | −69.97 % |
| `request_end` | 83.12 % | −7.40 % | −2.71 % | −11.94 % |
| `all` | 100 % | +4.66 % | +9.97 % | +0.70 % |

**The worst case is slower,** as the smokes said it might be: 1,701.3 µs to 1,780.5 µs, 79 µs a scrape, with every round of the head (1,771.9 to 1,789.1 µs) above every round of the base (1,688.9 to 1,712.1 µs). Section 5.24 has this discussed before a pull request is opened. No engine was seen in that state: of the sample's 26 read families, 11 did not change at all under the capture's load.

**The memory of a kept scrape:** 104,201.5 bytes of heap objects (104,194 to 104,214 over the 10 results), and 221,402.5 bytes of heap spans (216,487 to 232,216). The estimate was less than 360 KiB.

**The profiles** of upstream's benchmark, 7,442 CPU samples under the worker at the base and 6,449 at the head: `parseFamilies` 76.10 % to 34.80 %, the library's parser 67.78 % to 5.66 %, the filter's pass over the lines 7.86 % to 24.02 %.

**Checked on the result.**

- The import passed, and its table regenerates byte for byte.
- Medians, changes and ranges computed again from the raw files, without `benchstat` and without the harness, give the figures above.
- The machine was idle before the rounds; all 21 recorded states of the base's run and all 31 of the head's have 0 steal ticks and no apt or dpkg process.
- No placed file holds one of 19 private strings, this run's addresses among them, in its text or in a profile unpacked. The generic search finds only the `@` of module paths in the profiles.

**The images for the cluster comparison** are built, both `linux/arm64` with go1.22.12: the base's `sha256:4204c85e…` and the head's `sha256:07fb781e…`. Under `pkg/metrics` the head's binary has 165 names where the base's has 154: the twelve of the change more, and one closure fewer, which moved into a new function.

**Next.** What to do about the worst case; then the cluster comparison.

## 2026-12-23 — #3818, fourth change: the commit in the fork

- **The commit** is `457177cf`, made on 2026-12-23 at 16:28Z on `09b0f620`, on a new branch of the fork. Its tree is `dbb3ee24…`, the tree a rehearsal on a new export gave from `runs/pr3818-4/pr4.patch` (sha256 `8ec704ca…`): eight files, +1,210 −17. The message is `runs/pr3818-4/commit-message.txt` with one sign-off, and no other trailer.
- **On the fork.** The branch was pushed, and GitHub shows it at `457177cf`. No pull request is open for it, and #3818's timeline has no new reference: the message says "Part of #3818", which becomes a reference when a pull request is opened from the branch.
- **Upstream** at 16:29Z: main is still `09b0f620`, the commit's parent. `CONTRIBUTING.md`, `AGENTS.md`, `CLAUDE.md` and the files under `.github/` are the same there, so they are the ones read at `f4472fdc`. The branch's name and the message follow `CONTRIBUTING.md:77` and `:78`.

**Next.** The measurement on a rented machine: upstream's benchmark, the benchmark with a changing body, and the memory of a kept scrape (section 5.24, P4-E).

## 2026-12-23 — #3818, fourth change: the test in `pkg/cache` made again

The patch is `runs/pr3818-4/pr4.patch` with sha256 `8ec704ca…` now, +1,210 −17 over the same eight files. The first one (`d9f21fd8…`) is kept as `pr4-task1.patch`. The trees of the two differ in `pkg/cache/pod_scrape_cache_test.go` only: the four files of the code are the ones that were checked.

**The test,** `TestWorkerStoresUnchangedAndChangedFamiliesOfAPod`, scrapes one pod four times through the worker, with a short vLLM text of two gauges and two histograms: the first body; the same again; a body in which `vllm:num_requests_running` goes from 3 to 5 and `vllm:time_to_first_token_seconds` from 2 observations to 4; the first body again. After each scrape every record of the pod must have been stored again, and the pod's records must equal the values written out for that step. No allocation is counted and nothing is timed.

**What it does not show.** It passes with and without the kept scrape in the worker's hands. Of the build's 22 deliberate bugs, 20 fail a test. The other two change only the work: the worker passing no cache, and an unchanged family parsed again. The benchmark shows them: in a laptop smoke of `BenchmarkPodMetricsScrapeChanging/unchanged`, a scrape makes 2,484 allocations without a bug, 12,299 with the first and 12,362 with the second.

**Checked on the new patch.**

- The build's checks: `gofmt`, `go vet`, `go build ./...`; the 36 packages plain and under `-race`; the new test 30 times plain and 10 times under `-race`; the linter, with the caches of the earlier runs; all 22 deliberate bugs again.
- A second time, on another new export with the patch applied in a repository of its own: the result is the built tree; the 36 packages pass plain and under `-race`; the linter on empty caches finds nothing after 104 s; the capture's 2,400 scrapes return through the cache what they return without it, with the same 350 scrapes under load that reuse every family; and of the eleven further deliberate bugs the same ten fail a test.

**Upstream main** is still `09b0f620` on 2026-12-23 at 16:12Z.

**Next.** The review line by line; the commit in the fork.

## 2026-12-23 — #3818, fourth change: two choices after the build

Both are in `docs/design.md`, section 5.24, under "As built".

- **A deleted pod's kept scrape stays as built.** It goes when the store drops the pod's object, a minute or more after the delete. Dropping it at the delete would take one more exported method, a second call in the worker for a scrape in flight, and a test that cannot see a kept scrape from `pkg/cache`, to free about 0.1 MB for a deleted pod a minute earlier. The pull request's text will say how long a kept scrape lives.
- **The test in `pkg/cache` loses its comparison of allocations.** The review of #3973 wanted such comparisons in benchmarks, and section 5.23, R3-C (a), took them out of that pull request's tests. A bound of one half would also fail, with the cache at work, if the parse became much cheaper. The test keeps what a scrape stores on the pod: the records again for an unchanged body, and the new value for a family that changed. The two deliberate bugs that change only the work, the worker passing no cache and an unchanged family parsed again, are then shown by the benchmarks alone.

**Next.** That test file and the patch made again; the review line by line.

## 2026-12-23 — #3818, fourth change: the measuring scripts take its three benchmarks

`aadc663`. One run on a rented machine can now measure what section 5.24, P4-E, asks for: upstream's benchmark, the benchmark with a changing body, and the memory of a kept scrape.

**What changed.**

- *A second benchmark in `pkg/cache`.* The bundle maker and the runner refused a second benchmark in the package of upstream's benchmark file, because the copy of its file into the base changed that benchmark's binary. The runner now builds every commit's `pkg/cache` binary first, from the export as it is, and copies afterwards. The second benchmark's binaries are built apart.
- *Metrics of a benchmark's own.* A result line may carry them. The import wants them in every result, and a metric whose unit does not end in `/op` the same in every result at both commits; the table prints it once.
- *A benchmark at the head only,* for one that uses names the base does not have: `--head-bench <file> <benchmark>`, a `head benchmark:` line in BUNDLE, 10 rounds at the head after the second benchmark's, a raw file and `head …` lines in the head's run directory, and a third part of the table with each metric's median, lowest and highest.

**Checked.**

- `uv run pytest`: 2,035 passed, 1 skipped; 59 new test functions in three files. One test that did not assert the refusal changed with it: it required the copy to be checked before any build, and the check now comes after the `pkg/cache` builds.
- The six placed pull-request tables (`pr1`, `pr11`, `pr12`, `pr2`, `pr3`, `pr31`) regenerate byte for byte.
- Bundles of `pr3` and `pr31` from the maker before and after hold the same members, and a run without the new options writes the same files.
- The base's first binary with and without a second benchmark in its package: the same sha256 from two builds on Linux, in a container and outside the runner. On macOS the linker makes every build differ, so the runner's own smoke cannot show it.
- A smoke on the laptop with both options, from the bundle to the table, exit 0. No private string in the changed files.

**The smoke's figures**, which are not results: at one CPU and 100 scrapes a round, a scrape took 59.1 % less time when nothing changes, 52.8 % less when the three token families change, 9.7 % less when the fifteen of a request's end change, and 4.3 % more when every read family changes, with 10.1 % more bytes. A kept scrape of the sample held 104 KB of heap. The last pattern is the one section 5.24 wants discussed before a pull request if the measurement shows it slower.

**Not verified.** The new code of the machine's script and of the runner has not run on a Linux machine.

**Next.** The review line by line and the commit in the fork; then the measurement.

## 2026-12-23 — #3818, fourth change: built and checked

The change of `docs/design.md`, section 5.24, its tests and its two benchmarks are built on an export of `09b0f620`, upstream's main and the fork's of 2026-12-23. The patch is `runs/pr3818-4/pr4.patch` (sha256 `d9f21fd8…`). Nothing is committed in the fork, and nothing is measured.

**The patch.** Eight files, +1,167 −17. The code is four of them, +182 −17: `pkg/metrics/family_filter.go` (+159 −11), `pkg/metrics/engine_fetcher.go` (+18 −5), one field and one import in `pkg/cache/pod.go`, and the worker's call in `pkg/cache/cache_metrics.go`. Two names are exported, the type `ScrapeCache` and the method `FetchAllTypedMetricsWithCache`. The ModelClaim path, the two merges, upstream's benchmark file and the two test files with copies of old code are as at the base.

**The build's checks**, on the built tree and on a new export with the patch.

- `gofmt`, `go vet` and `go build ./...`: clean.
- The tests of `pkg/metrics`, `pkg/cache`, `pkg/plugins` and `pkg/controller/podautoscaler`, 36 packages: all pass, plain and under `-race`, with no data race.
- The seven new tests 30 times plain and 10 times under `-race`: all pass.
- `golangci-lint` v2.13.1 with `--timeout 30m`: one finding on empty caches, a test function above the limit of cyclomatic complexity; its line generator moved into a helper, and the run after that found nothing, with the first run's caches.
- 22 deliberate bugs, one at a time: every one fails a test.
- A reading of what assigns into parsed objects after the parse (`runs/pr3818-4/reading-parsed-writes.md`): the two places section 5.24 names, and no parsed series is written into.

**Checked a second time**, on another new export, with the patch applied in a repository of its own.

- The result equals the built tree, file for file, and the build's base copy equals a new export.
- `gofmt`, `go vet`, `go build ./...`: clean. The 36 packages pass plain and under `-race`; the new tests pass 10 times plain and 5 times under `-race`.
- The linter on empty caches: 0 issues after 64 s.
- *The capture as input.* The 2,400 scrapes of `bench/testdata/vllm-0.34-cpu-metrics-2`, each phase in its order through one cache, by a test that is not in the patch. Every scrape returns the families of the parse without a cache and, for each read family, those of the library's full parse; and the fetcher returns the same result with the cache as without. Idle, all 1,199 scrapes after the first reuse every family. Under load 350 do, the 350 pairs that the sha256 values of M4 give, and 85.0 % of the kept bytes are reused, where M4's table has 84.5 % for the read set of `20865462`.
- *Eleven more deliberate bugs.* Ten fail a test. The eleventh, a shared list of series without its capacity cut, changes nothing: no code appends to a family's list today.

**Found in the build**, and now in section 5.24.

- A body whose last line is neither terminated nor blank goes the way without the cache: it always fails, and its error could differ once earlier lines of that line's family are blanked.
- The parser tells a histogram's series apart by a 64-bit hash that includes the family's name, in one table for the parse (`expfmt/text_parse.go:391`, `:399`). A family's parse depends on its own lines only as long as no two families' series share a hash. Upstream's filter already rests on that.
- A deleted pod's object stays in the store until a later pod update or delete finds it 60 s old (`pkg/cache/informers.go:663` to `:677`, `:686` to `:694`), and its kept scrape with it. An updated pod's old object is free at once (`:495`).
- The test in `pkg/cache` shows the worker's hand-over by allocations, less than half of a first scrape's, because the result of a scrape does not show it.

**Smokes on the laptop**, 100 scrapes each, not results: 0.70 ms at the base and 0.30 ms with the patch when nothing changes, 0.34 ms when the three token families change, 0.65 ms when the fifteen of a request's end change, and 0.73 ms against 0.71 ms when every family changes, where a scrape also allocates 561 KB against 513 KB. A kept scrape of the sample holds 102 KB of heap.

**Not verified.** Nothing ran on Linux. The linter ran under Go 1.22, and upstream's CI runs it under Go 1.26 (`.github/workflows/lint-and-tests.yml:83` to `:88`). No measurement and no cluster comparison yet.

**Next.** The review line by line; the measuring scripts for a second benchmark in `pkg/cache` and for the memory figure.

## 2026-12-23 — #3818, fourth change: the reference copies leave in a pull request of their own

P4-F of `docs/design.md`, section 5.24, is chosen: (b).

- **What it is about.** Upstream's tests of the first two changes hold copies of the code those changes replaced: `referenceGetPercentile` and the export built on it in `pkg/metrics/histogram_export_test.go`, and `referenceMergeFamilyEngines` and `referenceCopyWithoutEngine` in `pkg/metrics/engine_series_test.go`. Each file has two tests and a fuzz target that compare with them.
- **What was said.** On #3828 the maintainer asked on 2026-12-11 whether the copies would be trimmed at the end of the series. The answer was that the copy of `GetPercentile` is removed in the last pull request of the series and the edge cases stay as ordinary tests, and the maintainer agreed the same day. The second file says the same in a comment (`engine_series_test.go:36`, `:37`).
- **Chosen.** The fourth change's pull request stays on its own and says in its text that the copies leave in a test-only pull request after it, which is then the last of the series. It does not close #3818. If its review asks for the copies to go with it, they go in that round.
- **Upstream main** is at `09b0f620` on 2026-12-23 at 13:40Z, three commits past `52f2f668`. #3967 adds a field to the cache's `Pod`, a file of this change, away from the place this change adds to. Nothing under `pkg/metrics` and no rule file moved. The fork is synced before the build.
- **Also read.** Upstream already checks that the engine merge writes into no parsed series (`TestMergeEngineSeriesWritesNoParsedSeries`, `engine_series_test.go:405`, from #3893). The fourth change's test of that goes through the whole fetch.

**Next.** The change, its tests and its second benchmark on an export of the synced base.

## 2026-12-22 — #3818, fourth change: the reading, and what is chosen

Change 4 of #3818 is the parse of families whose text has not changed since the pod's last scrape. Its options are in `docs/design.md`, section 5.24. P4-A to P4-E are chosen, each as (a); P4-F is open. Nothing is built.

**Read** on 2026-12-22 and 2026-12-23 (UTC): upstream at main `52f2f668`, one commit after #3973's merge, which is also where the fork's main is; `prometheus/common` v0.55.0 in the module cache. The files of `pkg/metrics` on the parse's path are the same at `e40889ef`, the commit of the last measurement, and at main, so that profile is one of today's code (`results/scrape/pr31/m1-e40889ef/`).

**What the profile and the capture show.**

- `parseFamilies` holds 77.20 % of the worker's CPU samples and 78.33 % of its bytes; the library's parser alone 68.27 % and 75.24 %, the line filter 8.25 % and 1.33 %. At `20865462`, when the issue was written, `parseFamilies` was 66.0 % and 61.8 %.
- On the one engine that was captured (`results/scrape/m4-20865462-2/table.md`), every family is unchanged between two scrapes while it is idle. With one request in flight, 84.5 % of the read bytes lie in unchanged families, and the whole response is unchanged in at most 29.2 % of the pairs, because two token families change in all the others. A count on the committed sha256 values, outside the harness, finds exactly those 350 of 1,199 pairs.
- A busy GPU engine was not captured.

**What the code allows.**

- The line filter of #3455 already blanks the lines of a family the gateway does not read and keeps the newlines, so that an error names the response's line. An unchanged family can be blanked the same way. By the parser's rule for a line's family (`expfmt/text_parse.go:682` to `:718`), taking every line of a family away leaves the other lines in their families.
- After the parse, only the two merges assign into parsed objects, and only to a family's list of series or to series they made themselves (`pkg/metrics/engine_series.go:46`, `:87` to `:90`; `pkg/metrics/sglang_series.go:97`). So kept series can be shared if each scrape gets family objects of its own.
- The SGLang merge takes the weights of one family from the per-rank series of another (`sglang_series.go:30`, `:31`, `:64` to `:71`). A parse kept after the merges would lose them, so it is kept as parsed.
- One scrape of a pod runs at a time, and a pod update replaces the cache's `Pod` object (`pkg/cache/cache_metrics.go:368`; `pkg/cache/informers.go:238`, `:265`).

**Chosen.** The lines of each read family are compared byte for byte with those of the pod's last parsed scrape, and an equal family's parse is used again. The last scrape is kept on the cache's `Pod` object. Its series are shared and only read. Only the worker's scrape of an ordinary pod changes; the ModelClaim path does not, and there is no environment variable. The evidence is upstream's benchmark before and after, which shows the best case because its server returns one body; a second benchmark whose body changes in three patterns, the last of them every family; the memory a kept scrape takes; the measurement on a rented machine; and the cluster comparison of section 5.20.

**What it costs that the first three did not.** A pod's read lines and their parse stay in memory between scrapes. The parser allocates about 360 KiB for a scrape of the sample; how much of that a kept parse holds is not measured. The shipped gateway has 1 GiB.

**Found while reading.** Upstream's tests of the first two changes still hold copies of the code those changes replaced (`pkg/metrics/histogram_export_test.go:46`, `pkg/metrics/engine_series_test.go:38`, `:82`), and a comment there says they go with the last pull request of #3818 (`engine_series_test.go:36`, `:37`). That was agreed on #3828. Whether they leave in this pull request or in one after it is P4-F.

**Upstream.** `CONTRIBUTING.md`, `AGENTS.md`, `CLAUDE.md` and the files under `.github/` are unchanged since `f4472fdc`. Twelve searches found no other work on the reuse of a parse. #3473, a draft that has not moved since 2026-11-17, changes `engine_fetcher.go`.

**Next.** The choice of P4-F; then the change, its tests and its second benchmark on an export of `52f2f668`.

## 2026-12-22 — #3973 merged

Read on 2026-12-23, from 02:51Z to 02:55Z, through `gh api`.

- **The checks** of `e40889ef`, which the entry below left running, passed: the Helm installation smoke at 21:26Z, the Go integration tests at 21:27Z, the Go lint and unit tests at 21:31Z and the installation end-to-end tests at 21:47Z. With DCO and the Envoy contracts that is every check. The Docker image build was skipped, and "AIBrix Bot" ended in `startup_failure` again. The log of the unit-test job names what it tested, the merge of `e40889ef` into `3b2d6d53`: the lint reported 0 issues, and `pkg/metrics` passed under the race detector.
- **The merge.** No review or comment followed the reply. The maintainer who accepted the RFC approved `e40889ef` at 23:57Z, without a comment, and merged it in the same minute, by squash, as `46008965` on upstream main: three files, +532 −42, the same blobs as at `e40889ef`. Its message is the pull request's title with the two commits' messages under it.
- **Main at the merge.** The merge commit's parent is `b5c6d0c7` (#3914), which came to main at 23:53Z, after the pull request's checks. It changes 19 files, none under `pkg/metrics`. Upstream does not run the unit tests on a push to main: pull requests test against the latest main (`.github/workflows/lint-and-tests.yml:5-7` at `f4472fdc`). The push of the merge commit started one workflow, the build and push of the images, which passed. Six runs of the lint and test workflow, of other pull requests, were created after the merge and had finished when this was read: five passed, and one stopped in its integration job before any test, when a download for the test environment was cut off. The unit-test log of one passing run was read, that of #3984, which changes one helper file of an end-to-end test. It names the merge of that pull request's head into `46008965`, and `pkg/metrics` passed there under the race detector, with no failing package in the log.
- **#3818** stays open, with `triage/accepted`, for its fourth change, which is not started. The merge commit's message carries the first commit's "Part of #3818", so the issue's timeline has a reference from it.
- **Upstream main** is at `52f2f668` (#3985), one commit past the merge; it changes one end-to-end test file. `CONTRIBUTING.md`, `AGENTS.md`, `CLAUDE.md` and the 25 files under `.github/` are the same blobs there as at `f4472fdc`.
- **Records.** The README's status line and contribution table, the blog draft's state paragraph and sections 5.19 and 5.23 of `docs/design.md` now say merged. The README's results table has no row for this change.

## 2026-12-22 — #3973, first review round: pushed and answered

**The push.** The pull request's branch got the round's commit on 2026-12-22 at about 21:19Z (its checks started at 21:19:22Z), without a force-push. #3973 is at the head `e40889ef` with two commits, +532 −42 over its three files, and GitHub reports it as mergeable with main, which is still `3b2d6d53`. It is the round's one push. The commit's message names no issue, and the RFC's timeline has no new reference.

**The description** was replaced by the one for the new head (`runs/pr3818-3/r1/pr-description.md`), made from the posted one by exact replacements. The body read back from GitHub equals it, with the two boxes of the template ticked. What differs from the description of `aa91798f`:

- What changed: `orderedGaugeLabelValues` holds the comparison of the names, and the gauge's set, increment and decrement and `DeleteGaugeMetric` are unchanged lines. The other callers are named: three compare the names themselves first, and `DeleteEngineMetricFromPrometheus` calls it every time at two places, which for the registered names now get their own slice back and only read it.
- The benchmark and the lookups: `benchstat`'s output and the figures of `results/scrape/pr31/`.
- The tests: the four table-driven tests, that the file passes on the base, that allocations are left to the benchmarks, and the 35 deliberate bugs with the tests that fail for each.
- The verification: the image of `e40889ef` and the tables of `results/gateway-export/pr31/`.

A script checked the description against the files before it was posted: both `benchstat` blocks and every row of the evidence tables verbatim; the lookups, their shares of a scrape and the profile shares computed again; the allocations; the two image IDs against local Docker; the requests against the session's record; the tests and their rows against a verbose run; and the lines of the checks' logs that the description quotes.

**The reply** to the review was posted in the thread at 21:21Z. It says what the round did: the tests as tables with the cases the review names, 386 lines where there were 797; the optional cleanup taken, with what was read for the reviewer's condition; the benchmark and the cluster comparison repeated at the new head (−5.52 % time and −9.62 % bytes for a scrape by `benchstat`'s geometric mean, the same series under both images); and that 32 of 35 deliberate bugs fail a test, the other three changing allocations only.

**The checks of the new head,** read once at 21:24Z: DCO and the Envoy contracts passed, and the build was skipped as before. The Go lint and unit tests, the Go integration tests, the installation tests and the installation smoke were running. They run on GitHub's merge of the pull request with main (the entry on upstream's main, below), which was not tested here.

**Left.** The side branch of the fork still holds the commit and can go. No push follows before a reviewer answers, unless a check fails.

## 2026-12-22 — #3973, first review round: the cluster comparison at the new head passed

R3-E of `docs/design.md`, section 5.23: P3-C again, by the protocol of section 5.20, with the gateway built from the base `f4472fdc` and the one built from the round's commit `e40889ef`, one after the other on the same engines. The result is `results/gateway-export/pr31/`.

**The run**, on 2026-12-22 from 20:56Z to 20:57Z, in one session (`runs/gwexport-5`), with no repeat and every command at exit 0. The harness was at `8adeb4d`. The node had been started at 20:53Z.

1. The engines were recreated as `cluster/vllm/vllm.yaml` has them: two new pods, restart count 0.
2. S0 under the base's image, then under the head's: 235 histogram lines for each engine pod and no percentile line, both times.
3. 20 requests with `random`, all 200, 11 served by one engine and 9 by the other. The engines' histogram lines stayed unchanged for 10 s after 10.5 s.
4. S1 under the head's image, then under the base's: 241 histogram lines and 36 percentile lines for each engine pod, both times.
5. The gateway was set back to the pinned commit's image, and the node was stopped.

**The result.** Both states are valid and neither has a difference. The two reductions of S0 are byte-identical: 470 lines in 11 families, every value 0. So are the two of S1: 554 lines in 12 families, 72 of them percentile lines, 502 with a value other than 0.

**Images.** The base's is the one of the session of 2026-12-21, `sha256:f31c31b2…`; the head's is `sha256:771fc7aa…` (entry below). Under `pkg/metrics` the head's binary has one name more than the base's, `defaultMetricLabels`, and one fewer than the binary of `aa91798f`, `canonicalGaugeLabelValues`. Each reading's gateway pod ran the local image of its tag.

**The cluster** is the one of 2026-12-21: AIBrix installed from `1d3b1b00`, engines `vllm/vllm-openai-cpu:v0.34.0-arm64`.

**Checked on the result,** as on 2026-12-21.

- A reduction of the four accepted pages made a second way, by regular expressions and without the harness's code, gives the four placed files byte for byte. The table and the four reductions made again from the session equal the placed ones.
- Three gateway pods served the four readings: one under the base for S0, one under the head for S0 and S1, one under the base for S1. No read of the gateway's page failed; each reading was accepted at its second read.
- Every compared line has the nine default labels.
- No other pod of the cluster restarted during the session, and the node's kernel killed no process for memory.
- No placed file holds a user name, a home path, a login or an address.

**Outside the protocol,** by the script of 2026-12-21, from the session's four accepted pages.

- S0: the engine pods' other series, 16 gauge lines and 12 counter lines, have the same names, labels and values under both images.
- S1: the base's page has 16 gauge lines and 14 counter lines. The head's page has all 30 with the same names and labels, and 28 of them with the same values; the two that differ are the two pods' `realtime_running_requests_drain_rate_1m`. The head's page has 16 lines more, the gateway's own request counters. Both come from which gateway pod routed the 20 requests, as on 2026-12-21.

**What it does not show.** What the entry of 2026-12-21 lists.

**Next.** The pull request's description for the new head, from `results/scrape/pr31/` and this table; then the round's one push.

## 2026-12-22 — #3973, first review round: the measurement at the new head

R3-E of `docs/design.md`, section 5.23: P3-B again, at the base `f4472fdc` and at the round's commit `e40889ef`. The result is `results/scrape/pr31/`; the name follows `pr11` and `pr12`, because the tooling takes `pr` and digits only.

**The run.** The bundle `runs/rf-scrape-bundle-pr31.tar.gz`, made at `c4dd73b`, ran on a rented machine on 2026-12-22 from 20:33:02Z to 20:44:04Z and finished ok.

- Machine: a new GCP `n2-standard-8` in `us-central1-a`, Intel Ice Lake (`Intel(R) Xeon(R) CPU @ 2.60GHz`, family 6, model 106, stepping 6), 4 CPUs online, 1 thread per core, 31.4 GiB; Debian 12, kernel `6.1.0-58-cloud-amd64`; go1.22.6 `linux/amd64`. Its `meta.txt` lines for the machine, the system, the kernel, the image and Go are those of the run of `aa91798f`. The machine was idle before the first round, and no round lost time to another guest.
- As on 2026-12-21: upstream's `BenchmarkPodMetricsScrape` on upstream's sample, 10 rounds with the two commits interleaved, then one 60 s profile per commit (7,532 and 7,481 CPU samples under the worker); then `BenchmarkBuildMetricLabels`, the head's file at both commits, 10 interleaved rounds at one CPU. The machine fetched the base from upstream and the head from the fork, each by its hash; the head is on a side branch there.

**The numbers of a scrape** (`m1-compare.txt`, n = 10 for each commit). The last column is the first commit's change of the time on its own machine (`results/scrape/pr3/`).

| `GOMAXPROCS` | Time per scrape | Bytes | Allocations | Time at `aa91798f` |
|---:|---|---|---|---|
| 1 | 1.778 to 1.658 ms, −6.72 % (p = 0.000) | −9.65 % | −1.44 % | −6.50 % |
| 2 | 1.592 to 1.511 ms, −5.05 % (p = 0.000) | −9.54 % | −1.44 % | −4.88 % |
| 4 | 1.541 to 1.467 ms, −4.78 % (p = 0.000) | −9.67 % | −1.44 % | −5.05 % |

Every p of the bytes and the allocations is 0.000. By the table's medians a scrape makes 180 allocations fewer at each setting (12,474 to 12,294 at one CPU). Single results are 12,474 to 12,476 at the base and 12,294 to 12,296 at the head. The head's medians, 12,294, 12,295 and 12,295, are those of `aa91798f` in its run.

In the profiles (`cpu.focus.txt`, `mem.focus.txt`), the build of the labels and the reordering of a gauge's values together take 0.83 % of the worker's CPU samples instead of 5.79 %, and 1.52 % of its allocated bytes instead of 10.74 %. `orderedGaugeLabelValues`, which now holds the comparison of the names, has 0.03 s of the head's 74.81 s and no sampled byte.

**The build of the labels alone** (`m1-compare-BenchmarkBuildMetricLabels.txt`, n = 10, every p = 0.000). On every pod a build makes 3 allocations and 336 bytes where it made 6 and 1,105.

| Pod | Time per build |
|---|---|
| No containers | 1,981.0 to 464.1 ns, −76.57 % |
| 50 variables | 2,231.5 to 695.7 ns, −68.82 % |
| 100 variables | 2,393.0 to 855.4 ns, −64.25 % |
| As the RoleSet controller renders it, 100 variables | 2,032.0 to 509.7 ns, −74.92 % |

**The lookups in the pod** (`m1-table.md`). At the head a build takes 231.6 ns, 391.4 ns and 45.6 ns longer on the three pods with an environment than on the pod without containers. Times the 23 builds of a scrape that is 5.33 µs, 9.00 µs and 1.05 µs: 0.32 %, 0.54 % and 0.06 % of the 1,658 µs a scrape takes at one CPU. At the base the differences are 250.5 ns, 412.0 ns and 51.0 ns.

**The import.** It ran in this repository's clean tree at `c4dd73b`. The two AIBrix commits came from a scratch bare repository filled from the fork's clone.

**Checked.** The medians and the changes computed from the four raw files without `benchstat` and without the harness agree with its output. The table regenerates byte for byte from the placed run directories. No placed file, the profiles decompressed included, holds a user name, a home path, a login, a cloud project, an address or a number of the machine.

**What it does not show.** What the entry of 2026-12-21 lists. And the two heads ran on two machines of one type, each against the base on its own machine, so the figures of `aa91798f` and of `e40889ef` are not a comparison of the two commits.

**The image.** The gateway's image of `e40889ef` is built in the fork's checkout with `make docker-build-gateway-plugins IS_MAIN_BRANCH=false`: `aibrix/gateway-plugins:e40889efbc0a4fcd15f2a2de94c073a58532cfc0`, ID `sha256:771fc7aa00c4…`, `linux/arm64`, go1.22.12. Its binary names `defaultMetricLabels` and not `canonicalGaugeLabelValues`; the base's names neither and the image of `aa91798f` both. `:nightly` is still the pinned commit's image.

**Next.** The comparison on the cluster with that image (P3-C again).

## 2026-12-22 — #3973, first review round: the second commit, and upstream's main

**The commit.** The round's change is a commit in the fork: `e40889ef`, on the head `aa91798f`, made on 2026-12-22 at 20:25Z, with a sign-off. Its tree is `6bfef610…`, the tree that a rehearsal gave on an export of the head with `runs/pr3818-3/r1/r1.patch` (sha256 `5c381f60…`), and its three files under `pkg/metrics` are the checked tree's. Its message names no issue, like the second commit of #3893's round.

**Where it is.** On a side branch of the fork, not on the pull request's branch, which stays at `aa91798f`. The rented machine fetches the head from GitHub by its hash (`bench/vm/bootstrap.sh:1230`), so the commit has to be there before the measurement. The pull request gets the round's one push after the measurement and the cluster comparison at the new head (`docs/design.md`, section 5.23, R3-E and R3-F), so that its head and its description change together. Read after the push of the side branch: the pull request has one commit, the head `aa91798f` and its last update of 03:22Z, and the RFC's timeline has no new reference.

**Upstream's main moved** on 2026-12-22 at 18:58Z to `3b2d6d53` (#3944, "Retire the 100 ms Redis pod snapshot sync"), two commits past the base `f4472fdc`. It was read through GitHub's API; the fork stays at the base.

- #3944 changes 21 files: 14 under `pkg/cache`, 5 of them tests and 2 removed, and none under `pkg/metrics`. In its diff, no line added or removed outside the tests names `pkg/metrics`; the tests' lines name `RealtimeNumRequestsRunning` and `SimpleMetricValue` and no function that the change touches.
- GitHub reports the pull request as mergeable with the new main.
- `CONTRIBUTING.md`, `AGENTS.md`, `CLAUDE.md`, the pull-request template, the three issue templates and the 17 workflow files are the same blobs at `3b2d6d53` as at the base.
- Not checked: the change's tests on the merge with `3b2d6d53` were not run here. Upstream's lint and unit tests run on `pull_request` and check out without a ref (`.github/workflows/lint-and-tests.yml:24` and `:61` at `f4472fdc`), which for that event is GitHub's merge of the pull request with main, so they run on it at the push.

The measurement and the cluster comparison of the round keep the base `f4472fdc`, the parent of the pull request's first commit.

## 2026-12-22 — #3973, first review round: built and checked

The round's change as chosen (`docs/design.md`, section 5.23, R3-A to R3-D), on an export of the head `aa91798f`: `runs/pr3818-3/r1/r1.patch`, sha256 `5c381f60…`. Not a commit yet.

**The code.** `orderedGaugeLabelValues` returns the values as they are when the names equal the registered ones, and its comment says that the result can be the slice it was given. `canonicalGaugeLabelValues` is gone. The gauge's set, increment and decrement and `DeleteGaugeMetric` are the base's text again, and `DeleteGaugeMetricForPod` calls `orderedGaugeLabelValues`. No line of the counter or histogram code changed. Against the base `custom_metrics.go` is +51 −42, where it was +60 −46.

**The tests.** `metric_labels_test.go` has 386 lines, where it had 797: no copy of an old function, no fuzz target, no allocation count. Four tests with 28 subtests state every expected name, value and series.

- `TestBuildMetricLabels`, ten rows: no pod; a pod; the role from the label and from the environment; a model and a LoRA adapter; extras sorted after the defaults; extras with a default's name or an empty name.
- `TestMetricLabelsBelongToTheCaller`, three rows: writing into a result, and later calls, change no later result.
- `TestGaugeSeries`, thirteen rows of steps with the series after each step: the registered order, another order, other names, fewer and more names, different lengths, a gauge without names, the deletes. After every step the names and values that were handed in are what they were.
- `TestEmitMetricToPrometheus_Labels`: a histogram is exported with the default labels and the extras, and a metric read as a label's value changes nothing.

The benchmark file is unchanged. The pull request is +532 −42 over its three files, where it was +952 −46.

**Checked,** on the final tree.

- The expectations are the old code's: put into a copy of the base, and into the head, the four tests pass.
- `gofmt`, `go vet` and `go build ./...` are clean. `go test` of the four package trees, plain and with `-race`: the 36 packages that have tests pass. The new tests pass 30 times plain and 10 times under `-race`. `golangci-lint` v2.13.1: 0 issues. The licence check passes. `go doc -all ./pkg/metrics` prints the base's 1,785 lines.
- The patch applies to a fresh export of the head and gives the built tree.
- The second comparison (entry of 2026-12-21) on three fresh exports, base, head and work: its seven files are the same at the base and at the work, and at the head and at the work.
- Allocations: the 20 counts of the second comparison are the head's. The two deletes that call `orderedGaugeLabelValues` every time make 2 fewer for registered names: a counter of the older kind 3 where it made 5, a histogram with its three percentiles 4 where it made 6. A smoke of the scrape's benchmark on the laptop printed 12,297 at the head and 12,296 at the work.

**Deliberate bugs.** The 23 of 2026-12-19 put onto the new code, and 12 new ones for the new place of the comparison. 32 of the 35 fail a test. The three that fail none change allocations only, which the review leaves to the benchmarks: the labels built before the check for a histogram value, a delete for a pod that always reorders, and the comparison of the names taken out. Eight bugs of a second, separate set each fail a test too, and each change the files of the second comparison.

**Found on the way.** The first version of the new tests, 373 lines, let through one bug that changes behaviour: the reordered values written back into the caller's slice. A row and a check after every step were added for it. A second addition is an extra named `roleset` without a pod, which the PD router passes (`pkg/plugins/gateway/algorithms/pd/router/router.go:774` at `aa91798f`).

**Not pinned by the new tests,** by reading: the labels of the gauge and counter branches of `EmitMetricToPrometheus`; `DeleteGaugeMetricForPod` with a LoRA adapter or without a routing context; an extra with an empty value; a first call that adds or takes one. These are code the round does not change, or one mechanism that another row pins.

**Next.** The commit in the fork, then P3-B and P3-C at the new head, the description, one push and the answer in the thread.

## 2026-12-22 — #3973: the checks passed, and the first review

**The checks.** Read once on 2026-12-22 at 15:19Z: DCO, the Go lint and unit tests, the Go integration tests, the installation tests, the installation smoke and the Envoy contracts all ended in success between 03:04Z and 03:43Z. It is the first run of the change's tests on `linux/amd64`. The head is still `aa91798f`. Upstream main is one commit past the base, `27ee9413` (#3976), with no file under `pkg/metrics` or `pkg/cache`.

**The review,** of 03:22Z, by the maintainer who accepted the RFC, submitted as a comment. An automated review of 03:05Z has no comment.

- It finds the reduction worthwhile and keeps the pre-sorted labels, the gauge fast path and the benchmarks.
- Before it approves, it asks for a simpler `metric_labels_test.go`: the copies of the old code go, and table-driven tests with explicit expected labels and series take their place, for nil pods, extras that collide with defaults, reordered or missing labels, and gauge updates and deletion. The allocation comparisons are to stay in the benchmarks, so that an exact count cannot break CI.
- One optional cleanup: the comparison of the names inside `orderedGaugeLabelValues` itself, if the counter callers keep their behaviour and their slices, with #3653's counter work left out.

**Read for the cleanup,** at `aa91798f`: `orderedGaugeLabelValues` has six callers. One is this change's helper. Three compare the names themselves and call it only when they differ, so they would never reach a comparison inside it. Two call it every time and only read what it returns, the delete of a counter of the older kind and the histogram's delete; both lines are older than #3653. The two collectors copy the values they keep. So the review's condition holds.

**Next.** The choices of `docs/design.md`, section 5.23, "The first review round": R3-A to R3-F. Then the change on an export of the head, one commit, one push, and the answer in the thread.

## 2026-12-21 — #3818, third change: the pull request is open, vllm-project/aibrix#3973

Opened on 2026-12-22 at 03:04Z, ready for review, from `aa91798f` on `f4472fdc`: one commit, three files, +952 −46. The text says "Part of #3818 (change 3 of 4)" and carries the two comparisons of `results/scrape/pr3/` and the table of `results/gateway-export/pr3/`. It states what the comment on the issue had not: that the labels are built only when something is exported, and the four pods of the second benchmark. Upstream main was still the base, and none of the 26 open pull requests updated since 2026-12-19 changes a file under `pkg/metrics`.

**No cache for each pod, and no prototype of one.** The lookups that such a cache would save are 0.06 to 0.53 % of a scrape on the measured pods (entry of the measurement below), and the answer on the issue defers the cache unless a measurement shows a meaningful benefit. A prototype measured against this change could show no more than those figures, so none was built (`docs/design.md`, section 5.23, P3-A). The pull request's text gives the figures.

**Read at 03:05Z.** The DCO check had passed. The Go lint and unit tests, the Go integration tests, the installation tests, the installation smoke and the Envoy contracts were queued. The repository's workflow "AIBrix Bot" ended in `startup_failure`, as on #3828 and #3893; so did its ten other runs for pull requests since 2026-12-21, 21:13Z. The pull request has no label.

**Records.** The README's status line and contribution table, the blog draft's state paragraph and section 5.23 of `docs/design.md` name the pull request. The README's results table has no row for this change.

**Next.** The checks and the review.

## 2026-12-21 — #3818, third change: the cluster comparison passed

P3-C (a) of `docs/design.md`, section 5.23, by the protocol of section 5.20: the gateway built from the base `f4472fdc` and the one built from the change `aa91798f`, one after the other on the same engines. The result is `results/gateway-export/pr3/`.

**The run**, on 2026-12-22 from 01:55Z to 01:57Z, in one session (`runs/gwexport-4`), with no repeat and every command at exit 0. The harness was at `c4a5ae0`. The node had been started at 01:52Z.

1. The engines were recreated as `cluster/vllm/vllm.yaml` has them: two new pods, restart count 0.
2. S0 under the base's image, then under the head's: 235 histogram lines for each engine pod and no percentile line, both times.
3. 20 requests with `random`, all 200, 10 served by each engine. The engines' histogram lines stayed unchanged for 10 s after 10.5 s.
4. S1 under the head's image, then under the base's: 241 histogram lines and 36 percentile lines for each engine pod, both times.
5. The gateway was set back to the pinned commit's image, and the node was stopped.

**The result.** Both states are valid and neither has a difference. The two reductions of S0 are byte-identical: 470 lines in 11 families, every value 0. So are the two of S1: 554 lines in 12 families, 72 of them percentile lines, 502 with a value other than 0.

**Images**, both built in the fork's checkout for `linux/arm64`, with go1.22.12: the base's is `sha256:f31c31b2…`, the head's `sha256:9d7ebea6…`. The head's binary names the functions `defaultMetricLabels` and `canonicalGaugeLabelValues` and the base's names neither; no other name under `pkg/metrics` is in one binary only. Each reading's gateway pod ran the local image of its tag.

**The cluster.** kind v0.33.0, node image `kindest/node:v1.32.0`, `arm64`, 10 CPUs and 11.6 GiB; AIBrix installed from `1d3b1b00`; engines `vllm/vllm-openai-cpu:v0.34.0-arm64`. The gateways of `f4472fdc` and of the head started on it (V1-A (a)). Since `b443880f`, the base of the comparison before, `api/` and `config/` changed in the ModelClaim's and the PodAutoscaler's types and CRDs only (#3496, #3910).

**Checked on the result.**

- A reduction of the four accepted pages made a second way, by regular expressions and without the harness's code, gives the four placed files byte for byte. The table and the four reductions made again from the session equal the placed ones.
- Three gateway pods served the four readings: one under the base for S0, one under the head for S0 and S1, one under the base for S1. No read of the gateway's page failed; each reading was accepted at its second read.
- Every compared line has the nine default labels, which this change builds: `engine_type`, `gateway_pod`, `lora_adapter`, `model`, `namespace`, `pod`, `role`, `role_replica_index` and `roleset`.
- No other pod of the cluster restarted during the session, and the node's kernel killed no process for memory.
- No placed file holds a user name, a home path, a login or an address.

**Outside the protocol,** read from the session's four accepted pages by a script of its own: the engine pods' series that are not compared.

- S0: 16 gauge lines and 12 counter lines, with the same names, labels and values under both images.
- S1: the base's page has 16 gauge lines and 14 counter lines. The head's page has all 30 with the same names and labels, and 28 of them with the same values. The two that differ are the two pods' `realtime_running_requests_drain_rate_1m`, which a gateway computes from the requests it routed itself (`pkg/cache/cache_metrics.go:968` at `f4472fdc`): 0 under the base's pod, which started after the requests.
- The head's page of S1 has 16 lines more: the gateway's own request counters (`gateway_…_total`) for the two engine pods. Only the gateway pod that routed the 20 requests has them.
- The engines' counters are equal under both images because the base has #3653: an engine counter is exported as the engine's value, where the gateway added it again on every scrape (#3649). Section 5.20 leaves the counters out for that reason, which no longer holds at this base. The protocol ran as it is.

**What it does not show.** Engines on GPUs, SGLang, pods with several engines, the ModelClaim path, `linux/amd64`, the controller manager, a gateway that routes requests while it is read, and what is left of a deleted pod's series: the delete path runs in the tests only.

**Next.** The text of the pull request, from `results/scrape/pr3/` and this table.

## 2026-12-21 — #3818, third change: the measurement

P3-B of `docs/design.md`, section 5.23: one scrape of the metric worker at the base `f4472fdc` and at the change `aa91798f`, and the build of the labels alone on four pods. The result is `results/scrape/pr3/`.

**The run.** The bundle `runs/rf-scrape-bundle-pr3.tar.gz`, made at `36c0127`, ran on a rented machine on 2026-12-22 from 01:17:47Z to 01:28:53Z and finished ok.

- Machine: a new GCP `n2-standard-8` in `us-central1-a`, Intel Ice Lake (`Intel(R) Xeon(R) CPU @ 2.60GHz`, family 6, model 106, stepping 6), 4 CPUs online, 1 thread per core, 31.4 GiB; Debian 12, kernel `6.1.0-58-cloud-amd64`; go1.22.6 `linux/amd64`. The machine was idle before the first round, and no round lost time to another guest.
- Upstream's `BenchmarkPodMetricsScrape` on upstream's sample: 10 rounds with the two commits interleaved, then one 60 s profile per commit (7,484 and 7,532 CPU samples under the worker). Then `BenchmarkBuildMetricLabels`, the head's file at both commits: 10 interleaved rounds at one CPU. The machine fetched the base from upstream and the head from the fork, each by its hash.

**The numbers of a scrape** (`m1-compare.txt`, n = 10 for each commit):

| `GOMAXPROCS` | Time per scrape | Bytes | Allocations |
|---:|---|---|---|
| 1 | 1.800 to 1.683 ms, −6.50 % (p = 0.000) | −9.65 % | −1.45 % |
| 2 | 1.648 to 1.568 ms, −4.88 % (p = 0.000) | −9.60 % | −1.44 % |
| 4 | 1.597 to 1.516 ms, −5.05 % (p = 0.000) | −9.67 % | −1.45 % |

Every p of the bytes and the allocations is 0.000. Section 5.23 had expected about 5 % less time, about 9 % fewer bytes and 179 allocations fewer. By the table's medians a scrape makes 12,475 or 12,476 allocations at the base and 12,294 or 12,295 with the change: 180 or 181 fewer. Single results are 12,474 to 12,476 at the base and 12,294 or 12,295 with the change.

In the profiles (`cpu.focus.txt`, `mem.focus.txt`), the build of the labels and the reordering of a gauge's values together take 0.86 % of the worker's CPU samples instead of 6.07 %, and 1.60 % of its allocated bytes instead of 10.95 %. `orderedGaugeLabelValues` has no sample at the head.

**The build of the labels alone** (`m1-compare-BenchmarkBuildMetricLabels.txt`, n = 10, every p = 0.000). On every pod a build makes 3 allocations and 336 bytes where it made 6 and 1,105.

| Pod | Time per build |
|---|---|
| No containers | 1,997.0 to 467.2 ns, −76.61 % |
| 50 variables | 2,248.0 to 703.9 ns, −68.69 % |
| 100 variables | 2,414.0 to 857.1 ns, −64.49 % |
| As the RoleSet controller renders it, 100 variables | 2,051.5 to 512.7 ns, −75.01 % |

**The lookups in the pod,** which a cache for each pod would save (`m1-table.md`). At the head a build takes 236.8 ns, 389.9 ns and 45.5 ns longer on the three pods with an environment than on the pod without containers. Times the 23 builds of a scrape that is 5.45 µs, 8.97 µs and 1.05 µs: 0.32 %, 0.53 % and 0.06 % of the 1,683 µs a scrape takes at one CPU. At the base the differences are 251.0 ns, 417.0 ns and 54.5 ns.

**The import.** It ran in this repository's clean tree at `36c0127`. The two AIBrix commits came from a scratch bare repository filled from the fork's clone.

**Checked.** The medians and the changes computed from the four raw files without `benchstat` and without the harness agree with its output. The table regenerates byte for byte from the placed run directories. No placed file, the profiles decompressed included, holds a user name, a home path, a login, a cloud project or an address.

**What it does not show.** The scrape's benchmark has the pod without containers, so the lookups' share is two medians' difference set beside another benchmark's median, not a timed scrape of a pod with an environment. Upstream's sample has one engine. The time is one scrape in a benchmark, not the load of a running gateway.

**Next.** The gateway's images of `f4472fdc` and `aa91798f`, then the comparison on the cluster (P3-C).

## 2026-12-21 — #3818, third change: committed in the fork

**The commit.** `aa91798f`, one signed-off commit on `f4472fdc`, pushed to the fork on the branch of `docs/design.md`, section 5.23. Its three files are the blobs of the checked tree (entry below): +952 −46.

- Its tree is `0863a1e1`. The same commands, rehearsed in a scratch repository made from an export of `f4472fdc`, gave that tree; the scratch base's tree was the tree of `f4472fdc`, `a7942beb`.
- Its diff against the base is the patch file, but for the three `index` lines: the fork's clone abbreviates a hash to 8 digits, and the patch file has 7.
- A first commit of the same tree, `1b261eb6`, had a longer message. It was amended before anything was pushed. The branch on GitHub is at `aa91798f` (read through GitHub's API).

**Upstream** on 2026-12-22, read between 00:32Z and 01:07Z: main is still `f4472fdc`. #3818 is open with `triage/accepted`, and nothing was posted on it after the answer of 2026-12-19. Of the 74 open pull requests, 26 were updated since 2026-12-19, and none of the 26 changes a file under `pkg/metrics`. Pull requests have a DCO check besides the workflows' (seen on the head of #3893); upstream's `CONTRIBUTING.md`, `AGENTS.md` and `CLAUDE.md` at `f4472fdc` do not name a sign-off.

**Next.** P3-B: `f4472fdc` against `aa91798f` on a rented machine, as the run `pr3`, with the second benchmark; then P3-C.

## 2026-12-21 — #3818, third change: on the new main, with every check again

**The base** is `f4472fdc` now: the fork's main was synced on 2026-12-21, 17 commits past `d438dc6e`. The three commits after `92ab8332` change nothing under `pkg/metrics` or `pkg/cache`. `Makefile`, `.golangci.yml`, `go.mod`, `go.sum`, upstream's benchmark file and its sample are the same blobs at both commits.

**The patch** was made again from an export of `f4472fdc` with the patch file of 2026-12-19 applied: `runs/pr3818-3/f4472fdc/pr3.patch`, sha256 `adfc1675…`. The two files differ in the `index` line of `custom_metrics.go` and in its ten hunk headers, and in nothing else: 952 lines added and 46 removed, the same lines. No line of the change was touched. The two choices behind that are in `docs/design.md`, section 5.23, "Read again on 2026-12-21".

**Checks on the new base,** the list of 2026-12-19 again.

- The new patch applies to a fresh export and gives the built tree file for file. The eight reference copies are the new base's functions, once their renaming is undone.
- `gofmt`, `go vet` and `go build ./...` are clean at the base and with the patch.
- `go test` of the four package trees, plain and with `-race`, at the base and with the patch: the 36 packages that have tests pass each time.
- The new tests pass 30 times plain and 10 times under `-race`. The fuzz target ran 180 s, 2,405,064 executions, without a failure.
- The 23 deliberate bugs each fail a test, the tests of 2026-12-19. The names slice shared between calls now also fails upstream's new `TestDeleteEngineCounterReorderedLabels` (`pkg/metrics/custom_metrics_test.go:492` at `f4472fdc`), which reverses in place what `buildMetricLabels` returns (`:497` to `:499`).
- `golangci-lint` v2.13.1 on the patched export: 0 issues, exit status 0. The licence check passes. `go doc -all ./pkg/metrics` prints the same 1,785 lines at the base and with the patch.
- Allocations as the tests count them are those of 2026-12-19. `BenchmarkBuildMetricLabels` runs in a copy of the base, with 6 allocations in each sub-benchmark, and with the patch, with 3.

**A failed attempt.** The script of the deliberate bugs stopped at the ninth. The failing test prints a histogram's key, whose separator is the byte `0xff`, and the script read the output as UTF-8. With undecodable bytes replaced, all 23 ran again from the first.

**The 17 commits read against the patch,** by reading; the diffs outside `pkg/metrics` and `pkg/cache` were searched and not all read. Lines are those of `f4472fdc`.

- `EmitEngineMetricToPrometheus` builds a counter's labels with `buildMetricLabels` (`pkg/metrics/custom_metrics.go:614`), and the snapshot copies the names and the values before it keeps them (`:306`, `:371`). Nothing keeps or writes into a slice or a map that the changed functions return, but for the upstream test above.
- An upstream benchmark writes down the nine default names in sorted order (`custom_metrics_test.go:507`): the order of the patch's `podMetricLabelNames`.
- The patch's two new files declare no name that the new base's package has: the package compiles with them and its tests run.
- None of the patch's comments became untrue. Three are loose and stay as they are:
  - The copy of `EmitMetricToPrometheus` says `emitGaugeMetric` and `emitCounterMetric` are left as they are. Their bodies are, but they call the changed `buildMetricLabels`. So in that test a gauge's and a counter's labels come from the new code on both sides, and what the new code builds is compared with the copy by the test of `buildMetricLabels` itself.
  - The benchmark's comment calls the lookups those of `DefaultMetricLabels`; with the patch they are in `defaultMetricLabels`.
  - `benchmarkPod` says it returns the pod of `BenchmarkPodMetricsScrape`. It has that pod's name, namespace and label, not its UID, status or port label.

**The second comparison,** apart from the patch's own tests, again at `f4472fdc`, with a part for the new entry point: one test file put into the base's tree and into the patched tree, and what the two write compared.

- Labels of 300,000 random cases (600,000 lines), the gauge functions (577,860), exports and deletes through `EmitMetricToPrometheus` (235,251) and through `EmitEngineMetricToPrometheus` (30,000 calls, 266,541 lines), and three gathers around two scrapes of three pods through the worker (1,000, 1,005 and 710 lines): the same at the base and with the patch, and at the base twice.
- Four bugs put into the patched tree each change these files: two values swapped; values passed through whenever the number of names fits; an extra with a default's name kept; the role from the environment first.
- Through the new entry point a counter's export makes 7 allocations where it made 10, or 4 where it made 7 when the value has not changed; a gauge's 3 where it made 8; that of a metric read as a label's value none where it made 6.

**Counted again** on a scratch copy of `f4472fdc`, as on 2026-12-19: one scrape of the sample calls `buildMetricLabels` 28 times, for 4 gauges, 7 counters, 12 histograms and the 5 metrics that export nothing. The seventh counter is `http_requests_total` (`pkg/metrics/metrics.go:270`). 23 builds remain with the patch, counted too. By the arithmetic of section 5.23 a scrape should make 179 allocations fewer. Two smokes of `BenchmarkPodMetricsScrape` on the laptop (`-benchtime 100x`, one CPU) printed 12,477 and 12,296, and 12,476 and 12,297. They are smokes, not results.

**The tooling** multiplies by 23 since `22d6c4e` (`per_scrape` in `harness/scrapebench.py`). A smoke of the whole way passes on the new base: bundle, runner in smoke mode, import into a scratch folder, table, with the five checks of the machine relaxed that the smoke of 2026-12-19 relaxed. `uv run pytest`: 1,879 passed, 1 skipped.

- Left as it is: the list of functions for the line-level reports (`LIST` in `harness/scrapeimport.py`). It names neither the patch's `defaultMetricLabels` and `canonicalGaugeLabelValues` nor upstream's `SetCounterSnapshotMetric` and `mergeByEngineLabel`. It is written into the `list-meta.txt` of every placed run, so another list would change what an import of an earlier archive writes. A run places its raw profiles, so a listing of these functions is one `go tool pprof -list` on a placed file.

**A correction.** The entry of 2026-12-19 says the tests pass "in all 38 packages". The four patterns hold 39 packages at either base; 36 have tests and passed, then as now, and 3 have no test files.

**Next.** The commit in the fork, on a branch from `f4472fdc`; then P3-B and P3-C.

## 2026-12-21 — #3818, third change: the lint has run, and main has moved under the patch

**The lint** that was still open. `golangci-lint` v2.13.1, the version of upstream's `Makefile`, in Docker on `linux/arm64`, on an export of `d438dc6e` with `runs/pr3818-3/pr3.patch` (sha256 `bf5c6642…`) applied: 0 issues, exit status 0, after 69 s with empty caches. The tree it ran on is the built tree file for file.

- A control, on a scratch copy of that tree with one violation put into each of the patch's three files: an unchecked error in `custom_metrics.go`, an assignment without effect in each of the two test files. The same command reports the three and exits with 1.
- The kind node was stopped first. It had started with Docker and held 8.6 GiB of the virtual machine's 11.6 GiB, and a lint beside it is what ran that machine out of memory on 2026-12-15 (entry of that day).

**Upstream main has moved.** Read on 2026-12-21 between 15:46Z and 15:52Z through `gh api`: main is at `92ab8332`, 14 commits past `d438dc6e`, the base of the patch. `custom_metrics.go` is blob `bcedf847…` there, +132 −9 against the base's `072a794d…`, and all of that is one commit:

- #3653, merged on 2026-12-20 at 14:33Z as `db6b3253`. Its head was `907356d3`, not the `2dc9345d` that was read on 2026-12-19. It adds `SetCounterSnapshotMetric` with a collector of its own, and `EmitEngineMetricToPrometheus`, which the scrape worker calls at `92ab8332` in place of `EmitMetricToPrometheus`. There a counter builds its labels and sets a snapshot, and every other metric goes on to `EmitMetricToPrometheus`. The snapshot's set and its delete compare the names with the registered ones before they reorder, written in place, as the histogram's set already was.
- #3927, merged on 2026-12-20 at 20:24Z as `420d394d`, changes other files of the package: `http_requests_total` becomes one counter for the pod.

**What that does to the patch.** By `git apply`, `git merge-file` and `git diff --no-index` on copies of the three versions of the file; nothing was compiled or run on the new main.

- The patch file applies to the new `custom_metrics.go` as it is, with no whitespace error. The result is the file a three-way merge gives, and that merge has no conflict.
- It adds 60 lines and removes 46 on either base, and they are the same 106 lines.
- Of the 34 functions the file had at `d438dc6e`, one differs at `92ab8332`, `DeleteEngineMetricFromPrometheus`, which the patch does not change, and 7 are new. The eight functions whose bodies the patch changes are the same text at both commits, so the tests' reference copies are copies of the new base as well.
- None of the 14 commits adds a caller of `DefaultMetricLabels` outside tests. Two new upstream tests call `DefaultMetricLabels` and `buildMetricLabels`.

**Not known** until it runs on the new main: whether the package's tests pass there with the patch, the new upstream ones included; and the counts of a scrape, 27 builds and 12,337 allocations at `d438dc6e`, now that a scrape's counters take the snapshot's path.

**What follows.** `docs/design.md`, section 5.23, has this case under "Base": the section is read against the new file again. The fork's main is at `d438dc6e`, so an export of the new main needs it synced first. The checks of 2026-12-19 and the lint are then repeated on that export, and P3-B and P3-C take the new base.

## 2026-12-19 — #3818, third change: built and checked, with the tooling for its second benchmark

**The change** is a patch on an export of `d438dc6e`, `runs/pr3818-3/pr3.patch` (sha256 `bf5c6642…`). It is not a commit yet. It changes `pkg/metrics/custom_metrics.go` (+60 −46) and adds `metric_labels_test.go` (797 lines) and `metric_labels_benchmark_test.go` (95 lines). `go doc -all ./pkg/metrics` prints the same 1,777 lines at the base and with the patch, so no exported name is added. How it is built, and where that differs from the design, is in `docs/design.md`, section 5.23, "As built".

**Checks on the patch.**

- It applies to a fresh export, and the result is the built tree file for file.
- `gofmt`, `go vet` and `go build ./...` are clean. `go test` of `./pkg/metrics/... ./pkg/cache/... ./pkg/plugins/... ./pkg/controller/podautoscaler/...` passes in all 38 packages, plain and with `-race`.
- The new tests pass 30 times plain and 10 times under `-race`. The fuzz target ran 180 s, 2,407,323 executions, without a failure.
- The eight reference copies are the base's functions, once their renaming is undone.
- 23 deliberate bugs each fail a test. Two passed at first. The role read from the environment before the label passed because the function that reads it has no copy; a delete for a pod that always reorders passed because its test asked only for fewer allocations than before. Each got a test.
- Its `custom_metrics.go` merges with #3653's at `2dc9345d` without a conflict.
- `golangci-lint` has not run: Docker was not running.

**A second comparison,** apart from the patch's own tests: one test file put into the base's tree and into the patched tree, and what the two write compared.

- 300,000 random pods, routing contexts and extras: `buildMetricLabels` and `DefaultMetricLabels` give the same names, values and map (600,000 lines).
- 60 gauges through 120 calls each, with names in the registered order, in another order, fewer, more and repeated: the registry gathers the same (577,860 lines).
- 30,000 exports and deletes over every defined metric: the same (235,251 lines).
- Two scrapes of upstream's sample for three pods, then the replica gauges, then one pod leaving: the three gathers are the same (995, 1,000 and 712 lines).
- Four bugs put into the patched tree each change these files: two values swapped; values passed through whenever the number of names fits; an extra with a default's name kept; the role from the environment first.

**Allocations,** as the tests count them: a build of the labels makes 2 and 3 where it made 5 and 6; a gauge call with the registered names makes 2 fewer; a delete for a pod makes 3 where it made 8; the export of a metric that is read as a label's value makes none where it made 6. A smoke of `BenchmarkPodMetricsScrape` on the laptop (`-benchtime 100x`, one CPU) printed 12,338 allocations at the base and 12,160 with the patch; 176 fewer were expected. It is a smoke, not a result.

**The tooling** for P3-B (b) is in `2df713a`. `bench/make-scrape-bundle.sh pr ... --second-bench <file> <benchmark>` has the machine run that benchmark of the head's file at both commits, after the profiles, and the import and the table take its files.

- `uv run pytest` went from 1,473 to 1,879 tests, all passing.
- Without the option, the bundle of `pr2` is the same as before but for the lines that name this repository's commit and the two changed scripts.
- A smoke of the whole way on the laptop passes: bundle, runner in smoke mode, import into a scratch folder, table. Its numbers are not results. The import of a laptop's archive needed five of its checks of the machine relaxed in the smoke's driver; none of them is a check of the second benchmark.

**Next.** The lint; the commit in the fork; then P3-B on a new rented machine, since the one of the earlier runs is deleted.

## 2026-12-19 — #3818, third change: the answer on the issue, and what is chosen

**The answer** came on 2026-12-19 at 16:57Z, to the comment of 14:28Z: the simpler change, on main, independently of #3653, with the counters left to #3653. Its conditions:

- one source for the definitions of the default labels;
- the check of names against registered names shared by the gauge operations, deletion included;
- differential tests that cover reordered labels, extras that collide with defaults, and no pod;
- a benchmark on a pod with several containers and 50 to 100 environment variables, to show what the lookups in the pod still cost. A cache per pod is deferred unless that benchmark shows a benefit.

**Chosen,** as `docs/design.md`, section 5.23, records it:

- P3-A (a) with these conditions. Both delete functions take the shared check.
- The labels are built only when something is exported, which takes out 5 of the 27 builds of a scrape of the sample. This is not known on the issue. The pull request's text says it.
- P3-B (a) and (b): the scrape's benchmark as before, and a benchmark of `buildMetricLabels` alone on four pods: one without containers; one with three containers and 50 variables, none a role variable; the same with 100; and one as the RoleSet controller renders it, with the role variables first in every container (`pkg/controller/roleset/utils.go:236` at `d438dc6e`).
- P3-C (a): the protocol of section 5.20 as it is.

No reply was posted on the issue.

**Counted for the expected effect,** with `testing.AllocsPerRun` on an untouched export of `d438dc6e`: a build makes 5 allocations without extras and 6 with them, a reordering 2. The 5 builds that export nothing have one extra each. With the counts of the entry below, a scrape of the sample should make 176 allocations fewer of its 12,337. This is arithmetic, not a measurement.

**Upstream main** is at `a430c7e2`, three commits past `d438dc6e`. None of them changes a file under `pkg/metrics`.

**Next.** The scripts for the second benchmark; then the change, its tests and its benchmark.

## 2026-12-19 — #3818, third change: the reading, and a question to the issue

Change 3 of #3818 is the label work of each export. Its options are in `docs/design.md`, section 5.23. Nothing is chosen and nothing is built.

**Read** on 2026-12-19: upstream at main `d438dc6e`, 14 commits after #3893's merge; #3653 at `2dc9345d`; `client_golang` v1.20.2. `pkg/metrics/custom_metrics.go` is the same file at `018cc673`, the commit of the last measurement, and at main, so that profile is one of today's code (`results/scrape/pr2/m1-018cc673/`).

**What the profile and a count show.**

- `buildMetricLabels` holds 3.81 % of the worker's CPU samples and 5.27 % of its bytes, `orderedGaugeLabelValues` 2.21 % and 5.21 %.
- Inside `buildMetricLabels` the cost is the map that `DefaultMetricLabels` returns, the sort of its keys, and the slices. The lookups in the pod are 6 of its 286 CPU samples. The benchmark's pod has no containers, so its environment costs nothing there.
- One scrape of upstream's sample builds the labels 27 times and reorders the values of a gauge 40 times. All 40 times the names already equal the registered ones. 5 of the 27 builds are for metrics of which nothing is then exported. Counted on a scratch copy of `d438dc6e` with counters added.

**What follows.** The issue's sentence for this change is a cache of the pod's labels on the `*Pod`. A cache would save the lookups, which are small. Writing the default labels in their sorted order, without the map and the sort, and passing a gauge's values through when the names equal the registered ones takes out most of both functions without a cache. By arithmetic that is 161 of a scrape's 12,337 allocations, 8.9 % of the worker's bytes and 4.6 to 5 % of its CPU samples. It is not a measurement.

**#3653**, which the triage names as this change's base, is still open and about to change: a review of 2026-12-18 asks for a benchmark, and the author answered on 2026-12-19 that it comes first. It changes no line of the three functions. Its `custom_metrics.go` merges without a conflict with a copy in which all their lines are changed.

**The question.** A comment on #3818 of 2026-12-19, 14:28Z, gives these figures and asks whether the change may be made this way, on main, or whether the cache on top of #3653 is preferred. There was no answer at 14:31Z.

**Next.** The answer on the issue; then the choice of P3-A to P3-C.

## 2026-12-16 — #3893 merged

Read on 2026-12-16T14:07Z through `gh api`.

- **The review** of `018cc673` came at 05:07Z. It found the change correct, and it agreed that leaving out `TimestampMs` and `Summary` is no regression. Its one suggestion: say in the doc comment of `mergeEngineSeries` or `mergeFamilyEngines` that merged series may share values with the parsed ones, so that no later caller writes into them.
- **The second commit,** `299e046c`, adds that sentence to `mergeEngineSeries`: two comment lines, no code. The benchmark and the cluster comparison were not repeated. They stand for `018cc673`, and the pull request's text says so.
- **One writer more than the review names.** It calls `addSeries` the only writer into a merged series. The mean of a gauge is written there too (`pkg/metrics/engine_series.go:88` at `018cc673`), only for a group of more than one engine and therefore after `copyValue`. In the other files of `pkg/metrics` nothing writes into a parsed or merged value: `sglang_series.go` builds new ones, and the rest only reads.
- **The merge.** Approved and merged at 06:04Z, by squash, as `41c10195` on upstream main: two files, +489 −10, the same blobs as at `299e046c`. Its message is a shortened form of the pushed one.
- **The checks** at `299e046c`: DCO, the Go lint and unit tests, the Go integration tests, the Helm installation smoke, the installation end-to-end tests and the Envoy contracts passed. The Docker image build was skipped, and "AIBrix Bot" ended in `startup_failure` again.
- #3818 stays open for its third and fourth changes, which are not started. The third waits for #3653, which is still open.
- **Records.** The README's status line and contribution table, the blog draft's state paragraph and sections 5.19 and 5.22 of `docs/design.md` now say merged. The README's results table has no row for this change.

## 2026-12-15 — #3818, second change: the pull request is open, vllm-project/aibrix#3893

Opened on 2026-12-16 at 03:50Z, ready for review, from `018cc673` on `b443880f`: one commit, two files, +487 −10. The text says "Part of #3818 (change 2 of 4)" and carries the table of `results/scrape/pr2/` and that of `results/gateway-export/pr2/`. Upstream main has one commit more than the base, an end-to-end test, and none of the 71 other open pull requests changes the merge.

**Read at 03:55Z.** The DCO check had passed. The Go lint and unit tests, the Go integration tests, the installation tests and the Envoy contracts were running or queued. The repository's workflow "AIBrix Bot" ended in `startup_failure`, as it did on #3828.

**The automated review** made two points.

- `withoutEngine` does not copy `TimestampMs` and `Summary`, which it calls a loss of data. It is none: `copyWithoutEngine` did not copy them at the base either, nothing outside tests reads `TimestampMs`, and a summary family returns before the merge (`pkg/metrics/engine_series.go:49`). Copying them would change what the merge returns.
- The slice of labels could be made with its capacity. Counted on the code, that saves 8 allocations and 168 bytes of a scrape's 12,337 and 536 KiB, because most series keep one label. It is left out.

**Records.** The README's status line and contribution table, the blog draft's state paragraph and section 5.22 of `docs/design.md` name the pull request. The README's results table has no row for this change.

**Next.** The checks and the review.

## 2026-12-15 — #3818, second change: the cluster comparison passed

P2-C (b) of `docs/design.md`, section 5.22, by the protocol of section 5.20: the gateway built from the base `b443880f` and the one built from the change `018cc673`, one after the other on the same engines. The result is `results/gateway-export/pr2/`.

**The run**, on 2026-12-16 from 03:26Z to 03:31Z, in one session (`runs/gwexport-3`) with no repeat. The harness was at `3eed539`.

1. The engines were recreated as `cluster/vllm-dp2/` has them: one vLLM pod with two engines and one with one.
2. S0 under the base's image, then under the head's: 235 histogram lines for each engine pod and no percentile line, both times.
3. 20 requests with `random`, all 200: 11 served by the one-engine pod, 9 by the two-engine pod. The engines' histogram lines stayed unchanged for 10 s after 10.6 s.
4. S1 under the head's image, then under the base's: 241 histogram lines and 36 percentile lines for each engine pod, both times.
5. The gateway was set back to the pinned commit's image and the engines to `cluster/vllm`.

**The result.** Both states are valid and neither has a difference. The two reductions of S0 are byte-identical, 470 lines; so are the two of S1, 554 lines.

**Images**, both built in the fork's checkout for `linux/arm64`: the base's is `sha256:99f4b1de…`, the head's `sha256:c5e3cc06…`. The base's binary names the function `copyWithoutEngine`, the head's `withoutEngine` and `copyValue`. Each reading's gateway pod ran the local image of its tag.

**The cluster.** kind, node image `kindest/node:v1.32.0`, `arm64`, 10 CPUs and 11.6 GiB; AIBrix installed from `1d3b1b00`; engines `vllm/vllm-openai-cpu:v0.34.0-arm64`.

**Checked on the result.**

- Every page of the two-engine pod has series of both engines. In S1 all 16 histogram families of each of its engines have observations.
- A reduction of the four accepted pages made a second way, by regular expressions and without the harness's code, gives the four placed files line for line.
- Under both images the two-engine pod's 211 lines of vLLM histograms in S1 equal the sums of its two engines' lines. In 187 of them both engines are above 0.
- The engine pods' gauges and counters, which the protocol does not compare, have the same labels under both images, and the gauges the same values. Most of those values are 0 at rest, so this shows little.
- No other pod of the cluster restarted, and none was killed for memory.
- No placed file holds a user name, a home path, a login or an address.

**What it does not show.** Engines on GPUs, SGLang, the ModelClaim path, `linux/amd64`, the controller manager, and a gateway that routes requests while it is read.

**Next.** The text of the pull request, from `results/scrape/pr2/` and this table.

## 2026-12-15 — #3818, second change: the trial of a two-engine pod passed

The trial of `docs/design.md`, section 5.22, P2-C (b): a vLLM pod with two engines beside one with one engine on the local cluster, from 2026-12-16, 03:01Z to 03:09Z. It shows that the comparison can run this way. It is no result: the gateway kept the image it had, that of `1d3b1b00`.

**The set-up.** `cluster/vllm-dp2/`, with `vllm/vllm-openai-cpu:v0.34.0-arm64`, on the kind node with 10 CPUs and 11.6 GiB. The two pods of `cluster/vllm` were stopped first. The two-engine pod started before the other one.

**What happened.**

- The two-engine pod was Ready after 40 s and the one-engine pod after 31 s. Both stayed up for the 5 minutes that followed. No pod of the cluster restarted, and no process was killed for memory.
- The two-engine pod held 4,199 MiB of anonymous memory and the one-engine pod 2,216 MiB. The node used at most 8,858 of its 11,902 MiB.
- The two-engine pod's `/metrics` has 370 sample lines with `engine="0"` and 370 with `engine="1"`. Of 8 requests sent to it one by one, 4 went to each engine, and all 16 histogram families of each engine then had observations.
- `harness.gatewayexport smoke` read both pods: 219 histogram lines and 33 percentile lines for the two-engine pod, 213 histogram lines for the other. Nothing in it had to change.
- The gateway's 189 histogram lines of the two-engine pod's vLLM families equal the sums of its two engines' lines, by an ad-hoc script.
- The two pods of `cluster/vllm` are back, as `cluster/vllm/vllm.yaml` has them.

**Found on the way.**

- Between 2026-12-15, 23:47Z and 2026-12-16, 00:20Z the kernel had killed 111 processes of the cluster for memory, among them both vLLM pods, Redis and Envoy. That was while `golangci-lint` ran in a container of the same virtual machine, with about 3 GiB, and the limit was 9.7 GiB. None was killed afterwards. The limit is 12 GB now, and a build or a lint in Docker and the cluster do not run at the same time.
- By reading, vLLM's CPU engine does not start a second engine on a node with one memory node without two variables; section 5.22 names them. Starting it without them was not tried.

**Next.** The gateway's images of `b443880f` and `018cc673`, then the comparison (P2-C).

## 2026-12-15 — #3818, second change: the measurement

P2-B of `docs/design.md`, section 5.22: one scrape of the metric worker at the base `b443880f` and at the change `018cc673`. The result is `results/scrape/pr2/`.

**The run.** The bundle `runs/rf-scrape-bundle-pr2.tar.gz`, made at `b782c63`, ran on the rented machine on 2026-12-16 from 01:27:19Z to 01:34:30Z and finished ok.

- Machine: GCP `n2-standard-8` in `us-central1-a`, Intel Ice Lake (`Intel(R) Xeon(R) CPU @ 2.60GHz`, family 6, model 106, stepping 6), 4 CPUs online, 1 thread per core, 31.4 GiB; Debian 12; go1.22.6 `linux/amd64`. The machine was idle before the first round, and no round lost time to another guest.
- Upstream's `BenchmarkPodMetricsScrape` on upstream's sample: 10 rounds with the two commits interleaved, then one 60 s profile per commit. The machine fetched the base from upstream and the head from the fork, each by its hash.

**The numbers** (`m1-compare.txt`, n = 10 for each commit):

| `GOMAXPROCS` | Time per scrape | Bytes | Allocations |
|---:|---|---|---|
| 1 | 1.815 to 1.778 ms, −2.07 % (p = 0.000) | −5.21 % | −5.89 % |
| 2 | 1.647 to 1.609 ms, −2.33 % (p = 0.001) | −5.10 % | −5.90 % |
| 4 | 1.585 to 1.563 ms, −1.39 % (p = 0.000) | −5.33 % | −5.90 % |

Every p of the bytes and the allocations is 0.000. Section 5.22 had expected about 2 % less time, 5.0 % fewer bytes and 5.8 % fewer allocations. A scrape makes 13,109 allocations at the base and 12,337 with the change: 772 fewer, where 773 were counted from the code.

In the profiles, the merge takes 1.03 % of the worker's CPU samples instead of 3.02 %, and 1.31 % of its allocated bytes instead of 6.21 %.

**The import.** It ran in this repository's clean tree at `b782c63`. The two AIBrix commits came from a scratch bare repository filled from the fork's clone, so no command ran in the fork.

**Checked.** The medians and the changes computed from the two `raw.txt` files without `benchstat` agree with its output. The table regenerates byte for byte from the placed run directories. No placed file, the profiles included, holds a user name, a home path, a login or an address.

**What it does not show.** Upstream's sample has one engine, so nothing is measured for a pod with several. The time is one scrape in a benchmark, not the load of a running gateway.

**Next.** The trial of a pod with two engines on the local cluster, then the live-cluster evidence (P2-C).

## 2026-12-15 — #3818, second change: committed in the fork; the measuring scripts take the newer benchmark file

**The commit.** `018cc673`, one signed-off commit on `b443880f`, pushed to the fork. Its two files are byte for byte those of the checked patch (entry below): +487 −10. Upstream main has one commit more since then, `cd2721a6`, which changes an end-to-end test only.

**The scripts.** `bench/run-scrape-bench.sh` and `bench/make-scrape-bundle.sh` stopped on this base, because they pin the checksum of upstream's benchmark file and upstream's #3832 (`fdc7b0eb`) added a second benchmark to it.

- They take either version of the file now, and every commit of one run must have the same version. The older checksum stays, because the README's commands for the first change's numbers need it.
- `BenchmarkPodMetricsScrape`, the benchmark that is run, has the same text at `5303a54b` and at `018cc673`. The sample it reads is the same file at both.
- Two trial runs of a few seconds on the laptop finished, one at `5303a54b` and `f93b2311`, one at `b443880f` and `fdc7b0eb`. Their numbers are not results. With one commit of each version the runner stops before it builds anything.
- 1,473 tests pass and 1 is skipped, which needs Linux.

**Next.** The numbers (P2-B): `b443880f` against `018cc673` on the rented machine, as the run `pr2`.

## 2026-12-15 — #3818, second change: built on an export and checked

The second change, the one-engine merge without the copy (`docs/design.md`, section 5.22), is built with its tests on an export of upstream main `b443880f`. It exists as a patch outside the fork: `runs/pr3818-2/pr2.patch`, 545 lines, sha256 `71e1cd0f472cd62027a760e8d0e67ee1e93024159432b08e24d95a1f8ace05ef` (`runs/` is not committed). Nothing is committed in the fork, and nothing is posted.

**The change.** `pkg/metrics/engine_series.go` +20 −10, and a new test file, `pkg/metrics/engine_series_test.go`, 467 lines.

- `copyWithoutEngine` is split in two. `withoutEngine` makes the new series without the label and lets it share the parsed series' value. `copyValue` gives it a copy, with the copying code that was there. `mergeFamilyEngines` calls `copyValue` only when a second series joins a group.
- `addSeries`, `labelKeyWithoutEngine`, the mean and `mergeEngineSeries` are unchanged byte for byte. No exported name changes: `go doc -all ./pkg/metrics` prints the same before and after.

**The tests.**

- The new merge is compared with verbatim copies of the two functions it replaces: on 11 bodies of edge cases, on upstream's sample with all its families, on the same made into two and four engines, and through a fuzz target with 22 seeds.
- A test of its own checks that no parsed series is written, and that on the one-engine sample no value is copied.
- One test counts allocations: 581 instead of 1,681 for one merge of the whole sample with one engine. With four engines the two versions differ by a few either way.

**Checks.** On the tree the change was built in, and on a second export with the patch applied; go1.22.6, `darwin/arm64`.

- `gofmt -l`, `go vet` and the build report nothing.
- The tests of `pkg/metrics`, `pkg/cache` and `pkg/controller/podautoscaler` pass, plain and under `-race`. The new tests pass 30 times in a row, and 10 times under `-race`.
- Fuzzing for 180 s, 2,692,060 executions, found no failure.
- `golangci-lint` v2.13.1 on the whole repository, in Docker on `linux/arm64`: 0 issues. The licence check passes.
- Deliberate bugs, each applied alone: 21 of 23 fail the tests. The two that pass take the mean of a group of one, which divides by 1 and writes the same number back.
- A second comparison does without the tests' reference. The whole fetch ran on both trees for 1,526 pages: upstream's sample, the page captured from vLLM 0.34, both made into 2 to 8 engines, and 1,500 random pages. What it returns is the same byte for byte. Of three deliberate bugs, two changed its output and the third ended it with a nil pointer.
- Merging the 22 families that the gateway reads takes 175 allocations instead of 948, 773 fewer. Section 5.22 had 773 from counting by hand.

**Found on the way.**

- The first lint run hit the 5 minutes of upstream's `.golangci.yml` and ended with exit status 4, after it had printed "0 issues.". It does not count; the later runs had `--timeout 30m` and ended with 0.
- The first check on the second export had tested the unpatched code. `git apply` in a folder inside this repository skipped every file and returned 0. It was redone with a repository of its own there.
- The first version of the tests let two bugs pass that can change a result or undo the change: labels in another order, and histograms copied at the first series again. Both are caught now.
- A check that compared every pointer of the parsed series was replaced. It made the test file 36 lines longer, and it missed a merge that builds its result in the parsed slice.

**Not verified.**

- Nothing ran on `linux/amd64`. No benchmark beyond a smoke, and no live-cluster run (P2-B and P2-C).
- `addSeries` and `labelKeyWithoutEngine` are on both sides of the tests' comparison, so a mistake in them would not show there. They did not change.
- Few of the fuzz target's bodies parse, about 14 % when it was counted. Several engines and missing `_sum` lines rest on the seeds and on the random pages.

**Next.** The change is read line by line and committed in the fork; then the numbers (P2-B), the trial of a two-engine pod and the live-cluster evidence (P2-C).

## 2026-12-15 — #3818: the second change taken up; its design chosen

`docs/design.md`, section 5.22. All of it is by reading: nothing is built and nothing ran.

**Read first**, on 2026-12-15 through `gh api`, at upstream main `b443880f`, 34 commits after `5303a54b`.

- `pkg/metrics/engine_series.go`, which the second change is about, is the same blob at both commits. Of the 70 open pull requests none changes it. #3653, which the third change waits for, is still open.
- `CONTRIBUTING.md`, `AGENTS.md`, `CLAUDE.md` and the pull-request template are unchanged.

**What the merge copies.** On upstream's sample one scrape merges 22 families with 24 series. 21 of the families have one series, so nothing is ever added to their copies. 217 histogram buckets are copied, or 211 on the page captured from vLLM 0.34. Two ad-hoc scripts, written separately, gave the same counts. In the profile of `4d8f5a26` (`results/scrape/pr12/m1-4d8f5a26/`) the merge holds 2.77 % of the worker's CPU samples and 6.20 % of its bytes; copying the values is 2.0 and 5.0 points of that, building the group keys 0.31 and 0.55.

**Chosen.**

- P2-A (a): one path, which copies a group's value only when a second series joins the group.
- P2-B (a): the measurement of the first change, with its method unchanged.
- P2-C (b): section 5.20's comparison, with one of the two engine pods replaced by a vLLM with two engines. If such a pod does not run here, two one-engine pods as before.

**Found on the way.**

- A separate fast path for one engine would not give the same result for every page. The parser keeps two lines of a gauge with the same labels as two series (`text_parse.go:407`, `prometheus/common` v0.55.0), and today's merge adds them up.
- Two mistakes in writing the change would end the gateway's process, because the metric worker has no `recover`: adding into a histogram whose page has no `_sum` line, and making room for one label fewer on a series that has none. Both become test cases.
- A merge that forgets the copy still gives the right numbers. So a test of its own checks that no parsed series is written.
- The merge also runs in the controller manager, through its cache and its pod autoscaler.
- `bench/run-scrape-bench.sh` would stop on the new base. It pins the checksum of upstream's benchmark file, to which upstream added a second benchmark; the one that is run is unchanged.
- Comparing the engine pods' gauges on the cluster as well would show little. In the four accepted pages of `runs/gwexport-2` three of the four scraped gauges are 0 and the sleep state is 1, every time.
- With two engines vLLM shifts the second one's event ports by one (`vllm/distributed/kv_events.py:572` at v0.34.0), onto the first one's replay port in this cluster's setup. The two-engine pod runs without KV events.

**Expected, by arithmetic and not measured.** About 2 % less time per scrape, 5 % fewer bytes and 5.8 % fewer allocations.

**Not verified.**

- Whether a third engine fits the kind node. Two are the most it held so far (section 5.1), so the trial makes the KV cache smaller.
- That the measuring and comparing tools work at `b443880f`; no export of it was made.

**Next.** The change and its tests on an export of the base; the trial of the two-engine pod.

## 2026-12-13 — #3828 merged

Read on 2026-12-13T13:51Z through `gh api`.

- The maintainer approved the pull request on 2026-12-13T05:01Z and merged it at 05:02Z, by squash, as `c099b00e` on upstream main: one commit with the message of `f93b2311` and its three files (`custom_metrics.go`, `types.go`, `histogram_export_test.go`; +588 −16).
- No comment came with the approval. The second round's push of 2026-12-12 was the last change.
- #3818 stays open: its other three changes (the one-engine merge, the label cache, the reuse of unchanged families) are not started. They start from a main that has #3832, which changed `pkg/metrics/engine_fetcher.go` on the scrape path.
- The README's status line and contribution table, the blog draft's state paragraph and `docs/design.md` 5.19 now say merged. The results table's row for this change is unchanged: it measures the version that was merged.

## 2026-12-12 — Corrections to the entry below on #3828's new head

- "None had failed" holds for the six checks named there. The upstream repository's workflow "AIBrix Bot" ended in `startup_failure` at `f93b2311` (three runs, 15:05Z to 15:11Z), as it did at `90497457`, so the change is not the cause. The Docker image build was skipped.
- The 10.1 to 11.6 s after an idle reset are mostly the harness's fixed wait: it sleeps 10 s after the reset (`harness/evict.py`, `--reset-wait-s`), and the first probes went out 10.24, 10.14 and 10.23 s after it. The number says nothing about how long real traffic would leave the view stale. The blog draft says so now.
- The limits on the gauges and on a busy engine are new in the blog draft, not "in it again": no committed version had them.

## 2026-12-12 — #3828: the new head is pushed; the README's row and the blog draft follow it

**The push.** Times from GitHub's API. The pull request's head is `f93b2311`, force-pushed at 15:05Z in place of `90497457`: one commit on `5303a54b` whose tree (`a1daeaa9`) is that of `4d8f5a26`. The title is "[Misc] Parse histogram bucket bounds twice per export instead of four times" since 15:08Z. The description is replaced: it carries the `pr12` benchmark table and the new cluster table. A comment of 15:19Z says what was pushed.

**Read at 2026-12-12T15:44Z.** Open and not merged; the two reviews are of `90497457`, none is of the new head, and there is no approval and no answer to the comment. Six checks had passed and none had failed: DCO, Go lint and unit tests, Go integration tests, the Helm installation smoke, Envoy contracts and, at 15:39Z, the installation end-to-end tests.

**What the repository's text now says.**

- Row 7 of the README's table reads `results/scrape/pr12/` and `results/gateway-export/pr12/`: time −5.36 % to −5.22 % and bytes −6.48 % to −6.31 % per scrape, both export states valid with no difference. It says that the bounds are parsed twice per export, not four times. The other six rows are unchanged.
- The scrape and the export name two commits, `4d8f5a26` and `f93b2311`. The script accepts them only as a stated pair with the same tree, whose source is the next entry; any other pair stops it.
- The README's sections on the upstream contributions, on reproducing and on verification, and the blog draft, describe the new head. `docs/design.md`: amendments in 5.19, 5.20 and 5.21.
- The blog draft has no fixed word limit any more (`docs/design.md`, 5.21, RD-C). Limits of the results that had been left out for length are in it again: the timing runs cannot show that the gauges behind "idle" were present, a busy engine was not measured, and the 10.1 to 11.6 s after an idle reset depend on when the next probe reached the pod.
- `results/scrape/pr1/`, `results/scrape/pr11/` and `results/gateway-export/pr1/` stay as they are.

**Checked.** `pr-table` on the two `pr12` run directories gives the placed `m1-table.md` byte for byte, and the table and the four reductions made again from `runs/gwexport-2` equal the placed files.

**Not checked.** Fetching `4d8f5a26` from the fork's branch `exp-3828-v2`, as the README's reproduction says, was not run.

**Next.** The review of the new head.

## 2026-12-12 — #3828: the cluster check at the new head passed

**The new head** is `f93b2311` in the fork, local and not pushed: one signed-off commit on `5303a54b` with the tree of `4d8f5a26` (`git diff 4d8f5a26 f93b2311` lists no file) and the message that says "twice per export instead of four times".

**The run**, on 2026-12-12 from 14:02Z to 14:05Z, in one session (`runs/gwexport-2`), with no repeat and every command at exit 0. The harness was at `57108f2`, which has the amendment of 2026-12-11 (an engine page must hold a histogram line).

1. The engines were recreated: new pods, restart count 0.
2. S0 under the base's image, then under the head's: 235 histogram lines for each engine pod and no percentile line, both times.
3. 20 requests with `random`: all 200, 10 served by each engine. The engines' histogram lines stayed unchanged for 10 s after 10.5 s.
4. S1 under the head's image, then under the base's: 241 histogram lines and 36 percentile lines for each engine pod, both times.
5. The gateway was set back to the pinned commit's image, and the node was stopped.

**The result** (`results/gateway-export/pr12/`). Both states are valid and neither has a difference. The two reductions of S0 are byte-identical: 470 lines in 11 families, every value 0. So are the two of S1: 554 lines in 12 families, 72 of them percentile lines, 504 with a value other than 0.

**Images.** The base's is the image of the first check (`sha256:55062669…`); the head's was built from `f93b2311` (`sha256:10080492…`). Each reading's gateway pod ran the local image of its tag.

**Checked on the result.**

- A reduction of the four accepted pages made a second way, by line prefix and regular expressions, gives the four placed files byte for byte.
- The table made again from the session equals the placed one, apart from the output path it prints.
- No placed file holds a user name, a home path, a login or a host name.

**Next.** The description, from `results/scrape/pr12/` and this table; then one push for the round.

## 2026-12-12 — #3828: the second review round; the variant with the capacity is taken

Read on 2026-12-12T13:47Z through `gh api`: the pull request is open at `90497457`, checks passed, no approval. The maintainer answered on 2026-12-11T19:18Z.

- He asks for the variant with the preallocated capacity (V2, `4d8f5a26`): about 1 % of a scrape is not worth a second path that has to stay equivalent to `Set`.
- In the variant `Set` still parses for itself, so an export parses twice, down from four. The title, the commit message and the description say "once" and are to be changed.
- The cluster check is to run again at the new head, and the description's numbers are to be updated.
- The handling of the test file's copies is agreed: those of `SetHistogramMetric` and `Set` go now, that of `GetPercentile` in the last pull request of the series.

Chosen (`docs/design.md`, 5.19, P1-J to P1-L): one commit on `5303a54b` with the tree of `4d8f5a26` and a new message; the description's benchmark table is that of `pr12`, with the statement that `4d8f5a26` and the head have the same tree; the title becomes "[Misc] Parse histogram bucket bounds twice per export instead of four times".

- Upstream's `CONTRIBUTING.md`, `AGENTS.md`, `CLAUDE.md` and pull-request template are unchanged since `5303a54b`. Upstream merges by squash: #3774 was merged as `4aa5a934` with its one commit's message.
- Main is 8 commits ahead of `5303a54b` (`dd95c2d8`). None touches `custom_metrics.go`, `types.go` or the test file, so no rebase. #3832 changed `pkg/metrics/engine_fetcher.go`, on the scrape path: the later changes of #3818 start from a main that has it.

Next: the commit in the fork, kept local; the cluster check of section 5.20 at it; the description. Nothing is pushed yet.

## 2026-12-11 — Checkpoint 2's changes reviewed: 27 findings, and what changed

A fresh-context review of checkpoint 2's changes (`de4dfcf..abdb0fc`) found 27 points in five parts: the fault scenarios and their checks (4), the GPU measurements and the routing-cost benchmark (3), the scrape-path measurements (3), the first change for #3818 and its evidence (3), and what the repository tells a reader (14). Apart from the reconnect statement below, no reported number changes, and every stored run is still valid under the rules added.

**The summaries and the README's table** (`harness/wrapup/`, `harness/ttft.py`).

- Lost events. The 2026-12-08 entry's "connected again within 0.04 to 0.62 s" is a set of poll readings. `reconnect_s` starts after the rule's deletion and the listing of the rules that follows it, and the harness polls every 0.5 s. The nine reset runs read 0.04 or 0.05 s in 6 runs and 0.6 to 0.62 s in 3. The headline is now "9 of 9": the connection was open again on a new local port by the second poll, at most 0.62 s after polling began; that is an upper bound, not a reconnect time. The three half-open runs also record 0.04, 0.05 and 0.04 s, on the same local port as before the blackout: no reconnect.
- Restart, the fix's arm. In 6 of the 18 runs no request reached a restarted pod, so their 0 stale requests are 0 of 0; the README's row now says so. One pod that got no request has no stale-score reading, so for it the evidence is the log pattern alone; the summary no longer says that zero stale scores are the evidence for every such pod.
- Restart, the burst runs of 2026-12-01. They predate the fresh-prefix check (`harness.scenario.fresh_check`, `ce891e7`, 2026-12-02). In them the first warm request of 4, 12 and 12 of the 12 prefixes already reused cached blocks, left in the engines' caches before the run, so the burst rule of today, which counts a run only if no prefix is stale, would count none of them. Their 6 of 6 stays as stored: the restarted engine's cache was empty, so a score above 0 on it came from stale entries.
- GPU engines. The finding states its limits: only the gateway with the fix ran, so the base's stale window after a restart was not reproduced on GPUs; the restart was the stand-in's (`docs/design.md`, 5.12); whether async scheduling was on was not read.
- The cost of a wrong route. The headline value is the median of the 30 per-pair cold-minus-warm differences, not the difference of the two medians; the README and the summary now say so. On the L4 at 8,192 tokens the difference of the medians is 2,448.7 ms, against the 2,444.5 ms reported.
- Routing cost against fleet size. The finding said "in proportion to the pods" for any growth between 0.8 and 1.5 times the pods' growth. It now prints the measured growth: 1.18 and 1.21 times the pods' growth from 16 to 4,096 pods, for least-request and load-balance.
- The eviction and GPU summaries counted an invalid run in their headline counts. An invalid run is now left out of every count and named. All stored runs are valid, so no count changes.
- Row 7 skipped a `benchstat` row without a significant change (`~`) without an error. It now reads such rows, stops on a row it cannot read and on GOMAXPROCS values that differ between the units, and says "decrease" only of significant rows. The row is unchanged.
- No test compared a committed summary with the run files. `tests/test_wrapup_committed.py` now recomputes each of the five from `runs/` and compares it with the committed `summary.json`, ignoring only the `WORKLOG.md@<commit>:<line>` citations.
- `harness.ttft.validity` checked the engine counters only for the lengths that had a record. It now requires a record for every length, and the wrong-route summary counts a run's `aborted` as a problem. Both stored runs still pass: 5 records each, every one with 95 successes and 95 TTFT counts, and no preemption.

**Tests of the core checks.** Five rules had no test that fails when the rule is disabled: the subscriber's replay checks fetching nothing (`harness/evictcheck.py`), the gateway's `Subscribed` line before the warm phase (`evictcheck.py`), the range of batches a replay covers (`harness/lostcheck.py`), the per-pod sum against the counter (`load_check`, `harness/scenario.py`) and the reset before batch 0 (`first_batch_check`, `scenario.py`). Each now has one; the rules are unchanged. In `harness/gatewayexport.py` an engine page with no histogram line is now a problem: two empty pages compared equal and showed nothing. Every engine page in `runs/gwexport-1` has 317 histogram lines (S0) or 342 (S1), so both states stay valid. Four guards of `harness/routeloop.py` got tests: the two thresholds of the loop label, the larger off window in the K12 cross-check, the refusal to re-run a complete cell-round, and the filter of unacknowledged rows. The file is unchanged; its sha256 is still the verdict script's in `results/scrape/m3-20865462/meta.txt`.

**Statements of this log that need a correction.**

- 2026-12-08, "The cost of a wrong route". Both timing runs started before `d08050e`, which made the preflight require `vllm:num_requests_running`, `vllm:num_requests_waiting` and `vllm:num_preemptions_total` on the engine's `/metrics`. `parse_prometheus` (`harness/cluster.py`) reads a missing series as 0. So "found the engine idle" and "no request was preempted" rest on series that the run files cannot show were present. The success counter rose by 95 at every length, so `/metrics` was read. Whether the GPU engines exported the three series is not settled without an engine run.
- 2026-12-08, "Corrections to the checkpoint 2 entries", says every reported number was recomputed and holds. One did not: the fleet-size entry's "193.8 to 300.9", which is 300.8 in `results/fleet-bench/table.md` (found in the 2026-12-11 entry on the README's results).
- 2026-12-11, "#3828: the variant measured". "Within about 0.3 points of the head's time" holds for the geomeans: −5.29 % in `pr12` against −5.61 % in `pr1`, 0.32 points. At GOMAXPROCS 1, 2 and 4 the gaps are 0.10, 0.49 and 0.37 points (`results/scrape/pr1/m1-compare.txt`, `results/scrape/pr12/m1-compare.txt`).
- 2026-12-10, "M3 run". The O1 draft for 1 CPU and 32 pods in `results/scrape/m3-20865462/upstream.md` gives the decision p99 of 217.081 ms and names only the CPU limit and the refresh interval as levers. It leaves out that 97,339 of the 103,152 decisions counted in that cell's loop-on windows, about 94 %, took more than 100 ms of service time (`table.md`). That fits the 100 ms timeout on each Redis read (`runningRequestsReadTimeout`, `pkg/cache/cache_running_requests.go:106` at `20865462`). The draft is not to be posted as it stands. The file stays as generated.
- Dates. The 2026-12-09 entries on #3818 describe events of 2026-12-10 in UTC: filed at 00:49Z, `triage/accepted` at 02:38Z. The 2026-12-10 entries on the live-cluster evidence and the pull request describe events of 2026-12-11 in UTC: the session from 02:08Z, the pull request opened at 03:04Z. The sentence at the top of this file says how the dates are kept.

**`docs/design.md`.** Amendments in 5.11 (the validity of a timing run), 5.12 (the `Replayed` line before a run), 5.13 (what `reconnect_s` measures), 5.17 (its status line), 5.20 (pages without histograms, and a failed read of the gateway's page: 0 of the 8 reads failed in `runs/gwexport-1`) and 5.21 (what the summaries and row 7 now check).

**Upstream, read at 2026-12-11T19:19Z.** #3828 is open with its head `90497457`: two reviews that comment (a bot and a contributor) and no approval. At 19:18Z the maintainer who accepted #3818 answered the measurement of the variant: about 1 % of a scrape is not worth a second path; go ahead with the variant plus the slice's capacity, which is V2 (`4d8f5a26`). They also ask for the title and description to say that an export parses twice, not once, and for the cluster check to run again at the new head.

**Next.** Row 7 and `results/gateway-export/pr1/` measure the head `90497457`. With V2 as the head, both are measured again and the row is made from the new files.

## 2026-12-11 — The README's results table, the summaries and the blog draft are committed

Five commits: `e8aa16e` (`harness/wrapup/` and its tests), `0389456` (CI), `6175355` (`README.md`), `eb76143` (`docs/blog.md`), `b2df7e9` (the five summaries under `results/`).

- The table's rows are shortened to one or two headline numbers each, 519 to 916 characters where they were 784 to 1,425; a test fails when a finding passes 150 characters or a headline cell 250. Every number is still read from a committed file.
- The tests that recompute from the run files are skipped while `WORKLOG.md` has uncommitted changes.
- CI checked out one commit only, and two tests of the pull-request tooling (`c99995f`) read a file at a parent commit: in a depth-1 clone 12 tests fail. CI now checks out the full history. The failure had not shown because nothing was pushed since; the check of `c99995f` had run in a full clone. The fix was tried in clones, not on GitHub.
- The summaries were committed last, after the scripts and the README that read them, so the four commits before `b2df7e9` do not pass the README's check on their own. The head does: in a fresh clone of it, 1,399 passed and 6 skipped, and the README's block matches the script.
- Row 7 of the table reads `results/scrape/pr1/` and `results/gateway-export/pr1/`, the pull request's present head. If the pull request takes the variant, it is regenerated from the new measurement.

## 2026-12-11 — #3828: the answer to the first review is posted

Posted on the pull request at 14:39Z. It gives the two `benchstat` comparisons as placed (`results/scrape/pr11/`, `results/scrape/pr12/`), says that the variant allocates the same and takes about 1 % longer per scrape, and leans to the variant with the capacity: about 1 % of a scrape against a second path that has to stay equivalent to `Set`. It offers to push the two commits, run the cluster check again at the new head and bring the description up to date. It also answers the two questions: the copies of `SetHistogramMetric` and `Set` go with the variant and the copy of `GetPercentile` in the series' last pull request; and with the percentile gauges off by default no gain in time is left from this change.

For that last point: #2569's part on the percentile gauges has no pull request, and the issue's last comment is of 2026-11-08, on its second part.

The pull request's head is unchanged, `90497457`. V1 and V2 stay on their own branches in the fork until the reviewer answers.

## 2026-12-11 — #3828: the variant measured; the second path is worth about 1 % of a scrape

V1 and V2 are two commits in the fork on branches of their own, outside the pull request: `8906b7ff` on the head `90497457`, and `4d8f5a26` on it. Two runs of M1 on the rented machine, one after the other, each finished ok in one boot (13:45Z to 13:53Z, 13:54Z to 13:59Z); the imports ran in a clean clone at `6534ee0`.

| Run | Compared | Time per scrape at `GOMAXPROCS` 1, 2, 4 | Bytes | Allocations |
|---|---|---|---|---|
| `pr11` | the head `90497457` to V1 `8906b7ff` | +1.13 %, +1.25 %, +0.74 % (p = 0.001, 0.003, 0.029) | no difference (p 0.25 to 0.63) | no difference (p = 1.0) |
| `pr12` | the base `5303a54b` to V2 `4d8f5a26` | −5.36 %, −5.22 %, −5.29 % | −6.41 %, −6.48 %, −6.31 % | −1.91 % |

The table is `results/scrape/pr11/m1-compare.txt` and `results/scrape/pr12/m1-compare.txt`, n = 10, every p of `pr12` 0.000.

- The variant allocates the same as the head and takes about 1 % longer: that is what the second path buys.
- With the capacity, the variant is within about 0.3 points of the head's time against the base (−5.5 to −5.7 % in `pr1`), with fewer bytes and allocations. This compares two runs: the same base took 1.917 ms per scrape on 2026-12-10 and 1.960 ms now, so only percentages within a run are compared, and V2 against the head was not measured.
- The machine fetched `90497457` as a base from upstream by its hash; it is reachable there through `refs/pull/3828/head`.
- 7,494 to 7,561 samples under the focus in each profile; each run's `pr-table` command reproduces its table; no placed file holds a user name, a home path, a login or an address.

**Next.** The numbers go to the reviewer, whose choice it is (5.19, P1-G (a)).

## 2026-12-11 — #3828: the reviewer's variant built and checked on an export; not committed anywhere

Two versions on an export of the head `90497457` (`runs/pr3818-1b/`, not committed): V1, the reviewer's variant, and V2, V1 with the capacity for the slice in `parseHistogramBuckets`.

- Against the base `5303a54b`, V1's `custom_metrics.go` differs in one hunk of the histogram branch of `EmitMetricToPrometheus`: after `SetHistogramMetric`, which is called as before, the bucket keys are parsed once, and the three percentiles come from that parse. `types.go` keeps the split of `GetPercentile`. The test file loses its copies of `SetHistogramMetric` and `histogramCollector.Set`, which are no longer replaced, and keeps the copy of `GetPercentile`.
- The histogram is now stored by the base's own code, so that part is unchanged by construction; the tests compare the percentiles and the gauges with the copy of the base's code.
- The head's comment on `parseHistogramBuckets` says the parse also serves the histogram; that is no longer so. A version with the comment corrected is the one prepared for the commits.

**Checked** on fresh exports: the patches apply to the head and to the base and give the same trees; `gofmt`, `go vet` and the build are clean; the tests of `pkg/metrics` and `pkg/cache` pass, and those of `pkg/metrics` with `-race` for V1 and V2; a minute of the fuzz target, 595,820 executions, found nothing; the percentile loop's slice still does not escape; ten deliberate bugs each failed a test. The tests need `-ldflags=-linkmode=external` on this macOS, as before. Two commits made with `git apply --index` in a scratch repository give the tree that was tested.

The machine can fetch `90497457` as a base from upstream by its hash: it is the tip of `refs/pull/3828/head`, as long as that branch is not force-pushed.

**Not done.** Nothing is committed in the fork, measured or answered upstream. The options of 5.19 (P1-G, P1-H, P1-I) are not chosen.

## 2026-12-11 — #3828: every check passed; the first review asks for a smaller variant

Read from GitHub at 05:36Z (`docs/design.md`, 5.19, "The first review of the pull request").

- All checks passed on `90497457`: DCO, the Go lint and unit tests, the Go integration tests, the installation tests, the Envoy contracts. It is the first run of the change's tests on `linux/amd64`.
- A contributor traced the equivalence by hand and found the export unchanged.
- The maintainer who accepted #3818 ran the tests and the benchmark: allocations −1.5 %, bytes about −4.6 %, time too noisy in three rounds. They ask whether the second path is worth carrying, and tried a smaller variant: the export parses once for the three percentiles and always calls `SetHistogramMetric` as before, so `setParsedHistogramMetric`, `setParsed`, the split of `store` and the fallback branch go. In their rounds it allocates the same as the head. They ask for the variant against the head with `benchstat`, 10 rounds.
- Per histogram export: the base parses the keys four times and sorts three times; the head parses once and sorts once; the variant parses twice and sorts once.
- Two more questions: what happens to the test file's copies of the replaced code when the series ends, and how much of the change is left if #2569 turns the percentile gauges off. #3818's own text answers the second: `GetPercentile` and the repeated parsing go with the gauges.
- Of the automated review's three suggestions, both readers would take the capacity for the slice in `parseHistogramBuckets`. The array for the percentile loop changes nothing: on the head the compiler reports that the loop's slice does not escape (`go build -gcflags=-m ./pkg/metrics/`).

Options P1-G, P1-H and P1-I are proposed, not chosen. Nothing is answered upstream, and the pull request's head is unchanged.

## 2026-12-11 — The README's results and the blog draft: built and checked, not committed

In the working tree: five summaries under `results/` (restart, eviction, lost events, the cost of a wrong route, GPU engines), each written by `uv run python -m harness.wrapup summary <experiment>` from its run files; the README's table of seven rows between two markers, written by `uv run python -m harness.wrapup readme`; the README's other sections brought up to date; and `docs/blog.md`, 2,998 words.

**Checked.**

- The five summaries regenerate byte for byte from their commands.
- Every headline number of the summaries equals the line of this log it cites, read at `5638e6d`.
- In a clean clone without `runs/`, as CI has it: 1,375 passed, 6 skipped, and the README's block matches the script.
- Of the 94 numbers listed for the post, each is on the line of the post and in the source line the list names; three of them were checked by hand.
- No changed file holds a user name, a home path, a login or an address.

**Found while the summaries were built.**

- A run row's `aibrix_commit` is the HEAD of the local AIBrix checkout, not the gateway that ran: in `runs/arm-b2` the rows record `c0aa8a82` while their gateway image is `1ec8682d`. The summaries take the commit from the gateway image.
- A few values this log gives are in no run file: one timestamp of 2026-12-01, the cost of the GPU validation, an image digest. The summaries list them and use none.
- The entry of 2026-12-08 on fleet size gives the scorer without the sync index as "193.8 to 300.9"; in `results/fleet-bench/table.md` the full-score column has 193.8 and 300.8, and 300.9 is another column's.

**Not checked.** The code of `harness/wrapup/` was not read line by line; its output was. The README's new commands for reproducing were not run.

**Open.** The rows of the table are long, 784 to 1,425 characters; whether they are shortened is not decided.

## 2026-12-10 — The README's results and the blog post: what they hold

`docs/design.md`, section 5.21. The README's results table gets one row for each part of the measured answer of section 5.5: restart, eviction, lost events, the cost of a wrong route, the validation on GPU engines, routing cost against fleet size, and the optimisation. A script writes it between two markers, and a test fails when the README and the script disagree.

The fault experiments' numbers are in this log and their run files under `runs/`, which is not committed. For each experiment a script writes a small summary under `results/` from its run files, with their names and sha256; the run files stay uncommitted. Where the run files no longer give a number this log reports, the row says so and takes no number.

The blog post is one post in the order of the question, with the existing figures and no new experiment; its draft goes to `docs/blog.md`.

Nothing of it is built yet.

## 2026-12-10 — #3818: the first pull request is open, vllm-project/aibrix#3828

Opened on 2026-12-11 at 03:04Z, ready for review: `[Misc] Parse histogram bucket bounds once per export`, one signed-off commit, `90497457`, 3 files, +693 −18, "Part of #3818".

- Its text carries the `benchstat` comparison of `results/scrape/pr1/m1-compare.txt` and the table of `results/gateway-export/pr1/table.md`, and describes the cluster comparison in words; nothing links into this repository.
- Checked just before: no pull request does the same; #3818 still has `triage/accepted`; the template had not changed.
- Upstream's main had moved by one commit since the base, `91426023` (#3827: a documentation page, its translation and a sample manifest). The branch was not rebased, so that the head stays the commit that was measured and run on the cluster. The pull request is mergeable as it is.
- Two other open pull requests touch the same files: #3653, in other lines of `custom_metrics.go` (5.19), and the draft #3473, in other parts of `types.go`.
- At opening: DCO passed; the Go tests, the lint and the installation tests were queued. They are the first run of the change's tests on `linux/amd64`.

**Next.** CI's results and the review. Pull requests 2 to 4 stay deferred.

## 2026-12-10 — #3818: the live-cluster evidence ran and passed

**The code** is `harness/gatewayexport.py` at `cdc9303`. After the smoke it gained what a reading records about the code and the cluster: the harness commit, the node's versions and the engines' image, with two lines of the table for them and no change to a rule. Against the version checked before, the reduction, the comparison and every rule are the same text (28 functions), and the full suite passed in a clean clone (1,270 passed, 1 skipped).

**The run**, on 2026-12-11 from 02:08Z to 02:12Z, in one session (`runs/gwexport-1`), with no repeat and every command at exit 0:

1. The engines were recreated: new pods, restart count 0.
2. S0 under the base's image, then under the head's: 235 histogram lines for each engine pod and no percentile line, both times.
3. 20 requests with `random`: all 200, 10 served by each engine. The engines' histogram lines stayed unchanged for 10 s after 10.5 s.
4. S1 under the head's image, then under the base's: 241 histogram lines and 36 percentile lines for each engine pod, both times.
5. The gateway was set back to the pinned commit's image.

**The result** (`results/gateway-export/pr1/`, `4b501a5`). Both states are valid and neither has a difference. The two reductions of S0 are byte-identical: 470 lines in 11 families, every value 0. So are the two of S1: 554 lines in 12 families, 72 of them percentile lines, 502 with a value other than 0.

**Checked on the result.**

- A reduction of the four accepted pages made a second way, by line prefix and regular expressions, gives the four placed files byte for byte.
- The table made again from the session equals the placed one.
- Three gateway pods served the four readings: one under the base for S0, one under the head for S0 and S1, one under the base for S1. Their image IDs were the local ones of the two tags.
- No placed file holds a user name, a home path, a login or an address.

**Found.**

- The gateway of `5303a54b` starts on the manifests of `1d3b1b00` (V1-A (a)).
- At the base the gateway exports 11 histogram families for a vLLM 0.34.0 engine without observations, and 12 once it has served a request: the twelfth is `http_request_duration_seconds`, whose only handler there is `/v1/chat/completions`.

**Not covered**, as 5.20 lists: engines on GPUs, SGLang, pods with several engines, the ModelClaim path, `linux/amd64`, and a gateway that routes while it is read.

**Next.** The pull request's text, then the pull request.

## 2026-12-10 — #3818: the smoke of the cluster evidence (5.20, step 1); not a result

The kind node container was started again after 28 hours, and with it every container on it; the gateway and the two engines were Ready within two minutes. The smoke ran at 2026-12-11T01:25Z on the image the cluster ran, the pinned commit's (`runs/gwexport-smoke-1/`).

- The proxy path works for the gateway's page and for the engines'. The gateway's page: 430,957 bytes, 1,569 sample lines, 12 histogram families; all of it parsed.
- A just-started engine exports its histograms with no observation (317 lines in 17 families on each page, every count 0), and the gateway exports them the same way: 213 kept histogram lines for each engine pod, in 10 families, every value 0, and no percentile line. S0 is as 5.20 assumed.
- Percentile gauges exist on the page for the mock app's three pods, in the form the reduction looks for: `<family>_p50`, `_p90`, `_p99`, declared gauges, with the histogram's labels without `le`.
- The mock app's pods carry a `pod` label too; the reduction leaves them out, because they are not the two engines.
- At rest, three more reads 3 s apart gave the same 426 kept lines, and the engines' histogram lines did not change. Of the whole page, 985 lines differed between two reads 6 s apart.
- A correction to the entry below: a response's `target-pod` header holds the pod's name, not its address (`pkg/plugins/gateway/gateway_rsp_headers.go:47`; the address is in `target-pod-ip`). The table's line on the requests names pods, and nothing has to change.

**Not seen yet.** The gateway of `5303a54b` on this cluster's manifests, the families it adds, and a page after requests to the two engines.

**After the smoke.**

- V1-G (a) is chosen: the review's four checks stay, and 5.20's list of a valid state names them.
- The two images are built in the fork's checkout with `make docker-build-gateway-plugins IS_MAIN_BRANCH=false`, both `linux/arm64`: the base's, `aibrix/gateway-plugins:5303a54b2313f5675293acd38f96fe4b133ec461`, has the ID `sha256:55062669466f…`, and the head's, `…:90497457395ef514bed06d8055111b3731be59b7`, has `sha256:13e388ffaa9a…`. `:nightly` is still the pinned commit's image.
- The node is `arm64`, Kubernetes v1.32.0, containerd 1.7.24.

**Next.** The readings.

## 2026-12-10 — #3818: the code of the cluster evidence, built and checked; nothing run on a cluster

`harness/gatewayexport.py` holds `docs/design.md`, section 5.20, with V1-D, V1-E and V1-F: the commands `smoke`, `read`, `requests` and `table`, the reduction and the comparison as functions, and every rule of a valid state as a function. `send_chat` in `harness/replay.py` takes the routing strategy as an optional argument. Not committed.

**Checked**, in a clean clone that held only these files on top of `1e7270c`:

- The module's two test files: 232 passed. The full suite: 1,252 passed, 1 skipped.
- On the 4,795 engine pages captured from this cluster (`bench/testdata`), the histogram sample lines the module selects are the ones a selection by line prefix gives, on every page. They hold 19 histogram families. Between consecutive scrapes of an idle engine the histogram lines never differed (2,397 pairs, with the scrapes themselves and the kubelet's probes reaching the engine); under load they differed in 1,502 of 2,394 pairs.
- On gateway-like pages made from a captured engine page: 798 kept lines for two engines (342 histogram lines and 57 percentile gauges each); another gateway pod name gives no difference; a missing percentile line gives one; a changed value gives one each way.
- 52 deliberate bugs, one at a time: 49 failed a test. The three that passed cannot change a verdict: one left the rule reporting through its second branch, one removed a condition that the accepted page's file already implies, and one removed a guard over names the code never produces.

**Found.**

- The review of the code added four checks that 5.20's list does not name (the order of the readings and of the requests, a reading that ran to its end, distinct prompts with a count equal to the rows, a percentile line in each arm). Proposed as V1-G, not chosen.
- The table's line on the requests prints each target as the gateway's `target-pod` header gives it. On this cluster that is expected to be a pod address. No committed result holds one so far. What the line prints is decided after the smoke.

**Not verified.** Nothing ran against a cluster. No page of the gateway has been captured; the smoke of step 1 is the first.

**Next.** The smoke.

## 2026-12-10 — #3818, first change: the import without shares; the measurement placed

**The import of a pull request's archive** (`da2bc28`; `docs/design.md`, 5.19, P1-D).

- It runs no share step and places no `shares.json` or `shares-check.txt`.
- In its place it checks each run's floor without M1's groups: `meta.txt`'s count of samples under the focus is at least 2,000 and equals pprof's count in `floor.txt`. It does not count the profile's samples in Python, as the share step does; no figure of the table comes from the profile.
- It checks that a run directory holds exactly the machine's 9 files and the laptop's 10 reports.
- The table gives, for each run, its role, its `meta.txt` lines and its medians. `uv run python -m harness.scrapebench pr-table <base directory> <head directory>` gives it byte for byte, in that order only.
- An archive without the pull-request lines is imported as before.

**Checked before the result was placed**, in a clean clone that held only this change:

- both committed M1 tables regenerated byte for byte;
- the archive imported with exit 0, and the table's own command reproduced the table;
- the full suite passed (1,020 passed, 1 skipped);
- nine deliberate bugs in the new code each failed a test: the share step run after all, no file-set check, the floor one sample lower, `floor.txt` not compared, the floor check skipped, M1's table used, any order of the roles, `shares.json` required by the table, another column heading.

**The result** (`results/scrape/pr1/`, `a318200`). The archive of the run of 22:07:57Z was imported in a clean clone at `da2bc28`, at 2026-12-11T00:40:38Z. The two AIBrix commits came from a scratch bare repository filled from the fork's clone, so no command ran in the fork.

- `m1-compare.txt` has the figures of the lead recorded below, digit for digit. Time per scrape: −5.46 %, −5.71 % and −5.66 % at `GOMAXPROCS` 1, 2 and 4. Bytes: −5.01 %, −4.95 % and −4.89 %. Allocations: −1.51 % at each. n = 10, every p = 0.000.
- Samples under the focus: 7,680 at the base and 7,523 at the head, against a floor of 2,000.
- 19 files per run, 40 in all. No placed file holds a user name, a home path, the fork's login or an IP address.
- Against a rehearsal of the same import, only `report-meta.txt` (time, importer) and the gzip headers of the four profiles differ; unpacked, the profiles are identical.

**Not done.** The optional `private/vm-strings.txt` does not exist, so the importer's scan ran with its generic patterns only, as in the earlier imports.

**Next.** The live-cluster evidence (5.20).

## 2026-12-10 — #3818: the cluster protocol read against the source again

Building the code for `docs/design.md`, section 5.20, raised points the section had left open. Read for them: AIBrix at `5303a54b` and the engine page captured from this cluster under load (`bench/testdata/vllm-0.34-cpu-metrics-2/payload-load.txt`).

- A wrong citation in 5.20, corrected. The gateway's `/metrics` on port 8080 is served by `startModelListHTTPServer` (`pkg/plugins/gateway/gateway.go:1400`), not by `pkg/metrics/server.go`, whose `NewServer` nothing calls. The handler is the same, so the method does not change.
- The gateway exports the engines' `http_request_duration_*` histograms with the others. With the remote tokenizer on, the prefix-cache router's tokenizer posts to one engine's `/tokenize`: each routed request's prompt, and an empty prompt every 30 s for as long as that gateway pod lives. If vLLM counts those calls, compared lines change between two readings for a reason that is not the change under test.
- Whether vLLM 0.34.0 counts them was not established. The captured page shows only `handler="/v1/chat/completions"`, but the tokenizer points at one of the two engines, picked at random, and may have pointed at the other.
- A request with `routing-strategy: random` makes no tokenizer (`pkg/plugins/gateway/algorithms/random.go`; the automatic blend leaves it alone, `tryAutoBlend` in `algorithms/router.go`).
- As built, an engine page is read once per reading, before up to 120 s of polling the gateway page. A change in an engine during a state's second reading would pass every rule and show as a difference.

Proposed in 5.20 and chosen: `random` for the 20 requests (V1-D (a)); a second read of each engine page at the end of a reading (V1-E (a)); and keeping two additions of the code, a rule on the arms' tags and image IDs and an explicit `--context` on every cluster command (V1-F (a)). Three rules join the list of a valid state: an engine's histogram lines are the same at both ends of a reading; the arms' tags and image IDs differ; and S1 counts only if the record of the requests shows the 20 of the protocol, each answered with status 200, and settled engines.

**Next.** The code follows the three choices, then the smoke.

## 2026-12-10 — #3818: pull requests 2 to 4 deferred

Only the first pull request of #3818 is prepared now. The second (the one-engine merge), the third (the label cache, which waits for #3653) and the fourth (the reuse of unchanged families) are deferred until after the first is opened (`docs/design.md`, 5.19). The issue is told so when the first pull request is linked there. Nothing of the three is built.

## 2026-12-10 — #3818, first change: the measurement ran; its import stopped at the shares

**The run** (5.19, P1-D (a)). The bundle `runs/rf-scrape-bundle-pr1.tar.gz` ran on the rented machine from 22:07:57Z to 22:15:03Z and finished ok.

- Machine: GCP `n2-standard-8` in `us-central1-a`, Intel Ice Lake (`Intel(R) Xeon(R) CPU @ 2.60GHz`, family 6, model 106, stepping 6), 4 CPUs online, 1 thread per core, 31.4 GiB; Debian 12, `Linux 6.1.0-57-cloud-amd64`; go1.22.6 `linux/amd64`.
- The base `5303a54b` was fetched from upstream and the head `90497457` from the fork, each by its hash. This is the first time the fetch by hash from a fork ran on the machine.
- 10 rounds, then one 60 s profile per commit: 7,680 CPU samples under the worker's focus at the base and 7,523 at the head.
- The archive is `runs/rf-scrape-m1-20261210T220757Z.tar.gz` (not committed).

**The import stopped, exit 4.** It ran in a clean clone of this repository at `0bdfcd7`, because the working tree held unrelated uncommitted work under `harness/`, which the importer would have written into the results' `report-meta.txt`.

- The archive's checks passed, and the base's shares were written.
- At the head, the share step reported `GetPercentile` and `histogramCollector.Set` as group functions "on no sample's stack", in the CPU profile and in the allocation profile, and stopped.
- That is the change itself: the export no longer calls either function. M1's groups were fixed for the code before the change (5.17), and its cross-check takes a named function that no sample shows as an error.
- Nothing was placed under `results/`. The measurement does not have to be repeated: the archive is intact.
- The tooling's tests had used made-up profiles, so no test had a head whose profile lacks those two functions.

**A lead, not a result.** The importer's own `benchstat` command, run by hand on the two `raw.txt` files of the unpacked archive (base against head, n = 10 each, every p = 0.000):

| `GOMAXPROCS` | time per scrape | bytes per scrape | allocations per scrape |
|---:|---|---|---|
| 1 | 1.917 ms to 1.812 ms, −5.46 % | 610.3 KiB to 579.8 KiB, −5.01 % | 13.53k to 13.33k, −1.51 % |
| 2 | 1.732 ms to 1.633 ms, −5.71 % | 611.9 KiB to 581.6 KiB, −4.95 % | 13.53k to 13.33k, −1.51 % |
| 4 | 1.674 ms to 1.579 ms, −5.66 % | 617.2 KiB to 587.0 KiB, −4.89 % | 13.53k to 13.33k, −1.51 % |

It becomes a result when the import places it.

**Next.** How a pull request's import treats the shares is decided; the import is then run again on the same archive.

## 2026-12-10 — #3818: the cluster protocol chosen; the measurement started

- The options of `docs/design.md`, section 5.20, are chosen: the cluster as installed with only the gateway image changed (V1-A (a)); two engine states with the order of the images reversed in the second (V1-B (b)); the reduction to the histogram and percentile lines of the engine pods (V1-C (a)). Nothing has run on the cluster.
- The branch with the first change is pushed to the fork: `git ls-remote` gives `90497457395ef514bed06d8055111b3731be59b7` for it.
- The bundle for P1-D is `runs/rf-scrape-bundle-pr1.tar.gz` (31,495 bytes, sha256 `e170724d…5a90`), made at `a5605480` for the base `5303a54b` and the head `90497457`. The run on the rented machine has been started; no result yet.

**Next.** The archive is imported and its numbers checked; the code of the cluster evidence is built.

## 2026-12-10 — #3818: the first change committed in the fork; the tooling for its numbers; the cluster protocol proposed

**The change in the fork.** The first change is one commit on `5303a54b` in the fork's clone, `90497457395ef514bed06d8055111b3731be59b7`, signed off, on a branch that is not pushed. Its three files are byte-identical to the checked tree (`runs/pr3818-1/work`). The pull request is opened once the numbers (P1-D) and the live-cluster evidence (P1-E) are in, not as a draft before them (`docs/design.md`, 5.19).

**The measurement tooling** (5.19, P1-D (a)). M1's scripts could only measure the two commits written into them. They now take a pull request's base and head.

- `bench/make-scrape-bundle.sh pr <name> <base> <head> <head url> [<head ref>]` makes the bundle. Before it writes anything it checks, read-only in the fork's clone, that both commits exist and that upstream's benchmark file and sample have the pinned sha256 at both.
- On the machine `bootstrap.sh m1` runs as before. It fetches the base by hash from upstream and the head from the head URL, by the ref if one is given and by hash otherwise, and checks each fetched commit against the given hash.
- The import labels the two runs base and head and places them under `results/scrape/<name>/`.
- What the runner measures, how often and in which order did not change.
- A fork's URL holds its owner's login. It stays in the bundle's `BUNDLE` file under the git-ignored `runs/`; the placed files say only that the head came from the pull request's fork. The importer's privacy scan has no exception for it.
- Checks: `uv run pytest -q`, 995 passed and 1 skipped; `bash -n` on the four scripts; the two committed M1 tables regenerate byte for byte from their run directories.

**Checked read-only from the laptop.** `git ls-remote` of upstream's `refs/pull/3653/head` prints #3653's head, and a depth-1 fetch of that ref, and of the hash alone, into a scratch repository succeeds. So a head could also be fetched from the upstream repository once a pull request exists.

**Not verified.**

- Nothing ran on the rented machine: not the fetch by hash from a fork with the machine's `git`, not the identity scan with the machine's real strings, and no timing.
- The path from the machine's packing of the archive to the import was tested with a stage built the way the packing builds it, not with a real archive of a pull request's run.

**The cluster protocol.** Section 5.20 proposes the live-cluster evidence: the gateway built from the base and from the head on the cluster as installed, their exported histogram and percentile lines compared in two engine states, with the order of the images reversed in the second. Not confirmed; nothing has run. Open until a first reading: whether a just-started engine exports histograms with no observations.

**Next.** The branch is pushed to the fork; then the measurement on the rented machine, and the cluster protocol's confirmation.

## 2026-12-10 — #3818, first change: built on an export and checked

The first change of `docs/design.md`, section 5.19, the bucket bounds parsed once per histogram export, is built with its tests on an export of upstream main `5303a54b`. It exists as a patch outside the fork: `runs/pr3818-1/pr1.patch`, 780 lines, sha256 `c464b9f06e0b8b2c5c5fc3914162ccf6fea9316cf08b1662c534efe262f52043` (`runs/` is not committed). Nothing is committed in the fork, and nothing is posted.

**The change.** `pkg/metrics/types.go` +36 −15, `pkg/metrics/custom_metrics.go` +51 −3, and a new test file, `pkg/metrics/histogram_export_test.go`, 606 lines.

- `GetPercentile` is split in two: `parseHistogramBuckets` is its map walk and sort, and `histogramPercentile` is its interpolation. `GetPercentile` calls one after the other, so it returns what it returned before.
- `EmitMetricToPrometheus` calls `parseHistogramBuckets` once per histogram, stores the histogram from the parsed buckets (`setParsed`) and computes the three percentiles from them.
- A value with a key that the parse rejects takes today's path: `SetHistogramMetric` as it is, and the three gauges deleted (P1-B (a)).
- No exported name or signature changes: `go doc -all ./pkg/metrics` prints the same before and after. No import changes; `go.mod` and `go.sum` are unchanged.

**The tests.**

- The reference is a verbatim copy of `GetPercentile`, `SetHistogramMetric` and `histogramCollector.Set` at `5303a54b`. A line-by-line comparison with the base shows one differing line, the call that is renamed to reach the copy.
- The new code is compared with it on 43 edge cases, on the 21 histogram series of upstream's sample, and through a fuzz target with 7 seeds. What is compared: each percentile bit for bit, errors by their text, the stored buckets, and the text of the series a registry gathers after a first export that sets the three gauges.
- One test exports the same value from several goroutines while the registry is gathered, for `-race`.
- Values whose result today depends on map order are recognised, and each edge case states which parts depend on it. For them the tests check error against no error, an error text that one of the keys gives, and that each stored count is the count of a key with that bound. A percentile whose value depends on map order is not compared.

**Checks.** Run on the tree the change was built in, and again on a second export of the base with the patch applied; go1.22.6, `darwin/arm64`.

- `gofmt -l`, `go vet` and the build report nothing. `git apply --whitespace=error-all` accepts the patch.
- The tests of `./pkg/metrics/...` and `./pkg/cache/...` pass, plain and under `-race`. The new tests pass 30 times in a row, and 10 times under `-race`. The tests of `pkg/metrics` also pass built for `darwin/amd64` and run under Rosetta.
- Fuzzing found no failure in the change: 180 s and 1,403,655 executions on the first tree, 90 s and 826,749 executions on the second. An earlier run had found a defect in a test helper, which rejected a NaN count that `Set` stores; the helper was corrected.
- `golangci-lint` v2.13.1 on the whole repository, in Docker on `linux/arm64`: 0 issues on either tree. The licence check passes.
- Deliberate bugs, each applied alone and run against the package's tests: 21 of 22 fail the tests, and all 11 of a second, separate set do. The one that passes cannot change the output: the export ignoring the parse error when it computes a percentile, where an empty list of buckets gives an error anyway.
- #3653 at `96ef681e`: the two diffs apply to one export in both orders and give identical trees; a 3-way merge of `custom_metrics.go` has no conflict; the combined tree passes the tests of the two packages, plain and under `-race`.

**Found on the way.**

- The first version of the tests let five deliberate bugs pass: two wrong ways of taking the largest bucket count when `Count` is missing, a largest count that starts from the lowest bucket, one that a NaN count poisons, and the branch for an empty bucket removed. Edge cases were added for them, and in the final run each of the five fails the tests.
- Section 5.19 was corrected in five places: its status; what the tests show for values that depend on map order; the `+Inf` key, which `GetPercentile` matches as text and so does not parse; what #3653 does to the `var` block; and the result of the check against #3653.

**Not verified.**

- Nothing ran on `linux/amd64`: the tests ran on `darwin`, the lint on `linux/arm64`. Where a NaN or out-of-range count is converted with `uint64(...)` the result differs by platform; old and new code use the same expression on the same value.
- No benchmark beyond a smoke of a few seconds, and no live-cluster run (P1-D and P1-E).

**Next.** The change is read line by line and committed in the fork; then the numbers (P1-D) and the live-cluster evidence (P1-E).

## 2026-12-10 — #3818: the first pull request's options chosen

The options of `docs/design.md`, section 5.19, are chosen: (a) for each of P1-A to P1-E, with the particulars of P1-F.

- The bucket bounds are parsed once in the export call, and both the percentiles and the histogram's bucket map are computed from that parse. No field is added to the histogram value.
- A value with a key that the percentile code cannot parse takes today's path for that export.
- The evidence is a verbatim copy of today's code as the reference, compared on edge cases, the sample's histograms and generated values; the gathered series are compared too, and one test runs under `-race`.
- The numbers come from M1's method on the rented machine: the base commit against the pull request's head commit.
- The live-cluster evidence is produced on the kind cluster, with the gateway built from the base and from the head. Its protocol is still to write.

Nothing is built yet.

**Next.** The fork's `main` is synced to upstream; the change and its tests are built on an export of that commit.

## 2026-12-10 — #3818: how the pull requests are prepared, and options for the first one

Proposed in `docs/design.md`, section 5.19. Not confirmed, and nothing is built.

**Read first** (upstream through `gh api`; the code with `git show` at `20865462` in the fork).

- Upstream main is at `5303a54b`, 15 commits after `20865462`. On the scrape path only `pkg/metrics/engine_fetcher.go` and its test changed (#3593). `pkg/metrics/types.go`, `custom_metrics.go`, `go.mod` and `go.sum` have the same blobs at both commits.
- `CONTRIBUTING.md`, the pull-request template and `AGENTS.md` are unchanged.
- #3653 is still open. The places it changes in `custom_metrics.go` are listed in 5.19, and the first change is to stay clear of them.
- #3455 and #3775 are the pattern for the evidence. #3775 had a maintainer's waiver for cluster verification; #3818 has none.

**What the reading of the histogram export found.**

- One export parses every bucket key four times and sorts the buckets three times (5.17, item 1).
- `GetPercentile` and `histogramCollector.Set` do not treat every key alike. They differ on keys with spaces around them, keys that are not numbers, and infinity spelled other than `+Inf`. A scrape produces none of these, since `GetHistogramValue` is the only code outside tests that builds a histogram value with buckets. But the functions are exported, and one of upstream's tests passes the key `"1"`.
- Today's result depends on the order in which Go walks the map for two keys that parse to the same bound, for a NaN bound, and for several keys that do not parse. An ad-hoc script found no two bounds that print alike under `%f` in upstream's sample (21 histogram series, 314 buckets) or in the two captured payloads (19 series, 304 buckets each).
- So 5.19 defines "unchanged" per input: identical where today's result is fixed by the input, and one of today's possible results elsewhere.

**Options proposed** (5.19).

- P1-A, where the one parse lives: in the export call (recommended), on the value, or shared by the percentiles only.
- P1-B, a key the percentile code cannot parse: that export takes today's path (recommended).
- P1-C, the evidence: a verbatim copy of today's code as the reference, edge cases, the sample's histograms, a fuzz target, the gathered series, and a test under `-race` (recommended).
- P1-D, the numbers: M1's method on the rented machine, the base commit against the pull request's head commit (recommended).
- P1-E, the live-cluster evidence: the gateway built from the base and from the head on the kind cluster, their exported series compared (recommended).
- P1-F, the particulars: base, branch name, "Part of #3818", the lines of #3653 to leave alone.

**An estimate, by arithmetic on M1's line-level profile; not a measurement.** The first change can remove about 6 % of the worker's CPU samples, of the 10.0 % that the two functions hold (`results/scrape/m1-20865462/cpu.list.txt`).

**Not verified.**

- Whether the comparison of P1-E can be made line by line on the cluster as described. Its protocol is still to write.
- #3824, #3741 and #3473, which touch neighbouring files, were not read beyond their file lists.

**Next.** The options are chosen; then the change is built on an export of the base commit.

## 2026-12-10 — The question narrowed to the cache view; the load view and two GPU items leave the project

Three items that the entries below record as deferred are settled. This entry replaces their "to be done later".

**The question.** It now reads: "Under real engine state, does the gateway's view of each instance's prefix cache stay correct, and how does routing cost grow with fleet size?" Until today it asked about "prefix cache and load" (`docs/design.md`, section 1; `README.md`).

- Whether the gateway's view of load stays correct is future work, not part of this project (design sections 2 and 5.4).
- Rejected: keeping the sentence and saying in the write-up that its load half has no run. The write-up opens with the question, and half of it would stay unanswered.
- What exists on the load path stays as it is and can be written up as what it is: the scrape half as read (section 5.17), the record ages of M2, the other measurements of the scrape path (section 5.17), and the routing latency of M3 (section 5.18). None of them says whether the view of load is correct.
- The README's first line and the package description in `pyproject.toml` now name the prefix-cache view only.

**The lost-event scenarios on GPU engines: not done in this project** (design 5.12, V-A (a), and 5.13). The validation against real engines on GPUs is the session of 2026-12-08: restart, `evict` and `evict-reset` on two L4s. The lost-event results are those of the CPU engines on the local cluster, and each number from them is stated with that hardware. The scoping in the entry below stays as the record of what such a session would need.

**The async-scheduling setting: not read.** Whether async scheduling was on in the runs of 2026-12-08 stays known by reading vLLM's source only (design 5.12).

**Open:** the blog post draft and the script-made README table (item 7 of design 5.9), and #3818's pull requests.

## 2026-12-10 — The load view: where it stands; deferred

The load view was added to checkpoint 2 on 2026-12-08 (`docs/design.md`, section 5.4): read the load path into section 3, write the options for what to compare, choose one, confirm its protocol, then run. None of these steps is done, and the item is deferred, to be done later. Until it is done, no run answers the second half of the question in section 1, whether the gateway's view of each instance's load stays correct, and a write-up has to say so.

**What exists.**

- The scrape half of the load path is read and described (section 5.17): how the gateway fetches and parses each pod's metrics.
- M2 measured how old the scraped records are against the pod count (`results/scrape/m2-20865462/table.md`).
- M3 recorded two things that bear on the view (`results/scrape/m3-20865462/table.md`, entry "M3 run" below): with upstream's sample, load-balance reads every record but never changes the choice; and at 1 CPU, 32 pods the counts suggest that most reads of the running-request counts from Redis timed out and fell back to the local counter, which is an inference.

**What does not exist.**

- Section 3 still has its TODO: the gateway's own request counts and what each routing strategy reads are not written down.
- No options for what to compare, no protocol, no harness code, no run.

**What it would take.** An estimate: half a day to a day for the reading and section 3, then the options and their confirmation, about a day for the harness code, then the runs: two to three days in all.

## 2026-12-10 — The lost-event session on GPU engines: scoped and deferred

The second GPU session of `docs/design.md` 5.12, V-A (a), which runs the lost-event scenarios of 5.13 on GPU engines, has not run. It was scoped by reading the design, the entries of 2026-12-08 and the code. Nothing was started: the kind cluster's node container was stopped, and `uv run modal app list` showed no app. The session is deferred, to be done later.

**What the code lacks.** The scenarios cannot run against the Modal engines as the code stands.

- `harness/modal_validate.py` runs `restart`, `evict` and `evict-reset` only (`SCENARIOS`), and its one runner for the Modal engines is `ModalEvictRunner`.
- `harness/lost.py`'s runner works on the local engine pods and puts its rules into the victim engine pod's network namespace (`Netns(victim, "default")`). On GPU engines the rules go into the stand-in pod's namespace, in front of socat (5.13). `Netns` (`harness/blackout.py`) takes any pod, so the tool itself needs no change.
- Nothing reads the engines' async-scheduling setting. `/server_info` is read only by `harness/ttft.py`, for the TTFT runs, and the allow-list proxy refuses the path (`ALLOWED_PATHS`, `harness/allowproxy.py`). The engines' `serve` loop (`harness/modal_engines.py`) would need a command that reads it inside the container and returns it, as `reset` does. The setting's key in vLLM 0.34.0's reply was not checked.
- `harness.lost table` does not read the `modal_check` rows, and `harness.modal_validate table` knows no `lost_result` rows.
- Nothing records the stand-in's connections on its tunnel side.

**What it would take.** Estimates: two to four hours for the code, its tests and a review, then a session of about 75 minutes with two L4 engines, about $2.

**Protocol details proposed for the session, not confirmed.**

1. The four scenarios with seeds 0, 1 and 2; an invalid run is repeated with seed 3, then 4, as on the laptop.
2. The rules in the stand-in pod's namespace, matching the gateway pod's IP (5.13).
3. After the lift, a fixed wait of 5 s before the reveal, in the scenarios that have one. The gateway's new connection ends at socat, and the subscription reaches the engine only after socat's tunnel leg and the ZMQ handshake have crossed the internet; a reveal published before that would be lost, and the run invalid under A4. The 5 s is an inference, not a measurement. The alternative keeps the laptop's timing and relies on the spare seeds.
4. The async-scheduling setting read once per session from each engine and written into each run's check row and the table. It is reported, not a validity condition. A session whose smoke run cannot read it stops there.
5. A smoke run of one run per scenario, not a result. It also records the stand-in's connections on both sides before the blackout, at the end of the fill and after the lift (recorded only).
6. A script-made table with the GPU counts beside the laptop's per scenario. A different classification is reported as a difference.

**Modal against a rented GPU machine** (5.9, P4a).

- On a GPU machine with its own cluster the engines would be pods, and the rules would go where they go on the laptop.
- On Modal the cut is made at the stand-in, a hop no deployment has, and the reconnection and the gap replay cross the internet. The engine is the same vLLM on a GPU either way, so what a GPU changes inside the engine (async scheduling, 5.12) is covered.
- A GPU machine would first need a quota. The requests of 2026-12-07 were refused; Google's refusal allowed a new one after 48 hours. It would also need a cluster with GPU access and images built for amd64: one to two days, an estimate.
- Modal stays the choice for this session.

**A smaller step that would close one gap.** The first GPU session did not read the async-scheduling setting (entry of 2026-12-08). Reading it needs no lost-event scenario and no cluster: the engines started on Modal, the setting read once, the engines stopped, about 15 minutes. It would read engines started now with the image digest and flags of 2026-12-08, not that day's engines. Not run.

## 2026-12-10 — #3818: separate pull requests agreed; the live-cluster check of M3 deferred

**#3818.** A maintainer answered the claim on 2026-12-10T03:20:08Z (read through `gh api repos/vllm-project/aibrix/issues/3818/comments`): separate pull requests are fine, in the order proposed.

- Each one keeps behaviour unchanged and carries the differential tests and `BenchmarkPodMetricsScrape` before and after.
- Order: the bucket bounds parsed once per histogram export; the one-engine merge without the copy; the label cache, based on #3653 while it is open and rebased onto it if it merges or changes first; the reuse of unchanged families last, on its own.
- Each pull request is linked in the issue when it is up.

#3653 was still open at the time of reading. No implementation has started.

**The live-cluster check of M3's result is deferred.** M3 timed two routing functions in process (the entry below). Whether a request that reaches the shipped gateway through Envoy waits as long was not measured. The check would run the gateway as shipped on the kind cluster with 16 mock pods and compare its own `routing_time_taken` (`pkg/plugins/gateway/gateway_req_body.go:253` at `20865462`) at a 50 ms and a 1000 ms refresh. It is not planned as a step of its own: it is to be done when time allows, for example with the live-cluster verification that #3818's first pull request needs. Open: the mock pods' metrics page differs in size from the sample M3 served, and a scrape's cost depends on it. Whether M3's result is posted to #3818 before that check is open.

**A lead from the stamps, not a result.** Folding each message's send time modulo 50 ms and taking the median latency in ten 5 ms bins gave, in every on window of the two cells whose loop keeps up or partly keeps up, four or five bins under 1 ms for the no-op message, near the off windows' level, and the rest far above it; in the two cells whose loop does not keep up, no bin was under 1 ms; the off windows were flat. That fits a wait that follows the loop's 50 ms tick. It was computed by an ad-hoc script outside the repository, so it is a lead: it becomes a result only through a function here with its tests.

## 2026-12-10 — M3 run: routing latency with the metric loop on and off

M3 of `docs/design.md`, section 5.18, ran once on the rented machine. It used the bundle `runs/rf-scrape-bundle-m3.tar.gz`, made at `b0e73fb`, and the steps that `bench/make-scrape-bundle.sh m3` prints (`bench/vm/bootstrap.sh m3` on the machine). The archive `rf-scrape-m3-20261210T135249Z.tar.gz` was imported with `uv run python -m harness.scrapeimport runs/rf-scrape-m3-20261210T135249Z.tar.gz`. Its checks passed, and it placed 169 files in `results/scrape/m3-20865462/`. Every number below is copied from that directory: from `table.md`, made by `uv run python -m harness.routeloop table results/scrape/m3-20865462`, or from the raw files beside it.

**Machine and run**

- GCP `n2-standard-8` in `us-central1-a`: Intel Ice Lake (`Intel(R) Xeon(R) CPU @ 2.60GHz`, family 6, model 106, stepping 6), 4 CPUs online, 1 thread per core, 31.4 GiB. Debian 12, `Linux 6.1.0-57-cloud-amd64`, clock source `tsc`.
- AIBrix `20865462`; go1.22.6 `linux/amd64`, `CGO_ENABLED=0`, `-trimpath`. Upstream's sample served uncompressed on 64 ports.
- Placement:
  - the test on CPUs 1-3, in a scope with `CPUQuota=100%` or `200%`, with `GOMAXPROCS` 1 and 2 set by automaxprocs;
  - on CPU 0, the sender at `SCHED_FIFO` 50, the fake engine, Redis 7.0.15 and the runner.
- Timeline, from 13:52:49Z (the archive's stamp) to 14:56:19Z:
  - Build from 13:53:00Z to 13:54:26Z.
  - Probes V1, V2, V4a and V4b ok. Automaxprocs set `GOMAXPROCS` 1 and 2. The spin probes used 1.0223 and 2.0052 cores, throttled in 30 of 30 and 30 of 31 periods.
  - The self-check's three windows ok.
  - The idle wait took about 60 s (13:55:12Z to 13:56:12Z) and ended `idle: ok`.
  - P1's gate round ok, and its gate passed: 2 d_1 = 9,405,348 ns.
  - Then 20 main cell-rounds and 4 more P1 cell-rounds.
- 78 windows in all. Every check is ok in every window and cell (`checks.txt`). No window was void, nothing stopped, and nothing was re-run. The runner's log ends with `done`, and no `rf-m3-*` unit was left.
- Sender lag stayed inside K12. In the tables' windows, lag p99.9 was at most 120.2 µs, against the 200 µs limit, and the cross-window part voided no window. In the container check, sleeps had woken up to 4.3 ms late. That risk did not occur on this machine.

**What was found** (medians over 5 rounds; the ranges are in `table.md`)

- *Primary: decision p99, send to reply (S3-N (b)).* Three cells show an effect, all in the band "visible (1 ms or more)":
  - 1 CPU, 32 pods: 217.081 ms with the loop on, against 1.245 ms base; median d_r 215,854.9 µs, median q_r 177.0609.
  - 2 CPUs, 32 pods: 38.336 ms against 0.747 ms; median d_r 37,574.9 µs, median q_r 51.6245.
  - 2 CPUs, 64 pods: 70.804 ms against 1.536 ms; median d_r 69,265.2 µs, median q_r 46.0169.

  All three are "mostly service time". Their median service-p99 d_r are 198,857.8, 20,315.6 and 54,945.1 µs.
- *1 CPU, 16 pods is not judged.*
  - Its max aa_r/base_r, the largest over its rounds of the A/A difference over the base, is 0.2686. That is above the A/A rule's 0.20. Its max aa_r is 199.7 µs.
  - Its on windows are still far above the off windows: median p99 65.776 ms with the loop on, against 0.685 ms base (median q_r 99.9336).
  - The rule was fixed before the session, and no re-run is made to obtain a verdict. The cell stays not judged.
- *Secondary* (labelled secondary): 5 of the 12 tests are effects, and the other 7 are not judged under their noise rules (`table.md`).
- *P1 passes.*
  - It is an effect at decision p99 over 5 complete rounds: median d_r 4,785.7 µs, median q_r 8.2490.
  - Its spinner did 808 bursts of 5.000-5.001 ms in each P1 window.
- *Position check* (reported, not a gate): the first off window was higher in 10 of 20 main cell-rounds and the last in 10 (p = 1).
- *The loop's labels* (share of target in the on windows):
  - keeps up at 1 CPU, 16 pods (99.723 %);
  - does not keep up at 1 CPU, 32 pods (66.982 %) or at 2 CPUs, 64 pods (61.102 %);
  - partly keeps up at 2 CPUs, 32 pods: 98.891 % to 99.351 % across its on windows (median 99.284 %). "Keeps up" needs 99 % in every on window.

  M2 labelled 2 CPUs, 32 pods "keeps up" (100.2 %), without a quota and without routing on the same CPU.

**What was recorded beside the effect.** Read together, these fit one account: while the loop's scrapes run, a decision waits inside the process for a P (the Go runtime's right to run Go code), and the wait comes neither from CPU throttling nor from the sender. That account is a reading of the figures below, not a trace.

- *The runtime's scheduling latency.* Its p99 bucket was 8,388.6 to 29,360.1 µs on, against 20.5 to 57.3 µs off. On against off by cell: 14,680.1 against 57.3 µs at 1 CPU, 16 pods; 29,360.1 against 57.3 µs at 1 CPU, 32 pods; 8,388.6 against 20.5 µs at 2 CPUs, 32 pods; 14,680.1 against 28.7 µs at 2 CPUs, 64 pods.

- *Parts at p99.* Before any routing code runs, delivery (send to receipt) and start (receipt to the start of routing) grow. Across the four cells:
  - delivery: 20,462.2 to 40,927.7 µs on, against 161.5 to 645.6 µs off;
  - start: 13,161.4 to 30,384.7 µs on, against 44.5 to 164.3 µs off.
- *`delay`.* AIBrix's own `GetRoutingDelay` follows service. At 1 CPU, 16 pods it was 36,870.9 µs on against 406.8 µs off, and service 36,909.5 µs against 463.5 µs.
- *The no-op message.* It does no routing work: its service p99 was 0.2-0.4 µs in both arms. Yet it waited as long in delivery as decisions did. At 1 CPU, 16 pods:
  - delivery: 32,933.9 µs on, against 167.7 µs off;
  - end − send p99: 40,537.2 µs on, against 236.2 µs off.
- *No throttling where the loop keeps up or partly keeps up.*
  - At 1 CPU, 16 pods (0.714 cores used) and at 2 CPUs, 32 pods (1.510 cores), `nr_throttled/nr_periods` was 0.000 and the throttled time 0.0 ms.
  - Where the loop does not keep up, the quota throttled: in 0.868 of the periods (104.0 ms) at 1 CPU, 32 pods, and in 0.425 (293.7 ms) at 2 CPUs, 64 pods.
- *Sender lag p99, equal by arm:* on against off, 62.2 against 66.9 µs at 1 CPU, 16 pods; 56.0 against 54.6 µs at 1 CPU, 32 pods; 52.7 against 54.0 µs at 2 CPUs, 32 pods; 49.8 against 49.3 µs at 2 CPUs, 64 pods.

- *GC, reported beside the verdicts.* Much more with the loop on. At 1 CPU, 16 pods:
  - 175 cycles against 9;
  - pause upper bound 7.060 ms against 0.332 ms;
  - 8,499.2 MB allocated against 374.9 MB.

  GC's share of the tail is not separated.

**1 CPU, 32 pods and Redis.**
- With the loop on, 97,339 of the 103,152 counted decisions had a service time over 100 ms. With it off, none did.
- Redis served 91,663 commands a window on, against 711,177 off (medians), and used 0.520 s of CPU on, against 1.151 s off.
- Each decision reads the running-request counts from Redis in one pipeline, bounded by `runningRequestsReadTimeout`, 100 ms (`pkg/cache/cache_running_requests.go:106` at `20865462`). On an error the read returns nothing (`pkg/cache/cache_decode_ledger.go:352-405`), and the counts fall back to the local counter (`runningRequestsWithLocalFallback`, `:286`; design 5.18, S3-P).
- That these reads timed out and fell back is an inference from the two counts. The fallback is logged only at V(4), and the run does not log at that level.
- At 2 CPUs, 64 pods, 8 decisions had a service time over 100 ms, and Redis served about as many commands in each arm: 2,725,121 on against 2,725,836 off.

**What the result does not establish**
- It is in process: the proxy path is not in it (Envoy, headers, body streaming).
- The fake engine answers at once. Real engines' response times may spread the scrapes out.
- 16 decisions a second per pod is a high rate for a real engine.
- It is one session on one machine.
- No change of #3818 was measured.

**Estimates that were off**
- *Time.* The session took 63.5 minutes, against "at most about 1 h 50". The 75 measured windows ran from 13:56:12Z to 14:56:19Z, against about 1 h 05 of measuring, with no re-run.
- *The stamps' size.* They are 78 files, 79,042,940 bytes, against the 45-55 MB estimated, and the whole result directory is 80,709,212 bytes. They are committed with the other files.
- *The size of the effect.* The bands were written around the yardsticks: 25-30 µs (#3651), the 19 ms TTFT (5.11), and 1 ms as the edge of "visible". The three judged effects are 37.6 to 215.9 ms at median d_r, above that TTFT.

**A limit of the generated draft.** `upstream.md` drafts O1, O2 and O1 for the three effects and does not mention 1 CPU, 16 pods. The script lists a not-judged primary case only under O3 and O4, and this outcome uses neither. The verdict script is fixed for this session and stays unchanged, so any text for upstream must state the not-judged case itself.

**Next.** Nothing is posted. A check with the real gateway on a live cluster has been proposed and is not decided.

## 2026-12-10 — M3's open points decided

Five points that design 5.18 left open when M3's code was committed (`9c4439f`, `9a5669b`) are decided. Each keeps the code as committed and is written into 5.18 where it belongs. No code that produces a number changed, and nothing has run.

- **Stamps go into the repository.** The gzipped stamps of the counted messages (`stamps/<window>.csv.gz`, about 45-55 MB) are committed under `results/scrape/m3-20865462/` with the other result files. Keeping them only in the run's archive was rejected: the table could then not be recomputed from the repository alone.
- **A timed `sync` in the warm-up.** One timed `sync` runs right after the runner's K1 checks, in both arms, and its duration is recorded (`warmup_sync_ns`). It writes the start-up's journal entries to disk before the measured window instead of leaving them to writeback inside it. The drain's `sync` stays.
- **Outcome text.**
  - O3's sentence does not fit two cases: a primary case that passes the round conditions and fails only q ≥ 1.10, and the case where every judged d_r is negative. The table's verdict row names the failed condition for these. The sentence for such a case is worded only if it occurs.
  - A cell whose loop only partly keeps up is grouped with O2, and its draft says so.
  - A P1 gate round that is void twice (K9-K12) is a harness fault. It stops the session with its own reason and allows the one repeat after a fix. Only a K8 fail (p99 rising less than 2 ms) counts toward "P1's gate failing in both ends M3".
- **Core modules.** The sender and the fake engine are core modules, like the test.
- **Added checks and run steps stay.** These are:
  - the engine's close within [5.000, 5.100] s of t0, else K1;
  - K1's added lines (the whole freshness line, the worker-count and queue-size lines, the hello seed);
  - K3 for no `RF_READY` within 60 s;
  - K11 for a reader still running at the deadline plus 1 s;
  - K9 counted per port from the first guard read to the drain;
  - fetch failures and rejections gathered at 4.9 s and in the drain;
  - the cross-window K12 read as p99(on) − max(offs) > 20 µs, not applied to P1;
  - a void gate round re-run at once;
  - K2's ages on Go's clock;
  - `FLUSHALL` before each window, with M3's own Redis on CPU 0;
  - a second `chrt` before `RF_READY`;
  - tmpfs-only writes during a window;
  - `Dirty` and `Writeback` read at the window's edges;
  - C6 over every ancestor, with a missing `cpu.max` counted as no quota;
  - `main`'s flag defaults;
  - no `POD_NAME`;
  - guard reads that fall outside their band recorded only.

The rest also stands as coded (`9c4439f`, `9a5669b`, `bcc4d33`): 5.18's own implementation details, and how values are recorded and computed. Both are listed at the end of 5.18. Nothing in M3's protocol or code is open; nothing has run.

## 2026-12-10 — M3's code built and checked offline

The code for the lean M3 of `docs/design.md`, section 5.18, is in the repository: the routing-latency test (`bench/scrape/routeloop_test.go`, copied into an export of the AIBrix commit as `pkg/plugins/gateway/zz_rf_route_loop_test.go`), the sender (`bench/scrape/routesender/`), the fake engine (`bench/scrape/routeengine/`), the runner (`bench/scrape/run-route-loop.sh`), the window order (`bench/scrape/route-order.txt`, seed 20261209), the verdict script (`harness/routeloop.py`), and the `m3` step in `bench/vm/bootstrap.sh`, the bundle and the import. Nothing has run on the rented machine, and no number from M3 exists.

**Checked offline.**
- Go, in an export of 20865462 with go1.22.6: `go vet` and `go test -c` for linux/amd64 and linux/arm64; the engine's and sender's tests and the test's helper subtests pass on darwin/arm64.
- Python: the whole suite, 739 passed, 1 skipped.
- `bench/make-scrape-bundle.sh m3` makes a bundle from the committed files, and its checksums verify.
- A Debian 12 container with systemd as PID 1 (arm64, privileged, no network) ran the runner's smoke path with the real code: build, unit tests, the CPU-quota scopes at 1 and 2 CPUs with automaxprocs, V4's quota check (about 1.00 and 2.01 cores, throttled in nearly every period), the self-check's three windows, and the engine closing its ports at t0+5.0009 s. Every K check except K10 was provoked once and stopped or voided as designed. No number from the container is a result.

**Found by the container check.**
- On systemd 252, `system.slice` has no `cpu.max` until a unit needs the cpu controller, so the set-up check that no ancestor has a quota stopped the run. A missing `cpu.max` now counts as no quota.
- The runner's trap waited without a bound for the test job, which runs under sudo outside the scope; with the test stopped, the trap hung for 9 minutes. It now waits at most 10 s.
- The helper subtest for the P1 spinner failed in about half the runs because late wake-ups shortened each burst. The spinner now spins 5 ms from its actual wake-up, and records its bursts, spin time and latest wake-up on each result line.
- In this container, sleeps wake up to 4.3 ms late, so the sender's lag limits (p99.9 200 µs, the cross-window 20 µs) voided P1's gate twice and the run stopped. With those two limits raised in a scratch copy, the full smoke session ran and exited 0. Whether the limits hold on the rented machine is the main open risk; the self-check exercises the cross-window limit.

**Open for decision.** Three outcomes 5.18 does not settle as written: O3's sentence when a primary case passes the round conditions but not the 1.10 threshold (and when every judged difference is negative), an effect in a cell that only partly keeps up, and whether a gate void twice counts as P1's gate failing. The code renders 5.18's text and labels these cases apart.

## 2026-12-09 — #3818 accepted and claimed

vllm-project/aibrix#3818, read through `gh api` after the filing: open, labels `area/gateway`, `kind/feature`, `RFC` and `triage/accepted`.

**Accepted.** A maintainer applied `triage/accepted` at 2026-12-10T02:38:24Z, under two hours after the filing. In the comment that came with it:
- The four repeats are confirmed on main.
- Category performance, suggested priority P2. The scale numbers under the shipped 50 ms interval are called specific enough to act on.
- Changes 1-3 are the part with a direct profile, and the unchanged-family saving is an upper bound. The work is complementary to #2569.
- Conditions for the work:
  - scrape results, cache records and exported series stay identical, shown with the differential tests the issue describes;
  - the label-cache change is based on #3653 while that pull request is open;
  - the `%f` keys and the public bucket type stay.
- It asks for "one PR" and invites work to start.

**Claimed.** A comment at 2026-12-10T03:07:09Z claims the issue, and the issue is assigned to its author. The plan stated there:
- separate pull requests in the issue's order of changes: (1) the bucket bounds parsed once per histogram export, (2) the one-engine merge without the copy, (3) the label cache on #3653, (4) the reuse of unchanged families last, on its own;
- each with the differential tests against a copy of the current code, and `BenchmarkPodMetricsScrape` before and after;
- changes 1-3 offered in one pull request if the maintainer prefers.

**Open.** Whether it is one pull request or several: there is no answer to the claim's offer yet. No implementation of the changes has started.

## 2026-12-09 — RFC filed upstream: vllm-project/aibrix#3818

The scrape-path optimisation of `docs/design.md`, section 5.17, is filed as an RFC: vllm-project/aibrix#3818, "[RFC]: Eliminate repeated bucket parsing, label rebuilds and re-parsing of unchanged families in pod metric scrapes", opened 2026-12-10T00:49:13Z. State when read: open, labels `area/gateway`, `kind/feature` and `RFC`, no `triage/accepted`.

**What it proposes.** Four changes that remove repeated work from each pod metric scrape and keep every output unchanged (the typed scrape result, the cache's records and timestamps, the exported series), each to be shown by differential tests, fuzzing and `-race`, with the benchmark before and after:
1. parse each histogram's bucket bounds once per export instead of four times, keeping the `%f` keys;
2. strip the `engine` label without copying the series of a family with one engine;
3. cache the pod-derived label set on the `*Pod` and pass gauge label values through when their names are already in the registered order, after #3653;
4. reuse the parse of families whose text is byte-identical to the previous scrape, with conversion, records and export still run every scrape.

**What it leaves out.** The refresh interval (#3295), the metrics collected and series exported (#2569), counter semantics (#3649, #3653), float keys for `Buckets` (an alternative, since it changes a public type). It places itself under #2569's cost and states what remains of changes 1–3 if #2569 turns the percentile gauges off.

**The figures it quotes, and their tables.**
- 50 ms refresh in every shipped configuration; the loop keeps up at 16 pods and not at 32 at `GOMAXPROCS` 1, and at 32 and not at 64 at 2, with cores, scrapes a second and record ages: `results/scrape/m2-20865462/table.md`.
- The functions changes 1–3 act on: 19.0 % of the worker's CPU samples and 24.5 % of its bytes on upstream's sample, 17.8 % and 23.8 % on the scraped payload, with the per-function rows: `results/scrape/m1-table.md` (main), `results/scrape/m1-payload-load-table.md`. With the percentile gauges off, less than 11.2 % and 17.1 %: the difference of two of those rows.
- Change 4, an estimate that overstates: 55.5 % of the CPU samples (65.7 % idle, 5.8 % counting only families that never changed under load), from the parsing share on the scraped payload and the second capture's unchanged shares at 1.57 finished requests a second: `results/scrape/m4-20865462-2-estimate/table.md`.
- #3455's own loop figure for comparison (25 pods at 1.21 to 1.27 cores at `GOMAXPROCS` 2, gzip-compressed).
- The scraped body is attached to the issue (56,615 bytes, sha256 `93afe208…551c`, the second capture's `payload-load.txt`).

**What waits on it.**
- Nothing is implemented before `triage/accepted` (`CONTRIBUTING.md`: until then only investigation, reproduction and improving the issue).
- The effect on routing latency when the loop fills the CPU quota was not measured (M3, not started); the issue says so.
- The text as posted is the reference for later work; the questions the draft held for the maintainers are kept aside for the discussion.

## 2026-12-09 — Per-function rows in M1's table

M1's table (`results/scrape/m1-table.md`, `results/scrape/m1-payload-load-table.md`) now also prints, under each run's group table, the shares of six single functions (`GetPercentile`, `histogramCollector.Set`, `buildMetricLabels`, `orderedGaugeLabelValues`, `mergeEngineSeries`, `GetHistogramValue`) and the union of the five that the proposed changes act on, from the same profiles and by the same rules as the groups. The rows were added because the figures the upstream issue quotes come from them, and those figures should come from a table the script prints rather than from arithmetic by hand. The committed tables were made again: lines were added and no existing figure changed; each run's `shares.json` gained a `functions` key and its other keys and `shares-check.txt` are unchanged. At main on the sample the union is 19.0 % of the worker's CPU samples and 24.5 % of its bytes; on the scraped payload 17.8 % and 23.8 %.

## 2026-12-09 — M1 on the captured payload, M2 on both payloads, and item 3's estimate

One session on the rented machine ran three steps from one bundle (`runs/rf-scrape-bundle-session.tar.gz`, from `ed31794`): M1 at main on the second capture's `payload-load.txt`, M2 on upstream's sample, M2 on that payload. Archive `rf-scrape-session-payload-load-20261209T215850Z.tar.gz` (sha256 `653bad59…4df1`), all three steps ok, imported by `harness/scrapeimport.py`. Results: `results/scrape/m1-20865462-payload-load/` with `results/scrape/m1-payload-load-table.md`; `results/scrape/m2-20865462/table.md` (sample) and `results/scrape/m2-20865462-payload-load/table.md` (payload); item 3's estimate in `results/scrape/m4-20865462-2-estimate/table.md`.

**Machine and conditions**

- The same machine as M1's first run, as recorded: GCP `n2-standard-8`, `us-central1-a`, Intel Ice Lake (`Intel(R) Xeon(R) CPU @ 2.60GHz`, family 6, model 106, stepping 6), 4 CPUs online, 1 thread per core, 31.4 GiB; Debian 12, `Linux 6.1.0-57-cloud-amd64 x86_64`. go1.22.6 `linux/amd64`, `CGO_ENABLED=0`, `-trimpath`. AIBrix at main `20865462`.
- The session ran from 21:58:50Z to 22:47:04Z. The setup took 6 s: the machine had been stopped, not deleted, so Go and the fetched commits were still there.
- Step 1, M1: 21:58:56Z to 22:03:23Z; idle wait 61 s, ended `idle: ok`; 1-minute load 0.43 to 0.92 over the rounds, rising with the benchmark's own load; steal 0; apt and dpkg processes 0.
- Step 2, M2 on the sample: 22:03:23Z to 22:25:19Z; idle wait 75 s, ended `idle: ok`; 60 cases, 20 to 21 s apart.
- Step 3, M2 on the payload: 22:25:19Z to 22:47:04Z; idle wait 75 s (load 0.50 at the first case, the bound); 60 cases.
- M2's test ran on CPUs 2 and 3 for both `GOMAXPROCS` values, the fake engine and the runner on CPUs 0 and 1 (`taskset`, checked in the test); no CPU quota; the fake engine sent the payload uncompressed (E5).

**M1 on the payload, beside M1 on the sample** (main, `GOMAXPROCS` 1)

| | sample (`m1-20865462`) | payload (`m1-20865462-payload-load`) |
|---|---:|---:|
| payload | 62,725 bytes, 657 lines, 25 families of the set present, 35,751 bytes kept | 56,615 bytes, 638 lines, 24 present, 29,287 bytes kept |
| µs per scrape | 1,905.0 ± 0 % | 1,914.0 ± 7 % |
| KiB per scrape | 610.3 | 612.1 |
| allocations per scrape | 13,530 | 12,875 |
| CPU samples under the worker (floor 2,000) | 7,666 | 7,682 |
| parsing, of the worker's CPU / bytes | 66.0 / 61.8 % | 65.7 / 63.0 % |
| items 1, 2, 4 together, CPU / bytes | 24.3 / 29.1 % | 23.8 / 28.1 % |

- The three checks passed for the payload run: 7,682 samples under the worker; the cross-check agreed for every group function; no stack outside the worker at the depth of E3 (c = 0).
- Items 1 and 2 reach 5 % on both measures and item 4 on bytes only, as on the sample.
- Fewer allocations on the payload: it keeps 25 fewer sample lines and 51 fewer label pairs for the parser. More bytes despite that: the payload's `vllm:cache_config_info` line has 40 labels against 22 in the sample, and the text parser of prometheus/common v0.55.0 builds a map of the labels seen so far for each label name of a line (`expfmt/text_parse.go`, lines 307 to 316), so its cost grows with the square of a line's labels; the parser's bytes rose by about 31 KB a scrape there.
- The time intervals are wider than on the sample (± 7, 12 and 7 % at `GOMAXPROCS` 1, 2 and 4, against 0 to 1 %). The slow results cluster in a few rounds, and bytes and allocations stayed flat. The recorded state (load, steal, apt) does not explain it. The time difference to the sample run (+0.5 % at `GOMAXPROCS` 1) is inside that interval and is not put down to the payload.

**Item 3's estimate** (amendment E2; `m4-20865462-2-estimate`)

- M1's parsing share on the payload times the second capture's unchanged share of the read bytes under load (84.5 %, ratio of sums, at 1.57 finished requests a second): 65.7 % × 84.5 % = 55.5 % of the worker's CPU samples, 63.0 % × 84.5 % = 53.3 % of its allocated bytes. Beside it: with the every-pair floor (8.8 %) 5.8 and 5.5 %; with the median scrape (86.6 %) 56.9 and 54.6 %.
- Item 3 reaches 5 % by its estimate. No sample lay under both `parseFamilies` and a listed item, so the estimate is added to items 1, 2 and 4: together 79.3 % of the CPU samples and 81.4 % of the bytes.
- It is an estimate, not a bound: in M1's profile `parseFamilies` also holds the read of the body from the connection and the line filter's pass over every byte, which skipping an unchanged family would not remove, and parsing does not cost the same for every byte. The unchanged share comes from a CPU engine at 1.57 requests a second; a busier engine changes more often. M1's bound for cut stacks is 0.0 points; M4's verdicts are not judged again for it (E3).

**M2: the refresh loop against the number of pods** (medians of 5 rounds; the lowest and highest are in the tables)

| `GOMAXPROCS` | pods | cores, sample / payload | scrapes a second, sample / payload | of target (20 a pod) | record age p50 / p99, ms, sample | engine CPU, cores |
|---:|---:|---|---|---|---|---|
| 1 | 8 | 0.33 / 0.32 | 160 / 160 | 100.3 / 100.3 % | 25.0 / 54.6 | 0.01 |
| 1 | 16 | 0.64 / 0.63 | 321 / 321 | 100.2 / 100.2 % | 25.4 / 66.3 | 0.03 |
| 1 | 32 | 1.00 / 1.00 | 504 / 508 | 78.7 / 79.3 % | 32.4 / 92.0 | 0.05–0.06 |
| 1 | 64 | 1.00 / 1.00 | 490 / 485 | 38.2 / 37.9 % | 64.7 / 161.9 | 0.05–0.07 |
| 1 | 128 | 1.00 / 1.00 | 459 / 423 | 17.9 / 16.5 % | 138.9 / 374.6 | 0.05–0.08 |
| 1 | 256 | 1.00 / 1.00 | 427 / 430 | 8.3 / 8.4 % | 306.9 / 1,657.1 | 0.05–0.06 |
| 2 | 8 | 0.35 / 0.33 | 160 / 160 | 100.3 / 100.3 % | 24.0 / 51.6 | 0.01 |
| 2 | 16 | 0.69 / 0.67 | 321 / 321 | 100.2 / 100.2 % | 24.0 / 58.2 | 0.03 |
| 2 | 32 | 1.34 / 1.32 | 641 / 641 | 100.2 / 100.1 % | 25.5 / 63.5 | 0.05 |
| 2 | 64 | 1.98 / 1.98 | 969 / 935 | 75.7 / 73.1 % | 34.5 / 96.8 | 0.08–0.10 |
| 2 | 128 | 1.99 / 1.99 | 922 / 861 | 36.0 / 33.6 % | 70.4 / 222.7 | 0.09–0.11 |
| 2 | 256 | 1.99 / 1.99 | 890 / 833 | 17.4 / 16.3 % | 152.8 / 943.6 | 0.08–0.10 |

- Each pod's record age is read every 100 ms at a random offset; each round's p50 and p99 rest on pods × 150 reads (1,200 at 8 pods, 38,400 at 256). The payload's ages are in its table and follow the sample's within the rounds' ranges. No round had a fetch failure, a missing record or a late sample.
- *Where the loop stops keeping up.* At `GOMAXPROCS` 1 it reaches its target at 16 pods (100.2 %, 0.64 cores) and not at 32 (78.7 % on the sample, 79.3 % on the payload), where the process is at its bound of one core. At `GOMAXPROCS` 2 it keeps up at 32 pods (100.2 %, 1.34 cores) and not at 64 (75.7 and 73.1 %). The grid doubles from step to step, so the crossing is bracketed between those sizes and no finer; no pods-per-CPU figure follows from it.
- Past the crossing the completed scrapes a second stay near what the bound allows and fall slowly with more pods (504 to 427 a second at `GOMAXPROCS` 1, 969 to 890 at 2, on the sample), and the records age: at 256 pods the median age is about 300 ms at `GOMAXPROCS` 1 and about 150 ms at 2, and the 99th percentile 1.5 to 2.6 s and 0.9 to 1.2 s across the rounds.
- In the cases that keep up, the test process used about 2 ms of CPU per completed scrape (1.88 to 2.46 ms across the rounds), close to M1's 1.9 ms per scrape in the benchmark. The fake engine used at most 0.13 of a core and was not the bottleneck.
- The two payloads gave the same brackets. The payload's CPU per scrape was 1 to 5 % lower where the loop keeps up, and its saturated rates at `GOMAXPROCS` 2 were 3.5 to 6.6 % lower; every one of these differences lies inside the rounds' ranges, so 5 rounds do not resolve a difference between the payloads.
- *No CPU quota.* `GOMAXPROCS` bounds the threads running Go code, not the process's CPU: a thread in a system call, the runtime's monitor thread and the network poller can add to it. Here, at `GOMAXPROCS` 1 and saturated, the process used 1.001 to 1.004 cores while a second CPU was free, so the excess was under half a percent of a core; at `GOMAXPROCS` 2 both pinned CPUs were nearly full. The plateau of 1.00 and 1.99 cores is the bound, not the loop's demand. The shipped gateway runs under a CFS quota of one CPU, which counts every thread and throttles within each period; neither the quota nor its throttling was emulated, and the loop ran alone, without the gateway's routing and proxy work on the same CPU.

**How the numbers were checked**

- Recomputed without the harness's code: M1's medians from `raw.txt` and every share, union, floor and stack depth with `go tool pprof` (go1.22.6) alone; item 3's estimate and "together" exactly from the integer counts and the capture's line reports; both M2 tables, every cell of 12 cases and 60 rounds, from `raw.jsonl`, with each line's arithmetic checked (cores, scrapes a second, target, reads). Everything agreed.
- Privacy: the import's scan of every placed file passed; the machine reported `privacy: ok`.

## 2026-12-09 — M4 captured a second time, on a quiet laptop

The first capture of M4 (entry below) began about 1.5 minutes after the kind node's start, on a busy laptop, with nothing about the host recorded by the capture. M4 was captured again under amendment E4 of `docs/design.md`, section 5.17. Capture: `bench/testdata/vllm-0.34-cpu-metrics-2/`; analysis: `results/scrape/m4-20865462-2/` (table `table.md`), at main `20865462`.

**Which capture the later steps use, and why it was fixed beforehand.** E4 fixed, before the second capture ran, that it is the one item 3's estimate, M1 on the captured payload and M2 use if it is usable under E2 and the host settled by E4's bounds; otherwise no capture would be chosen by the scripts. Fixing it beforehand keeps the choice from following whichever result looks better. Both conditions held, so the second capture is used; the first is reported beside it.

**Conditions**

- *Before the capture.* The node was started at 21:34:40Z and watched for about 9 minutes without capturing. It peaked at 300 % CPU about 70 s after its start, its engines were Ready at 82 s, and it then held 70 to 78 % CPU and 8.0 to 8.1 of 9.7 GiB. The laptop's 1-minute load was 1.9 to 3.3, and the summed CPU outside the Docker VM about 15 % (11 to 38 %, three single samples of 52 to 63 %). The load overlapped the 2.4 to 3.8 seen earlier with other work running, so the share outside the VM became the bound (E4).
- *The settle wait.* Bounds: every engine pod Ready; in each of the last 5 samples, 15 s apart, the node at 120 % or less and the share outside the VM at 50 % or less; the 1-minute load at 4.0 or less at the last sample. Settled after 91 s and 7 samples: the second sample had 68.3 % outside the VM, and the next five were at 10.6 to 18.3 %, the node at 74 to 76 %, the load 2.37 to 3.06.
- *The host at each phase's start and end* (1-minute load; node CPU; share outside the VM; other processes above 10 %): idle start 3.06, 76 %, 14.5 %, 0; idle end 2.84, 75 %, 12.4 %, 0; load start 2.84, 816 %, 36.4 %, 1; load end 6.42, 820 %, 10.0 %, 0. Under load the engine's inference takes the node to about 8 cores.
- The capture began at 21:46:07Z and ended at 21:49:56Z; the node was stopped at 21:50:27Z. The engine pod was the same as in the first capture, restarted with the node at 21:34:45Z; its process start time was the same in every scrape.

**The two captures side by side** (first capture, then second)

| | first | second |
|---|---:|---:|
| host before the idle phase | busy, not recorded (by hand, during load: 1-minute load 8.2 to 9.2, browser about 170 %) | settled after 91 s |
| idle: scrapes, missed slots, dropped pairs | 1,199, 1, 2 (0.2 %) | 1,200, 0, 0 (0.0 %) |
| load: scrapes, missed slots, dropped pairs | 1,196, 4, 8 (0.7 %) | 1,200, 0, 0 (0.0 %) |
| usable under E2 | both phases | both phases |
| Content-Encoding to `Accept-Encoding: gzip` | none on all 1,199 + 1,196 | none on all 1,200 + 1,200 |
| response time under load, median / p99 / max, ms | 8.0 / 57.2 / 110.5 | 5.8 / 12.0 / 20.8 |
| finished requests in the load window (engine's counter) | 45, 0.75 a second | 94, 1.57 a second |
| unchanged share of the read bytes under load: ratio of sums / median / every-pair floor | 90.1 / 86.6 / 8.8 % | 84.5 / 86.6 / 8.8 % |
| idle: every read family unchanged in every pair | yes | yes |

- The engine finished twice as many requests a second on the quiet laptop, with the same replay (one request in flight). So the families that change with requests changed about twice as often, and the ratio of sums fell from 90.1 to 84.5 %. The median scrape and the every-pair floor did not move: the families that never change hold the same bytes.
- Per family under load, rows that moved by more than a point: the request-level histograms, `http_request_duration_*`, the prompt-token and prefix-cache counters 96.1 to 96.3 % → 92.2 to 92.5 %; `vllm:kv_cache_usage_perc` and `vllm:num_requests_running` 92.4 → 84.3 %; `vllm:inter_token_latency_seconds` 50.0 → 32.4 %; `vllm:iteration_tokens_total` and `vllm:generation_tokens_total` 46.7 → 29.2 %. `vllm:cache_config_info`, `vllm:engine_sleep_state`, the external prefix-cache counters and `vllm:num_requests_waiting` stayed unchanged in every pair in both captures.
- The rate on a GPU engine under load would be higher still, so these unchanged shares remain an upper side for such an engine (S-C (b)).

**How it was checked**

- The table was recomputed from the capture without the harness's code, with the gateway's line filter ported by hand, as for the first capture: every figure agreed, and the Go split matched the port in all 2,400 scrapes. The settle record was checked against E4's bounds sample by sample: the bounds first held at the seventh sample (90 s), and not earlier, because the window before it held the 68.3 % sample.
- No engine restart during the capture: the engine's process start time was the same in all 2,400 scrapes, and none of 385 counter and histogram series went down.
- The median of the response times is the mean of the two middle values when their number is even; the table's note calls its percentiles nearest-rank. Under load it is 5.8 ms by the first, 5.7 ms by the second. No share depends on it.
- `capture.json` records the harness as `95b4172` with uncommitted changes: a change to `harness/scrapeimport.py`'s import of failed sessions was in progress, outside the functions the capture and the analysis use. The analysis was made again from the committed capture with a clean tree (`ef3742b`).
- Privacy: the capture's files and the results were searched for the laptop's user and host names, the git identity, local paths, `.internal`, `metadata.google`, IPv4 addresses and the names of the programs running on the laptop: no hit. The only program names in them are the Docker and Apple names that the rule for the Docker VM's processes matches, written as the rule.

**Next**

- M1 at main on the second capture's `payload-load.txt` and M2 on upstream's sample and on that payload, in one session on the rented machine.

## 2026-12-09 — M4: how much of a scrape changes between scrapes

M4 of `docs/design.md`, section 5.17 (with E2), on one vLLM 0.34 CPU engine of the kind cluster. Capture: `bench/testdata/vllm-0.34-cpu-metrics/` (`bench/capture_metrics.py`); analysis: `results/scrape/m4-20865462/` (`bench/run-scrape-change.sh`, at main `20865462`); table: `results/scrape/m4-20865462/table.md`.

**Conditions**

- The kind node was started at 20:17:00Z; both engine pods were Ready at 20:18:35Z, and the capture began at 20:18:42Z, about 1.5 minutes after the node's start, without a wait for the node's own start-up to settle. The gateway and the envoy pods had restarted with the node and were running.
- The capture itself recorded nothing about the host. Taken by hand in another session, inside the load phase: at 20:20:07Z the laptop's 1-minute load was 8.16 (10 cores, 4 of them performance cores), the kind node at 785 % CPU and 8.0 of 9.7 GiB in `docker stats`, a browser at about 170 %; at 20:20:52Z the 1-minute load was 9.15. Nothing was taken for the idle phase.
- The engine: pod `vllm-smollm2-…-2pzch`, image `vllm/vllm-openai-cpu:v0.34.0-arm64`, model SmolLM2-135M-Instruct; its container had started at 20:17:05Z. `process_start_time_seconds` was the same in all 2,395 scrapes, and no counter went down: no restart during the capture.
- A scrape every 50 ms for 60 s per phase, with the gateway's request (`GET /metrics HTTP/1.1`, `User-Agent: Go-http-client/1.1`, `Accept-Encoding: gzip`), through `kubectl port-forward`, on one kept-alive connection per phase. Load phase: the harness's replay straight to the engine, one request in flight (12 sessions, 3 prefixes, 4 turns, 40 facts, 16 tokens).

**What the capture shows**

- *Slots:* idle 1,199 scrapes of 1,200, 1 slot missed, 2 of 1,199 pairs dropped (0.2 %); load 1,196, 4 missed, 8 dropped (0.7 %). Both phases are usable under E2.
- *Compression:* none. To the request with `Accept-Encoding: gzip`, all 1,199 idle and 1,196 load responses came with no `Content-Encoding` header and no `Transfer-Encoding`, with `Content-Type: text/plain; version=1.0.0; charset=utf-8` and a `Content-Length` equal to the bytes received. Median body 51,491 bytes idle, 56,560 under load; of them the gateway's filter passes 28,260 and 29,236 to the parser.
- *Load:* the engine's own counter of finished requests (`vllm:request_success_total`, over its labels) went from 0 to 0 in the idle phase and from 1 to 46 in the load phase's 60.0 s: 45 requests, 0.75 a second. The replay sent 47, all answered.
- *Response times* through the port-forward, median / p99 / maximum: 4.2 / 9.7 / 139.2 ms idle, 8.0 / 57.2 / 110.5 ms under load. Context only, not an in-cluster latency.

**How much changes** (shares of consecutive pairs, at 0.00 finished requests a second idle and 0.75 under load)

- Idle: every family the gateway reads was unchanged in every pair (100.0 %).
- Load: 90.1 % of the bytes the gateway reads lay in families unchanged from the previous scrape (ratio of sums over 1,191 pairs; median per scrape 86.6 %, minimum 19.2 %). Only 8.8 % lay in families unchanged in every pair of the phase.
- Families that change with every generated token: `vllm:inter_token_latency_seconds` (unchanged in 50.0 % of pairs), `vllm:iteration_tokens_total` and `vllm:generation_tokens_total` (46.7 %).
- Families that change once per request: the request-level histograms (time to first token, inference, prefill, decode, queue, end-to-end, time per output token, prompt and generation tokens) and `http_request_duration_*`, each unchanged in 96.2 % of pairs, that is 45 changed pairs for 45 finished requests; the prefix-cache and prompt-token counters likewise (96.1 to 96.3 %). `vllm:kv_cache_usage_perc` and `vllm:num_requests_running` change when a request starts and when it ends (92.4 %).
- Families that never changed: `vllm:cache_config_info`, `vllm:engine_sleep_state`, the two external prefix-cache counters, and `vllm:num_requests_waiting`, which stayed 0 with one request in flight.
- 17 of the 41 families in the set are absent from this engine's response, among them the two `vllm_omni:` families, `sglang:max_total_num_tokens` and the NIXL families.
- The CPU engine finishes few requests a second, so per-request families change less often than on a busy GPU engine; these unchanged shares are too high for such an engine (S-C (b)). A busy host can lower the request rate; it does not enter the byte comparison.
- Item 3's estimate needs M1's parsing share on `payload-load.txt`; it is not made yet.

**How it was checked**

- Recomputed from the capture without the harness's code, with the gateway's line filter (`pkg/metrics/family_filter.go` at main) ported by hand: every figure of the table agreed, and every record's split matched the Go output exactly. A second recomputation, which split the text at `# HELP` lines, agreed on the pair counts, both ratios of sums, the every-pair floor and the finished requests.
- Neither the gateway's scrapes nor the capture's own change a family the gateway reads: vLLM's HTTP instrumentator records no `/metrics` requests (no such handler series in any scrape), and every read family was unchanged in every idle pair.
- Privacy: the capture's files and the results were searched for the laptop's user and host names, the git identity, `/Users/`, `/home/`, `/var/folders/`, `/private/`, `/opt/scrape-bench`, `.internal`, `metadata.google` and IPv4 addresses: no hit; the only address is 127.0.0.1, the port-forward.

**Next**

- M1 at main on `payload-load.txt`, for item 3's estimate.

## 2026-12-09 — M1 on the rented machine: one scrape at the pin and at main

M1 of `docs/design.md`, section 5.17 (with amendments E1 to E3), ran once on the rented machine. Results: `results/scrape/`; the table: `results/scrape/m1-table.md`; pin against main: `results/scrape/m1-compare.txt`.

**Run**

- Bundle from `11249a7`, started by `bench/vm/bootstrap.sh m1`; archive `rf-scrape-m1-20261209T195022Z.tar.gz` (sha256 `9d2b795e…c534`), imported by `uv run python -m harness.scrapeimport`. It finished on the first attempt.
- Machine, as recorded: GCP `n2-standard-8`, `us-central1-a`, CPU platform Intel Ice Lake, `Intel(R) Xeon(R) CPU @ 2.60GHz` (family 6, model 106, stepping 6), 4 CPUs online, 1 thread per core, 31.4 GiB; Debian 12, `Linux 6.1.0-57-cloud-amd64 x86_64`, image `debian-cloud/debian-12-bookworm-v20261202`.
- Toolchain: go1.22.6 `linux/amd64`, `CGO_ENABLED=0`, `-trimpath`. AIBrix fetched from the public repository at the pin `1d3b1b00` and at main `20865462`. Payload: upstream's sample, the same file at both commits.
- Apt timers and unattended upgrades stopped for the run (all five units inactive). The wait for an idle machine took 2 min 45 s (19:51:57Z to 19:54:42Z) and ended `idle: ok`.
- 10 rounds, 19:54:42Z to 19:56:07Z, alternating which commit ran first; each round ran the benchmark once at `-cpu=1,2,4`. 10 results per commit and `GOMAXPROCS`, 60 in all.
- State lines at the start of each round and profile: 1-minute load 0.40 to 0.98, rising with the benchmark's own load; steal ticks 0 throughout; apt and dpkg processes 0 throughout.
- Profiles at `-cpu=1`, 60 s each: 7,333 CPU samples under the worker at the pin and 7,666 at main, above the floor of 2,000. The cross-check against pprof agreed for every group function; no stack outside the worker reached the depth of E3 (c = 0 in all four profiles; deepest stack 30 frames on CPU, 19 on the heap).

**What the table shows** (`GOMAXPROCS` 1 unless stated)

- *Per scrape, the pin:* 1,679.5 µs, 536.1 KiB, 11,723 allocations; at 2 and 4, 1,490.4 and 1,441.2 µs. The intervals of the median are 0 to 1 %.
- *Per scrape, main:* 1,905.0 µs, 610.3 KiB, 13,530 allocations. Against the pin (`benchstat`, n = 10, p = 0.000 in every row): +13.4 % time, +13.8 % bytes, +15.4 % allocations at `GOMAXPROCS` 1, and the same within a point at 2 and 4.
- *Against upstream's numbers (#3455, another machine):* 11,723 allocations against 11,720; 548,998 bytes against "535 KB", which is 547,840 if KiB. The time is not compared across machines.
- *Shares of the worker at the pin* (CPU samples / allocated bytes): item 1, the bucket bounds as text, 15.4 / 14.1 %; item 2, the label sets, 6.2 / 10.2 %; parsing (item 3) 66.4 / 61.0 %; item 4, the engine merge, 2.8 / 5.8 %; the fetch 0.8 / 0.4 %; the rest 8.3 / 8.4 %. At main: 15.3 / 13.8, 5.9 / 9.4, 66.0 / 61.8, 3.1 / 5.9, 0.7 / 0.3 and 9.0 / 8.7 %.
- The worker held 83.1 % of all CPU samples at the pin (83.7 % at main) and 99.3 % of the allocated bytes (99.4 %). `parseFamilies` was 55.2 % of all CPU samples at the pin; the 64 % of section 5.17 is arithmetic on upstream's times, a different denominator, and is not compared.
- By S-F (b) as applied in E2, items 1 and 2 reach 5 % on both measures and item 4 on bytes only; the three together hold 24.5 % of the CPU samples and 30.2 % of the bytes at the pin (24.3 and 29.1 % at main). Item 3 waits for M4's estimate. No verdict is marked not robust to cut stacks. Whether an issue is drafted is not decided here.

**How the numbers were checked**

- Recomputed without the harness's own code: the medians from `raw.txt`, and every share, the union, the focus's part, the floor and the stack depths from `go tool pprof` (go1.22.6) with focus and ignore expressions. Every figure in the table and in `m1-compare.txt` agreed. One note: main's allocations at `GOMAXPROCS` 1 have a median of 13,529.5 (five results of 13,529 and five of 13,530), printed 13,530.
- The difference between the commits, by source and profile: #3790 (`f725b035`) adds two histograms to every scrape (`InterTokenLatencySeconds`, `RequestTimePerOutputTokenSeconds`), whose two families are in the sample, so the parser keeps 351 lines and 35,751 bytes in place of 303 and 30,257. Parsing costs the same per byte at both commits (25.9 and 26.1 ns a byte in the profiles); the growth is the extra input, and most of the rest is the conversion and export of the two histograms and their one-minute means. A laptop ablation of main without #3790's additions to the worker matched the pin in bytes and allocations and in time within noise (not a result; another machine and toolchain).
- The 60 s profiles show a larger difference than the 1 s rounds (+249 µs against +225 µs a scrape): `cleanupOldSnapshots` rebuilds the one-minute history on every call and the history grows over a longer run. The shares come from the profiles and the times from the rounds, as the protocol says.
- Privacy: every file under `results/scrape/` (profiles read as decompressed bytes and as their string tables) was searched for the laptop's user and host names, the git identity, `/Users/`, `/home/`, `/root`, `/var/folders/`, `/private/`, `/tmp/`, `/opt/scrape-bench`, `.internal`, `metadata.google`, `projects/<digits>`, IPv4 addresses, the OS Login name form and `scrape-bench`: no hit. The machine's own identity strings are not recorded in the archive; the machine scanned for them before packing and reported `privacy: ok`.

**Found on the way**

- Every state line on the machine printed pgrep's warning that a pattern longer than 15 characters matches nothing. In procps-ng 4.0.2 the warning is printed only after a search has found 0 (`src/pgrep.c`, lines 759-761), and with the real pgrep 4.0.2 the pattern counted 0, 1, 2 and 5 processes as planted. So the recorded counts of 0 are measurements. The count now uses one name a call (`605d21f`); the M1 bundle ran with the old one.
- The laptop's final scan has no pattern for IPv4 addresses and checks the machine's identity by value only through an optional file; the scan above covered both by hand.

**Next**

- M4's capture on the kind cluster, then M1 on the captured payload and item 3's estimate; M2.

## 2026-12-09 — Measurement code for the scrape path: M1, M2 and M4

The protocol of `docs/design.md`, section 5.17, now has code: M1 (one scrape), M2 (the refresh loop against the number of pods) and M4 (how much of a scrape changes). Nothing that counts has run. M1 and M2 run on a rented `linux/amd64` machine (amendment E1); M4's capture needs the kind cluster.

**Failed attempt: M1's profile on the laptop**

- Smoke profiles of upstream's `BenchmarkPodMetricsScrape` at the pin, `-cpu=1`, 3 s, on the Apple M4 laptop (macOS 27.2.1). Not results.
  - Built by go1.22.6 (external linking): of 3.40 s of samples in 3.81 s, 2.49 s (73.5 %) lay under the HTTP client's `net/http.(*persistConn).writeLoop` in `syscall.write`, which sends a GET request of a few hundred bytes; 0.46 s (13.5 %) under `cache.(*Store).worker`. 4,706 scrapes at 756 µs.
  - Built by go1.27.5: 60.2 % under `writeLoop`, 21.0 % under the worker.
  - `/usr/bin/time -p` over 5,000 scrapes: 3.89 s real, 3.59 s user, 0.21 s system. So the time charged to the write is not spent in the kernel; the darwin CPU profiler charges samples to the wrong thread.
- At that rate a 60 s profile holds about 800 samples under the worker, below the protocol's floor of 2,000, and those it holds would be a biased subset.
- The same go1.22.6 binary built for `linux/arm64` and profiled in a container on the laptop: 87.8 % of all samples under the worker, `parseFamilies` 60.3 % of all and 68.7 % of the worker. That is close to the share upstream's numbers imply (about 64 %, section 5.17). A diagnostic, not a result.
- So S-E moved from (c) to (b): M1's timings and profiles and M2 run on the rented machine (amendment E1).

**Decisions recorded in section 5.17**

- *E1.* The rented machine: GCP `n2-standard-8`, `us-central1-a`, `--threads-per-core=1`, `--min-cpu-platform="Intel Ice Lake"`, Debian 12. It reported 4 CPUs, one thread per core, family 6 model 106 stepping 6, kernel `6.1.0-57-cloud-amd64`.
- *Main commit for S-A (b): `20865462`.* Upstream main after #3788. Between `b4bd176a` and it, `pkg/metrics` is unchanged; in `pkg/cache` only `kvcache/*` (built with the `zmq` tag only) and the sync-indexer adapter in `store_providers.go` change; `pkg/types` gains `ChatCompletionRequest.UnmarshalJSON`. None is on the worker's path. The benchmark file and the sample payload have the same sha256 at the pin and at main.
- *E2.* The details the protocol did not settle: M1's timing rounds alternate between the two commits; M2's record ages are sampled at a random offset inside each 100 ms slot, because a fixed 100 ms keeps step with the 50 ms ticker (laptop smoke medians of 2.0, 46.1 and 21.9 ms in three runs, not results); M4's unchanged share, the bytes counted and the pairs; and how S-F's thresholds and "together" are judged (exactly, on the integer counts, rounded half up to the printed figure).
- go1.22.6 is the toolchain line of both commits' `go.mod` (`go 1.22.5`, `toolchain go1.22.6`). The machine installs it from go.dev and checks its published sha256.

**What was built**

- *The machine's side*: `bench/make-scrape-bundle.sh` packs committed files into one bundle; `bench/vm/bootstrap.sh` checks the machine (x86_64, 4 CPUs, one thread per core, free disk), stops the apt timers for the run, installs git and go1.22.6, fetches AIBrix from the public repository at the fixed commits, runs detached with a status command, scans every file for the machine's identity strings, and packs one archive whose name marks success only at the end.
- *M1*: `bench/run-scrape-bench.sh` on the machine (10 rounds at `-cpu=1,2,4`, profiles at `-cpu=1` for 60 s, the floor of 2,000 samples under the focus); `harness/scrapeimport.py` on the laptop (checks the archive, makes pprof's reports, benchstat and the table); `harness/scrapebench.py` (reads the profiles' protocol buffers, the shares of the six groups, the cross-check against pprof's own cumulative column, the verdicts of S-F).
- *M2*: a test in package `cache` that runs upstream's `initMetricsCache` with its own workers and queue against a fake engine in a separate process, one port per pod; `bench/scrape/run-scrape-loop.sh`; `harness/scrapeloop.py`.
- *M4*: `bench/capture_metrics.py` (not run); two Go tests that print the families the gateway reads from AIBrix's own `getAllAvailableMetrics` and `rawFamiliesToParse`; `harness/scrapechange.py`.

**How it was checked**

- 466 unit tests pass (`uv run pytest`). The share computation is tested on synthetic profiles and agreed with `go tool pprof`'s cumulative column to 0.005 percentage points on 16 functions of a smoke profile.
- Go: `go vet` and `go test -c` at both commits, for `darwin/arm64` and `linux/amd64`; the tests that need no opt-in pass.
- End-to-end smokes on the laptop: a bundle from a throwaway clone, the bootstrap's own functions against a stand-in metadata server, the M1 runner at both commits, and the import of an archive. The import refuses a laptop archive (its `go:` line says `darwin/arm64`); it ran to the end only on a copy edited to carry the `linux/arm64` profiles.
- The bootstrap's Linux branches (GNU tar, GNU grep, bash 5.2, `/proc`, detaching and the status command) ran in an offline Debian 12 container on the laptop, with stand-ins for sudo, systemctl, pgrep and the metadata server.
- The families the gateway reads, printed by compiling the two Go tests (`TestRFPrintScrapeMetricNames`, then `TestRFFamilyLines`): 39 at the pin and 41 at main, from the 44 and 46 metric names a worker scrape asks for. The sets include `sglang:max_total_num_tokens`, which `rawFamiliesToParse` always adds, and the two `vllm_omni:` request families that `preferOmni` adds. 23 and 25 of them are in upstream's sample, keeping 30,257 and 35,751 of its 62,725 bytes. 23 is the number #3455 gives. *Note of 2026-12-09:* this line was changed once to 37 and 39, the sets without the two `vllm_omni:` families, after a check that left out what `preferOmni` adds; 39 and 41, the families in the set, are right. They also equal the counter, gauge and histogram names (44 and 46 less 5 label metrics).

**Found and fixed while building**

- A first version of the share table counted every item into "together", listed or not, and showed runs that had stopped below the floor; `shares.json` is now written only for a valid run.
- A check for local paths in a profile piped `gzip -dc` into `grep -q`, which under `pipefail` can report a found path as clean; the scans now read files.
- The capture reused a kept-alive connection after the idle phase, which vLLM's server closes after 5 s; it now opens a new one and retries once on a reused one.
- The early identity check did not cover the run's path, which Go writes into the profiles; an instance named like a word of that path would have failed the run only after the timed work.
- A run killed by SIGTERM was recorded as `exit: 0`.

**Not verified**

- No step has run on the rented machine: passwordless sudo, apt, the metadata server's real values, the go.dev download and the fetch from GitHub by commit, and the real runners on Linux.
- M4's capture and its analysis on a real capture.
- vLLM 0.34 probably does not compress `/metrics` (by reading). If M4 confirms it, M2's fake engine, which sends a gzip copy as the protocol says, differs from a real engine; the encoding is a setting.

**A lead outside this item, by reading only, not verified**

- AIBrix maps `NixlNumFailedTransfers` and `NixlNumFailedNotifications` to `vllm:nixl_num_failed_transfers` and `vllm:nixl_num_failed_notifications` (`pkg/metrics/metrics.go` at main). vLLM 0.34 defines them as prometheus_client counters, which the text format names with `_total`, and vLLM's own test reads `vllm:nixl_num_failed_transfers_total`. If so, the gateway never finds them. Not checked on an engine with NIXL; duplicates not searched.

**Next**

- M1 at the pin and at main on the rented machine, then the import and the table here.
- M2 and M4's capture.

## 2026-12-09 — The optimisation item moves to the metric scrape path

The three hot spots of the profiles, and a fourth candidate, prefix-match cost with many holders, were weighed against what upstream accepts. None is filed. The optimisation is now looked for on the gateway's metric scrape path; `docs/design.md`, section 5.17, has the choice and a protocol that is proposed and not confirmed.

Nothing was run for this entry. AIBrix was read at the pin `1d3b1b00` and compared with main at `b4bd176a`; upstream's issues and pull requests were read through `gh api`.

**Prefix-match cost with many holders: checked, not filed**

- The claim: in both prefix indexes a request's match does map work per (block, holder) pair, and the candidate stage (K=64) does not bound it.
- By reading, it holds.
  - Standard index: `seqSearchPrefix` and `matchPods` (`pkg/utils/prefixcacheindexer/hash.go`) walk the smaller of a block's holders and the pods still matching, with a map read and one or two map writes per pod.
  - Sync index: `MatchPrefix` (`pkg/utils/syncprefixcacheindexer/sync_hash.go:279`) ranges over every holder of every matched block, ready or not.
  - Above 64 pods each request matches once against the whole ready set: `FindCandidates` above 512 pods, `CandidateScores` over the whole-fleet scout up to 512 (`algorithms/candidates.go:338`). #3343 removes the repeats, not the first match.
  - `AddPrefix` of the standard index scans every holder of every block for stale ones under the table's one write lock (`hash.go:183`).
- What weakens it.
  - Upstream describes the cost the same way: "a request costs O(pods holding its prefix) per block" (#3291), with holders "typically `0..32`" (#3553).
  - Upstream benchmarks the worst case of the sync index. `BenchmarkMatchPrefixSharedPrefix` (#3089) makes every pod hold all 3,750 blocks, at 8 and 96 pods, and its description leaves "the per-pair map read and write" as the remaining cost. So it is true of the router-level benchmarks and of the standard index that no upstream benchmark makes every pod hold a prefix, and not true of the sync index.
  - How many pods hold one prefix in real routing was not measured. Under the default blend a prompt stays on the pods that hold it until the load-imbalance gate moves it, which a maintainer confirmed as intended (#3718).
  - A maintainer declined a change to the standard index on 2026-12-04 because it saved 25 to 30 µs a request, "invisible next to time to first token", and asked for a production profile before reopening (#3651).
- A benchmark of it was tried on the laptop, outside this repository. Its numbers are not results and are not recorded.
  - It used the code-default block sizes, 4 bytes in the standard index and 16 in the sync index. The shipped manifest sets 128, and the sync index switches to the engine's block size at the first event: 64 tokens, 256 bytes, on the L4 engines here. Its block counts were 32 and 16 times too high for the same token bytes.
  - Its fixtures stayed live for the whole process, so each case ran with the others' heaps in place.
  - Its update mode passed every pod to `PostRouteUpdate`, where the gateway passes the candidates.
- Found on the way, by reading.
  - With KV-event sync, `kvSyncPrefixCacheRouter.PostRouteUpdate` matches the whole ready list again to get the hashes and drops the matches (`prefixcache/router.go:603`). Without the candidate stage that is a second full match a request. The open #3788 keeps the line.
  - `AddPrefixWithMedium` stops at `maxPrefixesPerContext` before it looks the prefix up (`sync_hash.go:586`), so at the cap a routed pod is not added to a prefix that is already indexed. The cap is not applied to KV events.

**What upstream accepts as a performance change** (read: #3752 and #3775, #3651 and #3654, #3545, #3740, #3455, #3295, #3718, `CONTRIBUTING.md` and the pull-request template on main)

- An accepted issue has evidence from upstream's own benchmark at a named commit; numbers at the deployed core count, since the shipped gateway has `cpu: 1`; a root cause by file and line; a small change with an explicit out-of-scope list.
- A merged change shows that its output is unchanged in three ways: differential tests against a copy of the old code, fuzzing, and a mutation check. Benchmarks are interleaved rounds with ranges, at `-cpu=1,2,4`.
- Declined: intended behaviour (#3718); a default the maintainers want kept (#3295); a small saving at one core in concurrency-sensitive code (#3651).
- `CONTRIBUTING.md`: an issue is opened when the work is not already tracked, and implementation waits for `triage/accepted`.

**The other candidates** (`docs/design.md`, section 5.17, has the table)

- Typed decoding of KV events: 132.7 µs for the 4,864 token IDs of the captured batches, about 27 ns per token ID. Small by #3651's yardstick, and the open #3766 and #3788 change the file.
- `GeneratePodKey` and the lookups after it: tens of microseconds a decision, on a path with several contributors.
- The repeated match in `PostRouteUpdate` without KV-event sync, the hot spot of the profiles: by arithmetic about 48 µs a decision (21.7 % of 221.4 µs at 64 pods), and only on the path that skips the candidate stage. Not filed.
- The same repeat with KV-event sync (above, by reading): not profiled; held until #3788 merges.
- Memory per block of the two prefix indexes: kept as future work. By adding up structure sizes, 0.7 to 0.8 KB (standard) and about 0.4 KB (sync) live per block. Upstream's #3792 reports about 2.5 KB of resident memory per block for a table of 10 M blocks, on a 0.5.x fork and counting the whole process. Neither estimate is measured.

**The metric scrape path** (by reading; upstream's numbers are from #3455)

- The shipped manifest sets the metric refresh to 50 ms; the code default is 1,000 ms. A pull request to drop the override was closed: "50ms is required" (#3295).
- Upstream measured one scrape at 2.10 ms in its benchmark and 2.28 ms of process CPU with a compressed response, with 11,720 allocations and 535 KB; and 1.21 to 1.27 cores for 25 pods at 50 ms. By arithmetic, 20 to 24 pods fill one CPU, and the gateway has one.
- Upstream's profile before that change put about 75 % of a scrape in the parser. If its whole saving came out of the parser, 64 % is still there.
- Four pieces of repeated work in one scrape, none named in an upstream issue or pull request:
  1. each histogram bucket bound is formatted to text once (`pkg/metrics/utils.go:212`) and parsed back four times: three times for p50, p90 and p99 (`types.go:199`) and once for the exported snapshot (`custom_metrics.go:369`);
  2. every call that exports a metric rebuilds the pod's label set (`custom_metrics.go:535`, `:572`);
  3. a family whose text has not changed since the last scrape is parsed again;
  4. the merge of a data-parallel pod's engines copies every series that has an `engine` label, also when the pod has one engine (`pkg/metrics/engine_series.go:48`).
- With upstream's vLLM sample a scrape converts 26 of the 44 requested metrics, 11 of them histograms; 13 more are mapped but absent, and each builds two errors.
- Item 3 can skip parsing, not exporting: the worker adds each counter's cumulative value on every scrape (open issue #3649), so skipping an export would change those series.
- Per tick, `updateModelReplicaMetrics` sets a constant gauge for every ready pod (`pkg/cache/cache_metrics.go:790`).
- The cited code is unchanged on main at `b4bd176a`. #3790 added to each scrape there: two histograms, one-minute means for more histograms, and a prefix-cache hit ratio.
- Open upstream work on the same files, for other reasons: #3653 (the fix for #3649), #3741, #3473 (draft), #2692.

**Not verified**

- What share of a scrape each of the four items takes. No profile was taken.
- Whether a real vLLM engine compresses its `/metrics` response, and how often its families change between scrapes.
- The memory estimates of the two indexes.
- The Google Doc of upstream's RFC #3751 was not read.

**Next**

1. Settle the choices S-A to S-F of section 5.17.
2. M1: the benchmark and profiles of upstream's `BenchmarkPodMetricsScrape`.

## 2026-12-08 — Line-level reports of the two profiles

C5 of `docs/design.md`, section 5.16, asked for `-list` reports; the profile run made none. They are made now from the committed profiles, with no benchmark run again.

**Method**

- Command: `bench/list-profiles.sh` at `dde18b6`, 00:47Z on 2026-12-09.
- Source: an export of the pin `1d3b1b00` with `bench/fleet-sizes.patch` and the ingestion benchmark in `pkg/kvevent`, laid out under its module path, which is how the `-trimpath` profiles name their files.
- Each case lists the functions its hot spots rest on, under its own focus, with `-relative_percentages`, so each report's total is C1's denominator. CPU and allocated bytes; 22 reports, and `list-meta.txt` with the functions each one lists.
- Checks: every listed source line matched the export (3,994 lines); per-line values add up to each function's total, and the totals match the `-top` focus reports.
- Shares below are a line's value over its report's total, both printed in the report.

**What the lines show**

- *Decoding* (`ingest-decode`, 14.48 s and 34.27 GB under `DecodeEventBatch`):
  - `msgpack.Unmarshal(data, &raw)` into `interface{}` (`msgpack_decoder.go:45`): 10.39 s (71.8 %) and 23.76 GB (69.3 %);
  - the walk that follows (line 64): 4.05 s (28.0 %) and 10.45 GB (30.5 %). In it: `parseUint32` once per token ID (line 294), 1.32 s (9.1 %); the `[]uint32` made for the token IDs (line 287), 4.17 GB (12.2 %); their conversion to bytes in `convertTokenIDs` (line 787), 4.13 GB (12.1 %).
  - So a typed decode would remove the generic unmarshal and, with it, the per-token conversions from `interface{}`.
- *The ingestion pass* (`ingest-decode-handle`, 18.04 s): `HandleEvent` creates a context with a 10 s timeout for every event (`handler.go:52`), 0.99 s (5.5 %). Not judged against rule 3.
- *`GeneratePodKey`* (least-request): one decision derives the same pods' keys in several places.
  - At 64 pods, full path (19.10 s): `runningRequestsWithLocalFallback` (cache, line 303) 1.15 s (6.0 %), and `routeutil.RequestCounts` (line 117) 0.81 s (4.2 %) for the same pods.
  - On the candidate stage at 4,096 pods (19.11 s): `GetMetricRecordByPod` (`cache_impl.go:175`) 0.77 s (4.0 %).
  - `GetMetricRecordByPod`, `GetMetricRecordByPodModel` and `GetPodsReadySince` follow the key with a `metaPods.Load`, and `runningRequestsWithLocalFallback` does when the pod is not in its live counts; `RequestCounts` only indexes a map with it.
- *`PostRouteUpdate`* (full prefix-cache, 64 pods, 21.66 s): the repeated `matchPrefix` (line 556) 4.71 s (21.7 %), and `AddPrefix` (line 567) 6.96 s (32.1 %), of which its `store.Put` (`prefixcacheindexer`, line 214) is 3.03 s, 14.0 % of the decision.

**Found while building**

- The script's first check for an empty list could not catch one misspelled alternative among several; a `GetPodRunningRequests` in the routing pattern matched nothing in any case. It is removed, and `list-meta.txt` now names the functions each report lists.
- pprof's "No source information" line is now checked too, and a missing focus report stops the script with a message. The reports were byte-identical before and after these changes.

**Next**

- The choice of hot spot for the optimisation item, now with these lines.

## 2026-12-08 — No further defect issue in this project

Decided after the checks of the two entries below; recorded in `docs/design.md`, sections 5.9 and 7.

- Not filed: the half-open subscription, the reset gap, and leads 1, 3 and 4.
- The three hot spots of the profiles stay candidates for the optimisation item of checkpoint 2; which to file is open. (Corrected: this said they were not filed and that checkpoint 2 had no measured optimisation; that was not decided.)
- Recorded as worth filing outside this project: lead 2, StormService's `InPlaceIfPossible` falling back to a recreate when a probe leaves out a defaulted field or a `fieldRef` has no `apiVersion`. It concerns the controller, not the gateway's view.
- For defects, the upstream record of this project stays #3728 (accepted) and #3774 (merged).

**Next**

1. Item 7 of section 5.9: the README's result table, from a script, and the blog post draft.
2. The lost-event scenarios on GPU engines (section 5.12, V-A (a)), with the engines' async-scheduling setting.
3. Which hot spot to file for the optimisation item; its issue, then the change and its benchmark after `triage/accepted`.
4. The load view, added to checkpoint 2 (`docs/design.md`, section 5.4): read the load path into section 3, then its options and protocol.

## 2026-12-08 — The other issue candidates, checked again on main

The half-open subscription is not filed (`docs/design.md`, section 7: the real-cluster scenarios behind that decision). The other candidates were read again at upstream main `bcc744ec` (2026-12-08 15:29Z). Nothing was run.

**Still present on main, by reading**

- *Lead 1, KV-event sync off with the guide's settings.*
  - The guide's Quick Start still sets `AIBRIX_PREFIX_CACHE_USE_REMOTE_TOKENIZER=true` and `AIBRIX_PREFIX_CACHE_KV_EVENT_SYNC_ENABLED=true` only (`kv-event-sync.rst`), and the gateway manifest still sets `AIBRIX_PREFIX_CACHE_TOKENIZER_TYPE` to `character` (`config/gateway/gateway-plugin/gateway-plugin.yaml`).
  - The cache still requires `remote` (`validateKVEventConfiguration`, `pkg/cache/kv_event_manager_zmq.go`), logs `Failed to initialize KV event sync` once and goes on (`cache_init.go`).
  - The router does not look at that outcome: with the two flags set it runs in KV-sync mode on the shared sync index (`prefixcache/router.go`, from line 300), and adds each routed prefix to it (`PostRouteUpdate`). So, by reading, it routes on the prefixes it routed itself and never learns an engine's removals or the stores of requests that did not pass through it, while its log says `kv_sync_enabled=true`.
  - `ENV_VARS.md` still names the third variable; the guide does not.
- *Lead 3, the guide's vLLM flags.* `--enable-kv-cache-events` and `--kv-events-publisher=zmq` are still in `kv-event-sync.rst` (two places).
- *Lead 2, StormService in-place fallback.* `normalizePodSpecRuntimeFields` (`pkg/controller/roleset/inplace_update.go`) still strips no probe defaults and no `fieldRef.apiVersion`.
- *Lead 4, the mock's `/tokenize`.* It still answers `'prompt' is a required parameter` to an empty prompt (`development/app/app.py`).

**New upstream work that overlaps**

- #3788 (opened 2026-12-08, open, 38 files): tokenization, offload tiers, cache salt and restart detection for KV-event sync. It changes `kv-event-sync.rst`, `zmq_client.go` (a socket monitor that watches for publisher restarts), `msgpack_decoder.go` and `pkg/kvevent/manager.go`.
  - So the decoding hot spot overlaps both #3766 and #3788, and an engine restart inside its container, left open in #3728, is being handled there.
  - Its changes to the guide do not touch the lines of leads 1 and 3 (searched in its patch).
- #3772 (open feature): subscribe to every data-parallel rank.
- Duplicate searches repeated for leads 1 to 4 (`TOKENIZER_TYPE remote`, `kv event sync tokenizer type`, `enable-kv-cache-events`, `kv-events-config guide`, `InPlaceFallback`, `in-place probe`, `tokenize empty prompt mock`): nothing on them.

**Not verified**

- None of the four reproductions was run again at the pin; their runs are from `5eb34877` (2026-12-03 and 2026-12-04).

**Next**

- Choose which candidates to file. For each, the reproduction runs again at the pin and the duplicate search is repeated just before the draft.

## 2026-12-08 — The half-open subscription: evidence re-checked, impact and a fix direction by reading

Before an issue is drafted: the runs checked again, the mechanism read in AIBrix, vLLM and libzmq, and the duplicate search repeated.

**Runs** (files in `runs/`, not committed)

- The counted runs of the final scripts all give the same result: the `halfopen` mode of `repro/halfopen-subscriber/repro.sh`, 3 of 3 with no event received (05:18Z to 05:31Z), its control 3 of 3 recovered; `partition`, 3 of 3; `partition-default`, 1 of 1; `partition-control`, 3 of 3 recovered.
- The inconclusive runs of the morning were earlier versions of the script, which compared the score as the string `100` (entry "The half-open subscription: minimal reproduction and duplicate search").
- In each counted `halfopen` run the gateway's side kept its connection on the same local port while the engine's side had none, the gateway logged no line about A's stream, and processed no batch from A after the rule.

**Why the gateway cannot notice** (AIBrix `1d3b1b00`)

- The SUB socket gets two options only, IPv6 and the subscription (`Connect`, `pkg/cache/kvcache/zmq_client.go`). No ZMTP heartbeat, no TCP keepalive; nothing else in `pkg/` sets either.
- `consumeEvents` treats a poll timeout as "no data available" and polls again. The client reconnects only on a poll or processing error. An idle engine and a dead connection look the same.
- A SUB socket sends nothing after its subscription, so no packet goes to the engine that would draw its reset.
- vLLM 0.34.0's publisher sets no heartbeat or keepalive on its PUB socket either (`ZmqEventPublisher`, `vllm/distributed/kv_events.py`, read in the package of the CPU image).

**What would let it notice** (by reading; nothing was changed or run)

- libzmq 4.3.5 (`zmq_setsockopt(3)`; `src/zmtp_engine.cpp`, `src/stream_engine_base.cpp` at tag `v4.3.5`): with `ZMQ_HEARTBEAT_IVL` set, a socket sends a PING every interval; with `ZMQ_HEARTBEAT_TIMEOUT`, it closes the connection when no traffic follows a PING in time. The peer answers a PING with a PONG by itself, with no option set (`process_heartbeat_message`). A connecting socket then reconnects.
- The Go binding AIBrix uses, `github.com/pebbe/zmq4` v1.4.0 (`go.mod`), has `SetHeartbeatIvl`, `SetHeartbeatTimeout` and `SetHeartbeatTtl`, and the TCP keepalive setters.
- After such a reconnect, the next live batch shows the gap, and the client's replay or its clear of the view follows: the path the blackout runs exercised (entry "Lost events").
- The fix belongs on the gateway's side: the engine's end of the connection is already gone, so nothing the engine sends on it can reach the gateway. A TTL advertised by the engine's own PINGs would also end it, but needs a vLLM change and covers vLLM only.

**How long it lasts, and what it costs** (by reading, unless stated)

- It ends only when the gateway subscribes again: when the pod is deleted, changes IP, model or LoRA, stops being subscribable, or restarts a container (`OnPodUpdate`, `isSamePod`, `pkg/kvevent/manager.go`), or when the gateway restarts. A NotReady flap keeps the old subscription.
- The 20-minute expiry of the sync index does not end it for entries still in use: a match refreshes the matched pod's access time (`MatchPrefix`, `sync_hash.go`).
- The gateway still adds the prefix of each request it routes to the target pod (`kvSyncPrefixCacheRouter.PostRouteUpdate`). So what it loses is the engine's removals and clears, and the stores of requests that did not pass through this gateway replica. The minimal reproduction sends its prompts straight to the engine to show the second; the lost-event runs show the first: 12 of 24 probes over-estimated, in a cascade.
- Measured on idle engines (entry "The cost of a wrong route"), a request routed to a pod without its prefix pays 104 ms (512 tokens) to 2.44 s (8,192 tokens) more TTFT on an L4.
- Observed duration: at least about 3.5 minutes after the partition in the default run; longer was not measured.

**Upstream**

- Main was at `bcc744ec` (2026-12-08 15:29Z), 10 commits after the pin, none in `pkg/cache/kvcache`, `pkg/kvevent` or `pkg/utils/syncprefixcacheindexer`.
- Duplicate search, issues and pull requests, open and closed: AIBrix for `heartbeat`, `keepalive`, `half-open`, `half open`, `ZMQ reconnect`, `zmq subscription`, `kv event stale`, `no kv events`, `SUB socket`; vLLM for `kv events heartbeat`, `ZmqEventPublisher heartbeat`, `kv events keepalive`, `kv_events zmq heartbeat`. Nothing on this. The nearest, #3140 (merged), handles duplicate batches and publisher restarts.
- AIBrix's CI runs the ZMQ-tagged Go tests against `libzmq3-dev` (`make test-zmq`, `.github/workflows/lint-and-tests.yml`), and the client's tests use real sockets on `127.0.0.1` (`zmq_client_test.go`).

**Not verified**

- How often such a partition, or another loss of the engine's end without a packet to the gateway, happens in real clusters.
- The libzmq version in vLLM's and SGLang's Python packages, and so whether they answer PINGs. Heartbeats need libzmq 4.2 or later (`pebbe/zmq4` refuses them below it); the PONG was read in 4.3.5 only.
- That heartbeats end the half-open state with AIBrix's client: no fix was written or run.

**Next**

- The issue draft, after the decision to file.

## 2026-12-08 — Corrections to the checkpoint 2 entries, and fixes to the checks

The checkpoint 2 entries below and `docs/design.md` were checked against the run files, the result files and AIBrix at the pin. Every reported number was recomputed from them and holds: the tables, the figures, the profile shares, the benchstat medians. What was wrong or missing is corrected in place; a changed statement is marked "Corrected".

**What changes in the findings**

- *Half-open over-estimates* ("Lost events", below). 6 of the 12 were on prefixes the victim still held in full at the lift. Earlier probes in the same run, themselves over-estimates routed to the victim, evicted them, and those removals did not reach the gateway either. The count stands; the mechanism is a cascade.
- *Async scheduling on GPU engines* ("Validation on GPU engines"). Not verified: the runs did not read the setting, so they do not test the main thing the CPU runs could not.
- *Rule 4 of the profiles* ("The two profiles").
  - The open #3766 changes `msgpack_decoder.go`, the decoding hot spot's file, for other reasons.
  - #3343, merged before the pin, reuses the prefix match within a decision on the candidate stage only, on purpose. So the repeated match in `PostRouteUpdate` remains only on the full path: 64 pods or fewer by default, or the stage off.
  - Each `GeneratePodKey` in the cache's reads is followed by a `metaPods.Load`, which repeats with it; the entry had judged those loads unavoidable.
  - Some costs that meet rule 1 but were neither listed nor judged are now listed; the list is not exhaustive.
- *Absolute routing cost.* For `FleetRouting_Full` at 4,096 pods the profiled runs are 18 % (prefix-cache) and 26 % (least-request) slower than the fleet-size run; the other four profiled routing cases agree with it within -6 to +3 %. Absolute routing costs come from the fleet-size run; the ingestion costs only from the profiled runs.
- Smaller corrections: the capture's chain count, the samples under each profile's timed function, the L4's clock readings, the A100's engine-to-client share, the spike's replay and delivery times, the reset reproduction's timing, the time origins after a lift, the TTFT runs' missing harness commit, and where the TTFT costs come from.

**Fixes to the checks.** None changes a reported number.

- `bench/run-profiles.sh`: the check for a focus that matches nothing could not fail, because pprof prints "Showing nodes" then too. It now fails on a zero total. Checked on the committed reports (none trips it) and on a focus that matches nothing (it trips).
- `bench/capture_kv_batches.py`: the dirty flag was read after the capture wrote its files into `bench/`, so it was always set; the committed capture's metadata shows it. It is now read first.
- `harness/ttft.py`, `harness/modal_ttft.py`: a metric missing from `/metrics` counted as 0, so the idle and preemption checks could pass without data. The preflight now requires every metric they read. The run file now names the harness commit.
- `harness/allowproxy.py`: only GET, HEAD and POST pass. A refused request is answered before its body is read, and its connection is closed. Bodies over 8 MiB get 413. The counters are updated under a lock.
- `harness/evictcheck.py`: `Failed to recreate replay socket` and `Failed to clear the cached view` now make a run invalid. Neither is in any run's log. `Replay retry … failed` stays allowed: the startup replay's first attempt usually fails on a new pod and is retried (`Start`, `zmq_client.go`).
- `harness/blackout.py`, `harness/lost.py`, `harness/evict.py`: a rule is recorded before it is inserted, so an insert that times out after taking effect is still deleted. SIGTERM now ends a run through its cleanup.
- `repro/halfopen-subscriber/repro.sh`: a failure to list the rules no longer reads as "none"; at the start it makes the run inconclusive. `repro/reset-idle-engine/repro.sh`: its comment now gives the real timing.
- Tests: 6 added; 219 pass.

**Not verified**

- The changed scripts were not run against the cluster or Modal. The shell function was exercised with fake outputs; the Python changes by their unit tests.

**Next**

1. Which candidates of section 7 to file, with the corrected rule-4 context.
2. Item 7 of section 5.9: the blog draft and the README's result table.
3. The lost-event scenarios on GPU engines (section 5.12, V-A (a)). The session also reads each engine's async-scheduling setting from `/server_info`.

## 2026-12-08 — The two profiles: three costs meet the four rules; decoding KV events is the largest

Item 9 of `docs/design.md` section 5.9, by the protocol of section 5.16 (Q-A (a), Q-B (a), amendments C1 to C5).

**The captured batches**

- Command: `uv run python -m bench.capture_kv_batches --context kind-aibrix-rf --out bench/testdata/vllm-0.34-cpu`, 16:40Z.
- Engine: one vLLM 0.34.0 CPU engine of the kind cluster (`vllm-smollm2-…-2pzch`, SmolLM2-135M-Instruct, block size 128).
- Requests: 48 replay requests (12 sessions × 4 turns, 3 shared prefixes, salted with the start time) and 2 sentinels, sent straight to the engine.
- Result: 17 batches of one `BlockStored` each, 12 KB, sequence 0 to 16 with no gap.
  - 5 chains start from an empty prefix: the 2 sentinels of 4 blocks, and the 3 shared prefixes of 6 blocks. (Corrected; this said 4.)
  - 12 events add one block each, from later turns.
  - Blocks the engine did not fill publish nothing, hence the few batches.
- Checks: no `BlockStored` has a parent outside the capture. `TestIngestCapturedBatches` takes all 17 events, and the index then matches a stored chain with a score of 100.
- Stored as `bench/testdata/vllm-0.34-cpu.bin`, with `.json` (sha256 `02b111f2…`).

**Method**

- Command: `bench/run-profiles.sh` at `00bcdef`, 16:44Z to 16:49Z.
- Toolchain and setup:
  - go1.22.6, external linking, `-trimpath`;
  - the kind node stopped, AC power, a browser open;
  - 1-minute load average 3.6 to 5.4.
- 11 cases, 20 s each. Every CPU profile held more than 10 s of samples in all. Under each case's timed function, C1's denominator, the `ProcessBlockStored` case held 5.70 s (570 samples) and every other case 14.48 s or more; the script checked only the totals.
- Shares are relative to the samples under each case's timed function (C1, `-focus … -relative_percentages`).
- Output: `results/profiles/`, with the profiles, the `-top` reports over all samples and under the focus, and `meta.txt`.

**Hot spots that meet all four rules** (rule 1: at least 10 %)

| Path | Hot spot | Share (CPU / allocated bytes) | Rule 3, by reading the code at the pin | Rule 4 |
|---|---|---|---|---|
| Ingestion | `DecodeEventBatch` unmarshals each batch into `interface{}` (`msgpack.Unmarshal`, `msgpack_decoder.go`), then walks it. Token IDs become a `[]interface{}`, then a `[]uint32`, then bytes (`parseBlockStored`, `convertTokenIDs`) | 71.8 % / 69.3 % of decoding; 54.8 % / 58.1 % of the whole ingestion pass, where decoding is 74.2 % / 83.7 % | A generic decode where the event shapes are known (rule 3's own example). A typed decode would have to keep the map and array forms and SGLang's token pairs | `msgpack_decoder.go` unchanged on main since the pin (10 commits). No issue or pull request on decoding cost. Searched: `DecodeEventBatch`, `msgpack decode allocation`, `msgpack interface decode`, `KV event decode performance`. These searches missed the open #3766 (opened 2026-12-06), which changes `msgpack_decoder.go` for SGLang's token pairs and medium names, not for cost; a search for `msgpack` finds it. A typed decode would change the same code |
| Routing | `utils.GeneratePodKey` (`namespace + "/" + name`) is built again for every pod in every place that looks a pod up in one decision: `runningRequestsWithLocalFallback`, `RequestCounts`, the metric reads | 14.3 to 19.7 % / 20.3 to 24.7 % in five of the six routing cases; 3.8 % / 14.0 % in full prefix-cache at 64 pods | The key depends only on the pod, yet it is concatenated and allocated many times per pod per decision. Each key built in the cache's reads is followed by a `metaPods.Load` of the pod's record, which repeats with it | `pod.go`, `cache_impl.go` and `request_count.go` unchanged since the pin. #3623 (merged) moved pod-key formatting out of a lock in the PD router only. #3545 (closed, done) removed other per-request allocations on the candidate stage, not this one. RFC #3188 and #3620 are open in the same area. The search terms were not recorded |
| Routing, prefix-cache without KV-event sync | `PostRouteUpdate` matches the prompt again (`matchPrefix`, hashing included) after `ScoreAll` matched it for every pod, the target included | 21.7 % of the decision at 64 pods (`FleetRouting_Full`); 2.5 % at 4,096 on the same full path. On the candidate stage at 4,096 pods, `matchPrefix` under `PostRouteUpdate` takes 0.01 s of 5.47 s | Repeated work for the one pod already scored | `router.go` changed since the pin only in how the routing text is built (#3783). This said "nothing found on the repeated match", which missed #3343 (merged before the pin): it reuses the match within a decision on the candidate stage only, on purpose (`prefix_cache_readme.md` at the pin: "ordinary routing without the candidate stage does not retain a match snapshot"). So the repeat remains only on the full path: 64 pods or fewer by default, or the stage off. The search terms were not recorded |

- Absolute costs on this laptop:
  - decoding, 5,676 ns per batch;
  - the whole ingestion pass, 7,807 ns per batch;
  - one decision, 55 µs (least-request, 64 pods) to 5.4 ms (least-request, 4,096 pods, every pod scored) in the profiled runs. The fleet-size run, with ten rounds, gave 4,251.9 µs ± 1 % for that case, and 3,308.5 µs against the profiled 3,908 µs for prefix-cache at 4,096 pods. Why the profiled runs are 18 to 26 % slower was not looked into; absolute costs are taken from the fleet-size run.
- Saving: no change was written. Each saving is bounded by its share.

**Hot spots that do not qualify, or were not judged**

- `ProcessBlockStored` (upstream's benchmark): 64.7 % of its samples are allocation (`mallocgc`), because the benchmark's index grows without bound. This was put down to rule 2, benchmark scaffolding, which is not accurate: it is AIBrix's code under a workload of new prefixes only. 33.2 % is map growth (`hashGrow`); 26.0 % is `newobject`, among it the new per-prefix map and the `PodInfo`, which a gateway pays for every new block. Not judged; see the ingestion pass below.
- `sync.Map` loads and map access in the routing cases (`mapaccess2` up to 32 %): judged as the lookups each pod needs, rule 3 not shown. That does not hold for the cache's reads: each `GeneratePodKey` there is followed by a `metaPods.Load`, so those loads repeat per pod per decision as the keys do.
- The prefix-cache scorer alone (`PrefixCandidateScores`, 32 pods): map work in `matchPods` (without sync) and in the sync index's `MatchPrefix` (with it) takes most samples. `getPrefixHashes` takes 50.8 % of bytes without sync, and the sync index's `MatchPrefix` 74.5 % of bytes with it (its own allocations; 92.4 % with its callees). Not read far enough to judge rule 3.
- Not listed by the run, though they meet rule 1, and not judged:
  - `PrefixHashTable.AddPrefix` under `PostRouteUpdate`: 32.1 % of the full prefix-cache decision at 64 pods, 22.1 % on the candidate stage at 4,096;
  - in the ingestion pass, `HandleEvent` (23.3 % / 16.4 %) and the sync index's `ProcessBlockStored` (16.1 % / 12.9 %);
  - the load-balance router's reads in the least-request cases: `kvFreeFraction` 18.4 % at 64 pods and 23.5 % at 4,096, `capacities` 18.8 % at 4,096. The same reads take 11 to 27 % in other routing cases, and in bytes `ApplyLoadImbalanceGate` takes 10 to 37 % and `GetPodsReadySince` about 13 %. This list is not exhaustive.

**Failed attempts**

- The first capture failed at once: the start sentinel, 400 salted words, exceeded the engines' 2,048-token context. It was shortened to 25 words.
- The capture wrote `vllm-0.bin`: `Path.with_suffix` took `.34-cpu` of `vllm-0.34-cpu` for a suffix. The files were renamed to the names intended; their sha256 matches the one recorded. The script now appends the suffix.
- The profile run's final check stopped on local paths. All 22 profiles named the test binary under a per-user temporary directory, in their mappings; `meta.txt` named the batches file by its absolute path.
  - The mappings were rewritten to `<tmp>/…` with `harness/pprofscrub.py`, and `meta.txt`'s path was made relative.
  - `pprof -top` gives the same report before and after the rewrite, for every profile and sample type.
  - The runner now does both itself.

**Not covered**

- Lock contention and concurrency, the ZMQ receive, and the gateway's ext_proc and HTTP path.
- Batches of other engines or workloads: 17 batches of one CPU engine, one event each.
- How much a change would save: no change is written before an issue is accepted.

**Next**

- Choose which of the three to draft as an issue. Section 5.9, P5, prefers the ingestion path.

## 2026-12-08 — Routing cost against fleet size: upstream's in-process benchmarks at the pin

Item 6 of `docs/design.md` section 5.9, by the protocol of section 5.15 (F-A (a), F-B (b), F-C (a), amendment B1).

**Method**

- Command: `bench/run-fleet-bench.sh` at `fa18471`, 15:18Z to 15:39Z.
- What it ran:
  - AIBrix `1d3b1b00`, exported with `git archive`, with `bench/fleet-sizes.patch`. The patch changes only the size lists, to powers of two.
  - Three benchmarks:
    - `BenchmarkFleetRouting_Full`: 16 to 4,096 pods, least-request, load-balance and prefix-cache;
    - `BenchmarkCandidateSelection_ByK`, `e2e` at K=64 only: 128 to 4,096 pods, least-request and prefix-cache;
    - `BenchmarkPrefixCandidateScores`: 32 to 4,096 pods.
  - 10 rounds, each running all 87 cases once. 870 results, no failure.
- Toolchain: go1.22.6, linked by Apple's linker (`-ldflags=-linkmode=external`). `go1.22.6`'s own linker writes no `LC_UUID`, and dyld on macOS 27.2.1 refused those binaries (seen in a compile-only check before the run).
- `benchstat` at `golang.org/x/perf` `v0.0.0-20261117185222-4febdb082b2c`. It gives medians and 95 % confidence intervals, n = 10.
- Machine: Apple M4, 10 CPUs, 16 GiB, macOS 27.2.1, on AC power in every round.
  - The kind node container was stopped during the run and started again afterwards.
  - A web browser stayed open, against the protocol's "other applications closed". The load average before the rounds was 2.55 to 4.10 (1 minute).
  - `pmset` reported no thermal or performance warning in any round.
- No `AIBRIX_*` variable was set. The binaries logged `AIBRIX_ROUTING_CANDIDATE_K: 64, using default value` (`startup-log.txt`).
- Output, committed: `results/fleet-bench/`.
  - Inputs: `raw.txt`, `meta.txt`, `startup-log.txt`.
  - Statistics: `benchstat.txt`, `benchstat.csv`.
  - `table.md` and `fleet-routing.png`, made by `uv run python -m harness.fleetbench results/fleet-bench`.

**Results** (medians, µs per routing decision; the intervals are in `table.md`, all within ± 6 %)

| Ready pods | full, least-request | full, load-balance | full, prefix-cache | default (K=64), least-request | default (K=64), prefix-cache |
|---:|---:|---:|---:|---:|---:|
| 16 | 14.1 | 8.3 | 192.1 | 14.1 | 192.1 |
| 64 | 55.5 | 32.8 | 221.4 | 55.5 | 221.4 |
| 512 | 470.3 | 286.4 | 526.2 | 386.9 | 403.6 |
| 1,024 | 968.4 | 598.0 | 889.5 | 233.3 | 324.3 |
| 4,096 | 4,251.9 | 2,585.2 | 3,308.5 | 253.7 | 358.9 |

- *Scoring every pod.*
  - Least-request and load-balance grow in proportion to the pods: each doubling multiplies the time by 1.91 to 2.12. Allocations grow the same way, to 36,934 and 26,079 per decision at 4,096 pods.
  - Prefix-cache starts at about 190 µs and is nearly flat up to 64 pods (1.15× at 64). Above that it grows with the pods: 17.2× at 4,096 against 16.
- *The default path.* The gateway scores every pod up to 64 and runs the candidate stage at K=64 above (`candidates.go:204`).
  - The cost rises up to 512 pods: 386.9 µs for least-request, 0.82× of scoring every pod.
  - It falls at 1,024 pods and is nearly flat after: 233 to 254 µs for least-request, 324 to 359 µs for prefix-cache, and about 2,200 or 2,000 allocations. At 4,096 pods that is 16.8× (least-request) and 9.2× (prefix-cache) below scoring every pod.
  - By reading `candidates.go` at the pin: up to 512 pods the stage estimates the whole fleet, because `candidateScout` returns it when `2 * 4K >= N` (`candidateScoutFactor = 4`). Above that it estimates a sample of 4K pods plus the prefix holders. That matches the step between 512 and 1,024. It was not traced further.
- *The prefix-cache scorer alone.*
  - With KV-event sync on, 47.9 to 151.9 µs per call, from 32 to 4,096 pods. With it off, 193.8 to 300.9 µs.
  - `estimate` and `full-score` cost the same within 1 % at each size and sync setting. `estimate-and-score` adds about 3 µs.
  - Why the sync index is about 150 µs cheaper at small N was not looked into.
- *Against upstream's own numbers.* These were taken as a sanity check, not a result (`candidatesim/RESULTS.md`: `darwin/arm64`, median of 3, `-benchtime=500ms`, toolchain not stated).
  - Upstream: full least-request 231.7 µs at 300 pods and 1,704.9 µs at 2,000. Here: 227.8 µs at 256 and 2,009.0 µs at 2,048.
  - Upstream: `e2e` K=64 179.0 µs at 2,000. Here: 239.6 µs at 2,048.
  - The shape agrees, the full path's growth with N and the stage's flat cost above 512. The absolute values differ by up to about 1.35×, with different sizes, toolchain and settings.

**Not covered**

- A running gateway: ext_proc, the HTTP and gRPC hops, Redis and the tokenizer service are not in these numbers.
- KV-event sync in the end-to-end cases. `FleetRouting_Full` and `ByK` ran prefix-cache without it: the router turns it on only from `AIBRIX_PREFIX_CACHE_KV_EVENT_SYNC_ENABLED`, which the runner leaves unset. Only `PrefixCandidateScores` ran the sync index, the configuration this project studies.
- Load-balance's default path above 64 pods: `ByK` has no load-balance case.
- Whether prefix-cache at 2,048 and 4,096 pods in `FleetRouting_Full` was timed before its table reached a steady size (section 5.15, not checked).
- The effect of external linking on the timings, and of the open browser. The intervals are within ± 6 %.
- Other machines.

**Failed attempts**

- The first compile check with `go1.22.6`'s own linker produced binaries that dyld refused (`missing LC_UUID load command`). Fixed by external linking (amendment B1).
- The first patch was made with `diff -ru` and a `sed` that broke its file names on macOS. It was made again with `git diff --no-index` and checked with `patch --dry-run`.
- The first run script carried a wrong full hash of the pin. Its own check, `rev-parse` against the hash, would have stopped it; the hash was corrected before any run.

**Next**

- Item 9 of section 5.9: the two profiles. Their protocol comes first.

## 2026-12-08 — The half-open subscription arises from a network partition

The reproduction of the entry below made the half-open state with a `REJECT` rule. This entry makes it with a network partition that outlasts the engine's TCP retransmission timeout while the engine publishes (`docs/design.md`, section 5.14).

**What was read first** (Linux `v7.0` source; the node runs `7.0.14-linuxkit`)

- An established connection whose retransmissions stay unacknowledged is closed when `retransmits_timed_out` says so (`tcp_write_timeout`, `net/ipv4/tcp_timer.c`).
  - The limit is `tcp_retries2`. `tcp_model_timeout` turns it into a time: retransmissions from an initial RTO of 200 ms, doubling up to the maximum RTO (`tcp_rto_max_ms`, 120 s by default; its value in A's namespace was not recorded).
  - The default, 15, gives 924.6 s, which `Documentation/networking/ip-sysctl.rst` calls a lower bound for the effective timeout.
- On the timeout, `tcp_write_err` calls `tcp_done_with_error` (`net/ipv4/tcp_input.c`). That purges the write queue and closes the socket; it sends nothing to the peer.
- `tcp_retries2` is in `ipv4_net_table` (`net/ipv4/sysctl_net_ipv4.c`), so it is set per network namespace. The node and engine pod A had 15; the other engine pod's value was not read.

**Method**

- Script: `repro/halfopen-subscriber/repro.sh` at `baaa57c`, new modes `partition` and `partition-control`.
- Step 2 of the existing script is replaced by these steps:
  1. In engine pod A's network namespace: `INPUT -s <gateway> -j DROP` and `OUTPUT -d <gateway> -j DROP`. That cuts all traffic between the gateway pod and A, both ways.
  2. Prompt 2 goes straight to A's engine (through `kubectl exec`, which the rules do not touch), so A publishes its events while the partition holds.
  3. After 60 s (the lifts came 60 to 62 s in), both rules come out. The script then waits up to 90 s for the gateway to process a batch from A.
  4. Steps 3 and 4 run as before.
- The two modes differ only in A's `tcp_retries2`:
  - `partition`: 5 while the partition holds, then set back to 15;
  - `partition-control`: left at 15.
- A seventh run, `partition` with `RETRIES2=15 HOLD_S=until-closed`, used the default value and held the partition until A's end of the connection closed.
- New checks stop a run as inconclusive if:
  - rules are left in A's namespace, or A's `tcp_retries2` differs from the node's;
  - the gateway logged no processed batch from A in step 1;
  - A's engine container restarts during the run.
  - In `partition`, A's end still has the connection at the lift. In `partition-control`, A's end has lost it, or no batch from A is processed in the 90 s.
- In `partition`, a gateway end that changed from step 0, or a `Missed`, replay or reconnect line for A, makes the result `mixed` instead of "no events received".
- Setup as in the entry below: kind, one node running Kubernetes `v1.32.0` in Docker Desktop's VM. No GPU.
  - Engines: `cluster/vllm/vllm.yaml`, vLLM 0.34.0 CPU, SmolLM2-135M-Instruct, two replicas.
  - Gateway: AIBrix `1d3b1b00` (image ID `1e0e4450bb2a`), on `cluster/aibrix-kvsync-blend-v5`.
  - The gateway was restarted before each run, and put back on `cluster/aibrix-kvsync` afterwards.
- Commands: `KCTX=kind-aibrix-rf MODE=<partition|partition-control> repro/halfopen-subscriber/repro.sh`, 3 of each, alternating, 13:42Z to 14:13Z. Then `KCTX=kind-aibrix-rf MODE=partition RETRIES2=15 HOLD_S=until-closed repro/halfopen-subscriber/repro.sh`, 14:13Z to 14:33Z.
- Output: `runs/20261208T1342*` to `T1413*`, `-repro-halfopen-<partition|partition-control|partition-default>.txt` (not committed).
- Smoke runs, one of each mode at 13:24Z and 13:30Z, came out the same way. They are not counted.
- In every run: 0 gateway and 0 engine restarts; A's `tcp_retries2` was 15 afterwards and no rules were left.

| Mode | Runs | A's end at the lift | The gateway's end | Batches from A processed after the partition began | Steps 3 and 4: A's score | Result |
|---|---|---|---|---|---|---|
| partition (`tcp_retries2` 5, 60 s) | 3 | gone in 3 of 3 | unchanged from step 0 (same local port) to the end, 3 of 3 | 0 in 3 of 3 | 0 and 0 in 3 of 3 | no events received, 3 of 3 |
| partition-control (15, 60 s) | 3 | open in 3 of 3 | unchanged, 3 of 3 | 3 in 3 of 3; the first within 51, 51 and 56 s of the lift | 100 and 100 in 3 of 3 | events received, 3 of 3 |
| partition, default (15, until A's end closed) | 1 | gone by 954 s | unchanged | 0 | 0 and 0 | no events received |

- In every run A's engine held prompts 3 and 4: 896 cached tokens on the second direct request.
- *Routing.* With A scored 0, requests in steps 3 and 4 went to the other pod and reused nothing (`cached_tokens` 0) in 4 of 6 for the three runs at 5 (the other 2, both in the 13:52Z run, went to A) and in 2 of 2 for the run at the default.
- No run logged a `Missed`, replay or reconnect line for A.

**Timing against the source**

- *partition-control.* With the RTO at its minimum, the retransmission after the lift is due 102.2 s after the first unacknowledged send. Prompt 2's direct requests had finished 8, 2 and 2 s into the partition and the lifts came at 61, 60 and 60 s, so it was due at the latest 49.2, 44.2 and 44.2 s after the lift. The first batch was seen within 51, 51 and 56 s; the script polls every 5 s, so these are upper bounds. They count from the start of the wait, which begins about 1 s after the lift: the script first deletes and lists the rules and restores `tcp_retries2`. In the third control (the 14:08Z run) it was seen between about 50 and 56 s, later than the 44.2 s the minimum RTO allows. That delay goes the same way as the default run's below.
- *partition at the default.* The script polls A's end about every 5 s; it was still open at the poll before 954 s and gone at 954 s.
  - That is above the 924.6 s lower bound, by about 24 to 29 s. With every RTO at its minimum, the expiry at 924.6 s after the first unacknowledged send would close the connection; prompt 2 had finished 1 s into the partition, so that explains at most about 1 s.
  - The rest of the gap was not traced. A base RTO somewhat above its 200 ms minimum is a candidate; it was not measured.
- *partition at 5.* Only "closed before the lift at 60 to 62 s" was recorded, not the moment; by the source it is no earlier than 12.6 s after the first unacknowledged send.

**What this shows**

- A partition between the gateway and an engine that outlasts the engine's TCP retransmission timeout, while the engine publishes, leaves the same half-open subscription as the `REJECT` rule. At the default `tcp_retries2` that took a partition of about 16 minutes.
- The same partition with the engine still retransmitting at the lift recovers by itself.
- No rule resets or closes the connection. That the engine's own TCP closed its end on the retransmission timeout is inferred from the timing and from the contrast between 5 and 15; the kernel's counter of such aborts (`TcpExtTCPAbortOnTimeout`, incremented by `tcp_write_err`) was not read.

**Not covered**

- Partitions between nodes: the kind cluster has one node, so the partition is between two pods' namespaces on it.
- How often partitions of this length happen in real clusters.
- One run at the default `tcp_retries2`, not three.
- Whether ZMQ heartbeats on the gateway's SUB socket would detect it. Not tried.

**Next**

- Filing waits until the open candidates are looked at together. If filed, the issue would give the partition as the trigger and the `REJECT` rule as the minimal reproduction.
- Meanwhile the remaining items of section 5.9 go on.

## 2026-12-08 — The half-open subscription: minimal reproduction and duplicate search

The `halfopen` finding of the lost-event runs (entry below), taken through section 5.3's step: a minimal reproduction with one control, and a duplicate search.

**Reproduction**

- Script: `repro/halfopen-subscriber/repro.sh`, with `MODE=halfopen` or `MODE=control`. One iptables rule goes into engine pod A's network namespace, entered with `nsenter` from the kind node, and matches only the gateway pod's IP:
  - `halfopen`: `OUTPUT -p tcp -d <gateway> --sport 5557 -j REJECT --reject-with tcp-reset`;
  - `control`: `INPUT -p tcp -s <gateway> --dport 5557 -j REJECT --reject-with tcp-reset`.
- Steps, each with a new prompt:
  1. Straight to A's engine twice, then through the gateway: A must score 100.
  2. The rule goes in. The prompt goes straight to A, and the rule comes out.
  3. Straight to A twice, then through the gateway.
  4. 120 s later, the same as step 3.
- What the script prints:
  - the second direct request's `cached_tokens`, which shows that A's engine holds the prompt;
  - A's prefix-cache raw score in the router's record, the route, and `cached_tokens`;
  - the gateway's TCP connections to A's 5557 as each end sees them (`ss` in each pod's namespace);
  - the gateway's lines about A's stream;
  - the number of batches from A that the gateway logged as processed after the rule went in.
- It stops as inconclusive if:
  - A does not score 100 in step 1;
  - a half-open subscription is already there at the start;
  - the gateway's container restarts during the run;
  - A's engine does not hold prompts 3 and 4.
- Setup:
  - kind, one node running Kubernetes `v1.32.0` in Docker Desktop's VM. No GPU.
  - The engines of `cluster/vllm/vllm.yaml`: vLLM 0.34.0 CPU, SmolLM2-135M-Instruct, two replicas.
  - The gateway at AIBrix `1d3b1b00` (image ID `1e0e4450bb2a`), one replica, with `cluster/aibrix-kvsync-blend-v5` (`-vmodule=router=4,zmq_client=5`).
  - Before every run the gateway was restarted (`kubectl -n aibrix-system rollout restart deployment/aibrix-gateway-plugins`, then its rollout, then 20 s), so that each run starts with new subscriptions. The script's header says this is needed.
  - After the runs the gateway was put back on `cluster/aibrix-kvsync`.
- Command: `KCTX=kind-aibrix-rf MODE=<halfopen|control> repro/halfopen-subscriber/repro.sh`, three runs of each mode, alternating, 05:18Z to 05:37Z. Output in `runs/20261208T0518*` to `T0534*`, `-repro-halfopen-subscriber-<mode>.txt` (not committed). The gateway container restarted 0 times in every run.

| Mode | Runs | Step 1: A's score | Steps 3 and 4: A's score | A's engine on the second direct request | Batches from A processed after the rule | The gateway's end of the connection after the rule | A's end |
|---|---|---|---|---|---|---|---|
| halfopen | 3 | 100 | 0 and 0 in 3 of 3 | 896 cached tokens for prompts 3 and 4 in every run | 0 in 3 of 3 | the connection from before the rule, same local port, at every later reading | none |
| control | 3 | 100 | 100 and 100 in 3 of 3 | 896 in every run | 3 in 3 of 3 (prompts 2, 3 and 4) | none while the rule held; a new connection on a new port after it | the new connection |

- *halfopen.* The gateway scored A 0 for prompts its engine held.
  - 3 of the 6 requests went to the other pod and reused nothing (`cached_tokens` 0).
  - The gateway logged no `Missed`, replay or reconnect line for A.
- *control.*
  - The gateway processed prompt 2's batch, the only one sent while the rule held, before the reset closed its connection. So no batch was missing and no `Missed` line followed. The same race went the same way in the lost-event runs.
  - While the rule held, A's end kept its old connection, retransmitting, so A's end was itself half-open then. The rule's removal ends that.
- *Persistence.* In an earlier set of runs, before the gateway was restarted between runs, one half-open subscription stayed dead across the following runs:
  - the rule went in at 04:44:19Z;
  - A scored 0 in the first step of the runs at 04:46:45Z, 04:46:54Z and 04:47:02Z, on the same gateway pod and the same local port (58896);
  - so it lasted at least 2 min 43 s, until the gateway pod was replaced.

**Earlier runs** (an earlier version of the script, without the second direct request, the processed count, or the start and restart checks)

- 04:48Z to 05:07Z, the same alternation with a gateway restart before each run.
- 3 of 3 `halfopen` runs: A scored 0 in steps 3 and 4. 3 of 3 controls: 100.
- Output in `runs/20261208T0448*` to `T0504*`.

**Why, by reading**

- *AIBrix `1d3b1b00`* (`pkg/cache/kvcache/zmq_client.go`, `types.go`):
  - The SUB socket sets IPv6 and its subscription only. It sets no `ZMQ_HEARTBEAT_*`, no `ZMQ_TCP_KEEPALIVE` and no reconnect options.
  - The client recreates its sockets only when polling or receiving fails.
  - Upstream main, read through the GitHub API on 2026-12-08, has no heartbeat or keepalive in either file. The last change to `zmq_client.go` is #3385 (2026-11-16), which reopens a lost replay socket; nothing does the same for the SUB socket.
- *vLLM 0.34.0* (`vllm/distributed/kv_events.py`): the publisher sets the high-water marks, and IPv6 for an IPv6 endpoint.
- *libzmq* (`zmq_setsockopt`, libzmq.readthedocs.io, the "latest" manual, read on 2026-12-08):
  - `ZMQ_HEARTBEAT_IVL` defaults to 0: no heartbeats are sent.
  - With it set, `ZMQ_HEARTBEAT_TIMEOUT` times the connection out when no traffic follows a PING. The options `ZMQ_DISCONNECT_MSG` and `ZMQ_HICCUP_MSG` describe a heartbeat-detected drop as a disconnect.
  - `ZMQ_TCP_KEEPALIVE` defaults to -1, which leaves the OS default. By general knowledge, not checked here, that is off on Linux unless a program turns it on.
- So nothing on either side sends on the subscription when no events flow towards the gateway, and the gateway has no way to learn that its peer's end is gone.

**Duplicate search** (2026-12-08, `gh search` on open and closed issues and pull requests)

- *`vllm-project/aibrix`.* Terms: `heartbeat`, `keepalive`, `half-open`, `ZMQ_HEARTBEAT`, `zmq reconnect`, `KV event subscriber`, `kv event connection`, `stale subscription`, `dead connection`, `SetTcpKeepalive`, `kv events lost`, `zmq subscriber`, `zmq`, `kv event`, `KV-event sync`, `kvevent`, `subscriber`, `reconnect`.
  - No issue or pull request about a dead or half-open subscription, or about heartbeats or keepalive on the KV-event sockets.
  - Closest:
    - #3363 (closed): blocking on the replay, and a lost replay socket;
    - #3385 (merged): reopening a lost replay socket;
    - #3140, #3203, #2906 (closed): replay and gaps;
    - #3728 (closed): this project's restart issue;
    - #3772 (open): data-parallel ranks.
  - None covers a subscription that stops receiving without an error.
- *`vllm-project/vllm`.* Terms: `kv events heartbeat`, `ZmqEventPublisher heartbeat`, `kv_events keepalive`, `kv events zmq reconnect`, `KVEventsConfig heartbeat`, `kv event publisher subscriber dead`, `heartbeat zmq`, and, as a check that the search returns results, `kv events zmq` and `ZmqEventPublisher`.
  - No item about heartbeats or keepalive on the KV-event publisher.
  - Related, not duplicates: #63570 (snapshot handshake for cold-start recovery), #59797 (delivery counters), #62391 and #52857 (socket shutdown).

**Failed attempts**

- The first runs compared A's score as the string `100`. The gateway logs `100.00`, so two runs stopped at step 1 as inconclusive and a third was stopped during it. The script now compares numbers.
- The second runs reused the gateway's subscriptions across runs. The first half-open run's dead subscription made the following runs fail step 1 (the persistence above). The gateway is now restarted before each run, and the script stops if it finds a half-open subscription at the start.
- The script's comment first expected `Missed` and `Replayed` in the control. The runs showed why there are none (above), and the comment now says so.
- The gateway pod that `cluster/aibrix-kvsync` brought back at 05:07Z restarted 4 times at its start (`failed to listen: listen tcp :50052: bind: address already in use`), then ran. That was outside the counted runs, which check the gateway's restart count. Its cause was not looked into.

**Not covered**

- How a half-open subscription arises in a real cluster. Candidates are a network partition that outlasts the engine's TCP retransmissions while it publishes, or a reset lost on the way. Neither was tried.
- How long it lasts beyond 2 min 43 s with one gateway pod.
- Whether ZMQ heartbeats on the gateway's SUB socket would detect it. That is the direction a fix would take, by reading. Not tried.

**Next**

- Decide whether to file, and in what form. The issue would state that the half-open state was constructed, and say what is known about how it arises.

## 2026-12-08 — Lost events: blackouts are repaired once noticed; a half-open subscription is never noticed

The runs of `docs/design.md`, section 5.13 (item 5 of section 5.9), with amendments A1 to A4.

**Setup**

- Engines: `cluster/vllm-evict` (from its manifests: vLLM 0.34.0 CPU, `vllm/vllm-openai-cpu:v0.34.0-arm64`, SmolLM2-135M-Instruct, 64 KV blocks of 128 tokens, development mode), two replicas, recreated for every run.
- Gateway: AIBrix `1d3b1b00` (local `:nightly`, the pinned build), `cluster/aibrix-kvsync-blend-v5`.
- Cluster: kind, one node running Kubernetes `v1.32.0`, Docker Desktop VM, node kernel `7.0.14-linuxkit`. No GPU.
- Harness commit `4e7a0e8`, unchanged during the runs.
- Blackouts: `iptables` (v1.8.9, nf_tables) rules in the victim engine pod's network namespace, entered with `nsenter` from the kind node (`harness/blackout.py`). They match only the gateway pod's IP.
- Commands:
  - smoke: `uv run python -m harness.lost <scenario> --seed 0 --out runs/lost-smoke`, one run per scenario, 03:28Z to 03:39Z;
  - runs: the same with seeds 0, 1 and 2 and `--out runs/lost`, 03:54Z to 04:27Z.
  - Before each session `cluster/vllm-evict` and `cluster/aibrix-kvsync-blend-v5` were applied; after it `cluster/vllm/vllm.yaml` and `cluster/aibrix-kvsync`.
- Output in `runs/lost-smoke/` and `runs/lost/`, not committed.

**Results**

All twelve runs were valid; no spare seed was used. Table from `uv run python -m harness.lost table runs/lost/*.jsonl`:

| file | kind | seed | valid | victim prefixes | fills (stop) | batches during (with removal) | first delivered | lost | replayed | types 1-2 | view, victim pod | view, control pod | mis-routes | routed with batches lost so far | routed with a gap open | reveal received | victim groups | gateway lines | connection during/after | problems |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 20261208T035418Z-blackout-idle.jsonl | blackout-idle | 0 | True | 4 | 22 (True) | 22 (4) | True | [] | [5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25] | {'match': 8} | {'match': 8} | {'match': 8} | 0 | 2 | 0 | {} | {'all:match': 1, 'none:match': 3} | {'replayed': 2, 'missed': 1} | none / ESTAB |  |
| 20261208T035654Z-blackout-idle.jsonl | blackout-idle | 1 | True | 6 | 16 (True) | 16 (4) | True | [] | [7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21] | {'over': 1, 'match': 7} | {'over': 1, 'match': 7} | {'match': 8} | 0 | 1 | 0 | {} | {'none:over': 1, 'all:match': 3, 'none:match': 1, 'some:match': 1} | {'replayed': 2, 'missed': 1} | none / ESTAB |  |
| 20261208T035921Z-blackout-idle.jsonl | blackout-idle | 2 | True | 4 | 23 (True) | 23 (4) | True | [] | [5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26] | {'match': 7, 'over': 1} | {'match': 7, 'over': 1} | {'match': 8} | 0 | 5 | 0 | {} | {'all:match': 1, 'none:over': 1, 'none:match': 1, 'some:match': 1} | {'replayed': 2, 'missed': 1} | none / ESTAB |  |
| 20261208T040201Z-blackout-reveal.jsonl | blackout-reveal | 0 | True | 5 | 20 (True) | 20 (4) | True | [] | [6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24] | {'match': 8} | {'match': 8} | {'match': 8} | 0 | 0 | 0 | {'25': 'live'} | {'all:match': 2, 'none:match': 2, 'some:match': 1} | {'replayed': 2, 'missed': 1} | none / ESTAB |  |
| 20261208T040426Z-blackout-reveal.jsonl | blackout-reveal | 1 | True | 5 | 19 (True) | 19 (4) | True | [] | [6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23] | {'match': 8} | {'match': 8} | {'match': 8} | 0 | 0 | 0 | {'24': 'live'} | {'all:match': 2, 'none:match': 3} | {'replayed': 2, 'missed': 1} | none / ESTAB |  |
| 20261208T040653Z-blackout-reveal.jsonl | blackout-reveal | 2 | True | 4 | 23 (True) | 23 (5) | True | [] | [5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26] | {'match': 8} | {'match': 8} | {'match': 8} | 0 | 0 | 0 | {'27': 'live'} | {'some:match': 2, 'none:match': 2} | {'replayed': 2, 'missed': 1} | none / ESTAB |  |
| 20261208T040925Z-blackout-noreplay.jsonl | blackout-noreplay | 0 | True | 5 | 20 (True) | 20 (4) | True | [6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24] | [] | {'match': 7, 'under': 1} | {'under': 3, 'match': 5} | {'match': 8} | 2 | 8 | 0 | {'25': 'live'} | {'all:match': 2, 'none:match': 2, 'some:under': 1} | {'replayed': 1, 'missed': 1, 'replay_failed': 1, 'gap_unreplayable': 1} | none / ESTAB |  |
| 20261208T041230Z-blackout-noreplay.jsonl | blackout-noreplay | 1 | True | 5 | 19 (True) | 19 (4) | True | [6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23] | [] | {'match': 6, 'under': 2} | {'match': 4, 'under': 4} | {'match': 8} | 2 | 8 | 0 | {'24': 'live'} | {'all:match': 2, 'some:under': 1, 'none:match': 1, 'all:under': 1} | {'replayed': 1, 'missed': 1, 'replay_failed': 1, 'gap_unreplayable': 1} | none / ESTAB |  |
| 20261208T041506Z-blackout-noreplay.jsonl | blackout-noreplay | 2 | True | 7 | 14 (True) | 14 (5) | True | [8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20] | [] | {'match': 5, 'under': 3} | {'match': 2, 'under': 6} | {'match': 8} | 3 | 8 | 0 | {'21': 'live'} | {'some:under': 1, 'all:under': 2, 'none:match': 1, 'some:match': 1, 'all:match': 2} | {'replayed': 1, 'missed': 1, 'replay_failed': 1, 'gap_unreplayable': 1} | none / ESTAB |  |
| 20261208T041737Z-halfopen.jsonl | halfopen | 0 | True | 4 | 22 (True) | 22 (4) | False | [4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29] | [] | {'match': 6, 'over': 2} | {'match': 6, 'over': 2} | {'match': 8} | 0 | 8 | 0 | {'26': 'lost'} | {'all:match': 2, 'none:over': 2} | {'replayed': 1} | ESTAB / ESTAB |  |
| 20261208T042030Z-halfopen.jsonl | halfopen | 1 | True | 5 | 19 (True) | 19 (4) | False | [5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29] | [] | {'over': 5, 'match': 3} | {'over': 5, 'match': 3} | {'match': 8} | 0 | 8 | 0 | {'24': 'lost'} | {'none:over': 2, 'some:over': 3} | {'replayed': 1} | ESTAB / ESTAB |  |
| 20261208T042322Z-halfopen.jsonl | halfopen | 2 | True | 6 | 17 (True) | 17 (5) | False | [6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28] | [] | {'match': 3, 'over': 5} | {'match': 3, 'over': 5} | {'match': 8} | 0 | 8 | 0 | {'23': 'lost'} | {'all:match': 1, 'none:over': 4, 'some:over': 1} | {'replayed': 1} | ESTAB / ESTAB |  |

- *The mechanism, in every run.*
  - The subscriber, through its port-forward, received every batch of both engines, so `H` stayed the engine's own record in all twelve runs.
  - *Reset scenarios* (nine runs):
    - During the blackout the gateway's side had no connection to the victim's 5557, while the engine's side kept the old one.
    - After the lift the gateway connected again within 0.04 to 0.62 s, on a new local port. These count from after the rule's deletion and the listing that follows it.
    - The first batch of the blackout reached the gateway in all nine runs. The race of section 5.13, step 3, went the same way each time.
    - The batches after it, 13 to 22 per run, did not reach it live.
  - *`halfopen`* (three runs):
    - The engine's side had no connection to the gateway from the blackout on.
    - The gateway's side kept the connection it had before the blackout, on the same local port, at its last reading, 30 s after the lift. The gateway logged no reconnect to the end of the run.
    - No batch of the victim reached the gateway after the blackout began, the first one included: 23 to 26 per run.
- *`blackout-idle`.*
  - The gateway did not notice the loss until a probe routed to the victim made it publish a batch. Then it logged `Missed`, replayed the gap from the engine's buffer, and later probes matched.
  - Over-estimates: 0, 1 and 1 per run. Each was on a prefix the fill had evicted, routed to the victim before the repair.
  - A probe routed to the victim does not always publish: a prompt whose new tokens fit in its last, partial block stores no block. In seed 2 one such probe went to the victim without revealing the gap, and the next probe routed there was the over-estimate.
- *`blackout-reveal`.* The reveal reached the gateway live in all three runs. The gap was replayed before the probes, and 24 of 24 probes matched.
- *`blackout-noreplay`.*
  - The replay timed out (`Replay from seq … failed`), and the gateway logged `Sequence gap … could not be replayed` and cleared the victim's view.
  - The probes:
    - type 1 and 2: under-estimates 1, 2 and 3 per run, and no over-estimate;
    - view under-estimates on the victim: 3, 4 and 6;
    - mis-routes (type 3): 2, 2 and 3. The cleared view sent prefixes the victim held to the other pod.
- *`halfopen`.*
  - The gateway never noticed the loss: no `Missed` line, no reconnect, and no replay other than the one when it subscribed (`Replayed 0 event batches from seq 0`, which the table's `replayed` count includes).
  - Over-estimates: 2, 5 and 5 of 8 probes, 12 of 24. Every one was on the victim, for a prefix it no longer held in full when probed. (Corrected: this said that the fill had evicted every one of them.)
    - 6 of the 12 had lost blocks to the fill by the lift.
    - The other 6 (seed 1: probes 37, 40 and 42; seed 2: probes 39, 40 and 41) were still held in full at the lift. Earlier probes of the same run evicted them: each was itself an over-estimate, routed to the victim on the stale view, and made it compute and store its own prefix. Those removals did not reach the gateway either.
    - So a half-open subscription feeds itself: each stale route can evict another prefix that the gateway still counts on the victim. Found by rebuilding the victim's record (`harness/kvevents.py`) from the subscriber's batches up to the lift, and matching each later removal to the request before it.
  - Probes routed to the victim did not end it, because their batches did not reach the gateway either.
  - Over-estimates were still seen 49, 56 and 55 s after the lift: the last over-estimate of each run. Seeds 1 and 2 ended there; in seed 0 three probes followed, all matches.
  - The protocol also expected under-estimates on prefixes stored on the victim after the blackout. None could show, because each prefix is probed only once.
  - How long it would last beyond that was not measured. By reading, until the pod is unsubscribed or its entries expire (section 5.13).
- *The other pod* matched in every probe of every run (`view, control pod`).

**Found**

- *Loss with a later batch.* A blackout that the gateway's connection notices (a reset) is repaired once the victim publishes again. Until then, the gateway routes on the old view: one over-estimate in two of three idle runs, none once the gap is revealed.
- *Loss with no replay.* If the replay fails, the gateway clears the view. That gives under-estimates and mis-routes, and no over-estimate.
- *A half-open subscription.* A connection that ends at the engine's side without the gateway being told is never noticed. The gateway receives nothing more from that engine, and its view of the engine stays as it was, over-estimates included.
  - By reading (section 5.13), neither the gateway nor vLLM sets ZMQ heartbeats or TCP keepalive.
  - The half-open state was constructed by an `iptables` rule. Whether and how often it arises in real clusters was not studied.
  - This is a lead for an issue. Section 5.3's step comes first: a minimal reproduction with a control, and a duplicate search.

**Smoke runs** (not results)

- Four runs, all valid, the same pattern as the runs.
- They found nothing to change in the code.
- Before them, these code fixes were made, in commit `66fcd14`:
  - the gateway's IPv4-mapped addresses were not parsed, which would have made every run invalid;
  - open gaps were not reported apart from lost batches;
  - only one end of the connection was recorded;
  - nothing checked that the reveal reached the gateway;
  - the `crictl` name filter was not anchored;
  - two loss lines that section 5.13 did not list were allowed.
- Amendments A1, A3 and A4 of section 5.13 follow from the fixes. A2, the wait after the reveal, follows from the 5 s replay timeout.

**After the run**

- The engines are back on `cluster/vllm/vllm.yaml` (no block override, no development mode) and the gateway on `cluster/aibrix-kvsync`.
- Every rule was removed. Each run's validity requires that the victim's namespace list no rule afterwards.

**Not covered** (section 5.13)

- Blackouts during concurrent requests.
- Losses of single batches.
- Duplicated or reordered batches.
- A blackout on the replay socket alone.
- How often half-open connections happen.
- GPU engines: a short Modal session (section 5.12, V-A (a)).
- How long the half-open view lasts beyond a run.

**Next**

- The half-open lead, through section 5.3: a minimal reproduction with a control, and a duplicate search.
- The same scenarios on GPU engines.
- Items 6, 7 and 9 of section 5.9.

## 2026-12-08 — Validation on GPU engines: the laptop's results hold on two L4s

The validation of `docs/design.md`, section 5.12 (item 8 of section 5.9, taken before item 5).

**Setup**

- Two vLLM 0.34.0 engines (`vllm/vllm-openai:v0.34.0`, pinned by digest `sha256:20fdb089…`), each on one NVIDIA L4 (driver 620.70.06, 23,034 MiB) in its own Modal container.
- Model `HuggingFaceTB/SmolLM2-135M-Instruct` at revision `12fd25f7…`, maximum model length 2048. Arguments as in the spike (`--kv-events-config`, `--enable-prompt-tokens-details`), plus `--num-gpu-blocks-override=128` and `--enable-per-request-metrics`; nothing else was set, so block size and scheduling are vLLM's GPU defaults. `vllm:cache_config_info` gave 128 blocks of 64 tokens (8,192 tokens) on both engines.
- vLLM listened on 127.0.0.1:8001 in development mode. An allow-list proxy (`harness/allowproxy.py`) served port 8000 behind the public tunnel.
  - It refused no request in any run.
  - It could not reach vLLM 153 times on `e0` and 162 times on `e1` in the runs session, and 52 and 67 times in the smoke session (`ConnectionRefusedError`, one `ConnectionResetError`; the session files). By their number, these are probably the health polls while vLLM restarted after each `kill`. Not checked against times.
- Cluster: stand-in pods (`alpine/socat:1.8.0.3`) as in the spike, with a new pod name for every run. Gateway at the pin `1d3b1b00` (local `:nightly`, the pinned build), `cluster/aibrix-kvsync-blend-v5`. The local CPU engines were scaled to 0 during the session.
- Harness commit `ed13139`, unchanged during the runs (`harness.changed` false in every run file).
- Commands:
  - `uv run python -m harness.modal_validate smoke --out runs/gpu-smoke`, 01:59Z to 02:11Z;
  - `uv run python -m harness.modal_validate runs --out runs/gpu-validate`, 02:17Z to 02:49Z.
- Output in `runs/gpu-smoke/` and `runs/gpu-validate/`, not committed.

**Results**

All nine runs were valid, so no spare seed was used. The table compares them with the laptop's runs:

- `restart`: arm `H` of section 5.7, V1, at `c0aa8a82`.
- `evict` and `evict-reset`: the runs of 2026-12-07 at the pin.

It was produced by `uv run python -m harness.modal_validate table --laptop <those files> --gpu runs/gpu-validate/*.jsonl`. A GPU run is valid only if both its verification row and its `modal_check` row pass.

| setup | scenario | seed | valid | outcome | file | problems |
|---|---|---|---|---|---|---|
| laptop CPU | evict | 0 | True | {"lag": 0, "misroute": 0, "types": {"match": 8}, "unclassified": {}, "view_control": {"match": 8}, "view_victim": {"match": 8}} | 20261207T214922Z-evict.jsonl | - |
| laptop CPU | evict | 1 | True | {"lag": 0, "misroute": 0, "types": {"match": 8}, "unclassified": {}, "view_control": {"match": 8}, "view_victim": {"match": 8}} | 20261207T215131Z-evict.jsonl | - |
| laptop CPU | evict | 2 | True | {"lag": 0, "misroute": 0, "types": {"match": 8}, "unclassified": {}, "view_control": {"match": 8}, "view_victim": {"match": 8}} | 20261207T215347Z-evict.jsonl | - |
| laptop CPU | evict-reset | 0 | True | {"all_blocks_cleared_seqs": [5], "first_probe_kind": "over", "first_probe_to_victim": 17, "lag": 0, "misroute": 0, "types": {"match": 7, "over": 1}, "unclassified": {}, "view_control": {"match": 8}, "view_victim": {"match": 7, "over": 1}} | 20261207T215616Z-evict-reset.jsonl | - |
| laptop CPU | evict-reset | 1 | True | {"all_blocks_cleared_seqs": [4], "first_probe_kind": "over", "first_probe_to_victim": 16, "lag": 0, "misroute": 0, "types": {"match": 7, "over": 1}, "unclassified": {}, "view_control": {"match": 8}, "view_victim": {"match": 7, "over": 1}} | 20261207T215817Z-evict-reset.jsonl | - |
| laptop CPU | evict-reset | 2 | True | {"all_blocks_cleared_seqs": [5], "first_probe_kind": "over", "first_probe_to_victim": 16, "lag": 0, "misroute": 0, "types": {"match": 7, "over": 1}, "unclassified": {}, "view_control": {"match": 8}, "view_victim": {"match": 7, "over": 1}} | 20261207T220004Z-evict-reset.jsonl | - |
| laptop CPU | restart | 0 | True | {"pattern": ["H"], "routed_after": 0, "stale": 0, "stale_scores": [0.0]} | 20261206T065054Z-scenario-restart_container.jsonl | - |
| laptop CPU | restart | 1 | True | {"pattern": ["H"], "routed_after": 4, "stale": 0, "stale_scores": [0.0, 0.0]} | 20261206T065159Z-scenario-restart_container.jsonl | - |
| laptop CPU | restart | 2 | True | {"pattern": ["H"], "routed_after": 0, "stale": 0, "stale_scores": [0.0]} | 20261206T065304Z-scenario-restart_container.jsonl | - |
| Modal L4 | evict | 0 | True | {"lag": 0, "misroute": 0, "types": {"match": 8}, "unclassified": {}, "view_control": {"match": 8}, "view_victim": {"match": 8}} | 20261208T022957Z-evict.jsonl | - |
| Modal L4 | evict | 1 | True | {"lag": 0, "misroute": 0, "types": {"match": 8}, "unclassified": {}, "view_control": {"match": 8}, "view_victim": {"match": 8}} | 20261208T023329Z-evict.jsonl | - |
| Modal L4 | evict | 2 | True | {"lag": 0, "misroute": 0, "types": {"match": 8}, "unclassified": {}, "view_control": {"match": 8}, "view_victim": {"match": 8}} | 20261208T023653Z-evict.jsonl | - |
| Modal L4 | evict-reset | 0 | True | {"all_blocks_cleared_seqs": [7], "first_probe_kind": "over", "first_probe_to_victim": 16, "lag": 0, "misroute": 0, "types": {"match": 7, "over": 1}, "unclassified": {}, "view_control": {"match": 8}, "view_victim": {"match": 7, "over": 1}} | 20261208T024027Z-evict-reset.jsonl | - |
| Modal L4 | evict-reset | 1 | True | {"all_blocks_cleared_seqs": [5], "first_probe_kind": "over", "first_probe_to_victim": 16, "lag": 0, "misroute": 0, "types": {"match": 7, "over": 1}, "unclassified": {}, "view_control": {"match": 8}, "view_victim": {"match": 7, "over": 1}} | 20261208T024320Z-evict-reset.jsonl | - |
| Modal L4 | evict-reset | 2 | True | {"all_blocks_cleared_seqs": [4], "first_probe_kind": "over", "first_probe_to_victim": 16, "lag": 0, "misroute": 0, "types": {"match": 7, "over": 1}, "unclassified": {}, "view_control": {"match": 8}, "view_victim": {"match": 7, "over": 1}} | 20261208T024608Z-evict-reset.jsonl | - |
| Modal L4 | restart | 0 | True | {"pattern": ["H"], "routed_after": 4, "stale": 0, "stale_scores": [0.0, 0.0]} | 20261208T022121Z-scenario-modal_kill.jsonl | - |
| Modal L4 | restart | 1 | True | {"pattern": ["H"], "routed_after": 4, "stale": 0, "stale_scores": [0.0]} | 20261208T022443Z-scenario-modal_kill.jsonl | - |
| Modal L4 | restart | 2 | True | {"pattern": ["H"], "routed_after": 0, "stale": 0, "stale_scores": [0.0, 0.0]} | 20261208T022800Z-scenario-modal_kill.jsonl | - |

- *Restart.*
  - No stale request in 3 of 3 runs. The gateway logged the `H` pattern for the restarted stand-in each time: `Unsubscribed` 1.0, 1.4 and 1.8 s after the stand-in's container restarted (its start time has whole seconds), then `Subscribed` and `Replayed … from seq 0` once it was Ready, 51 to 61 s later.
  - In seeds 0 and 1 the gateway routed 4 requests to the restarted pod after its restart; all 4 matched. In seed 2 it routed none there, so the evidence for that run is the log pattern and the stale scores, which were 0. On the laptop the gateway routed 0, 4 and 0 requests to the restarted pod.
  - The restarted engine's own count rose by one each time, and no engine exited unasked.
- *Eviction.*
  - In 24 of 24 probes, the gateway's score equalled the engine's hit on the routed pod, and both pods' scores equalled what the subscriber's record says they held. No mis-route, no lag.
  - The victim's probes fell into all three groups: 8 whose shared blocks it held in full, 7 in part, 5 not at all. The fill reached the stopping rule after 10, 10 and 13 prompts.
- *Reset.*
  - In each run exactly one probe diverged: the first one routed to the reset pod (index 16), an over-estimate. The batch with `AllBlocksCleared` (sequence 7, 5 and 4) came with that probe's step. The other 21 probes matched.
  - Each reset, a command the container sent to vLLM on localhost, answered `{"success":true}`.
- *Async scheduling.* By reading, it is on by default on the GPU and off on the CPU (section 5.12). The runs do not show its setting: the engine's `/server_info` was not read, and its log lines in the session log do not name it.
  - In the six eviction runs, the subscriber's check before each request fetched no missed batch and never waited past its quiet period.
  - No probe found the gateway lagging. Gateway lag is checked at probes only, not at warm or fill requests.
  - The restart runs have no subscriber, so they check neither.
- *Does the GPU limit the runs (P4b).* `uv run python -m harness.modal_validate timing <files>` gives the engine's own time (queue, first token, generation) as a share of the request's time at the harness.
  - The smoke run, which section 5.12 names for this check: over 79 requests, a median of 11%, at most 33%.
  - The nine runs: over 225 requests, a median of 8%, at most 30%.
  - Never over half, so the runs stayed on L4.

**Found**

- The laptop's classifications hold on GPU engines with the GPU's default block size (64 tokens). Whether async scheduling was on is known by reading only: its setting was not read (above), so these runs do not test it. That covers the restart fix, with the stand-in's restart as the approximation of section 5.9, eviction under a full cache, and one stale route per reset of an idle engine. The reset gap (2026-12-07, "The reset gap") therefore also shows on GPU engines.

**Cost** (Modal's billing report for the two apps)

- Smoke: $0.30 (L4 $0.28).
- Runs: $0.83 (L4 $0.77, CPU $0.02, memory $0.02, network $0.02). A first reading of the report shortly after the run gave $0.75 for the L4. The report filled in later.
- Total $1.13.

**After the run**

- The stand-ins are deleted, the gateway is back on `cluster/aibrix-kvsync` and the local engines are at two replicas. Modal lists both apps as stopped.
- When the session stopped the engines (02:49Z), vLLM logged an `EngineDeadError` traceback. It came after the last run, from the shutdown.

**Failed attempts**

- Four defects in the session code were fixed before any GPU use; all are in commits `55f8e94` and `ed13139`.
  - Each failed seed had its own spare seeds, so a scenario could have been repeated six times instead of twice.
  - The session did not notice an engine container that had ended.
  - The containers' limit of 100 minutes could have ended a long session. It is now 180 minutes, and no run starts with less than 25 minutes of it left.
  - Reads through the API server's pod proxy had no time limit.
- The smoke run found nothing to fix.

**Not covered** (section 5.12)

- Lost events: on GPU engines after item 5 is built (V-A (a)).
- An engine container restarting in its pod.
- The concurrent scenarios.
- Three or more engines.
- One seed set per scenario.
- Async scheduling's setting, as the engine reports it.

**Next**

- Item 5 of section 5.9: lost events. Its protocol is written into `docs/design.md` first.

## 2026-12-08 — The cost of a wrong route: time to first token, cached and not cached

The measurement of `docs/design.md`, section 5.11 (item 4 of section 5.9).

**Setup**

- vLLM 0.34.0: `vllm/vllm-openai:v0.34.0`, pinned by digest `sha256:20fdb089…`.
- `Qwen/Qwen2.5-7B-Instruct` at revision `a09a3545…`, `--max-model-len 10240`, dtype left to vLLM (not recorded).
- One engine per GPU in a Modal container that requested 8 CPU cores and 32 GiB of memory; `os.cpu_count()` reported 24 in both. The client runs inside the same container, against localhost.
- KV-event publishing on; chunked prefill and prefix caching at their defaults.
- Effective settings, the same on both GPUs: `max_num_batched_tokens` 2,048 and chunked prefill on (the engine's `/server_info`); KV blocks of 64 tokens (`vllm:cache_config_info`); attention backend `FLASH_ATTN` (the engine's log).

| GPU (`nvidia-smi`) | Power limit | KV blocks | `vllm serve` start to healthy | Run |
|---|---|---|---|---|
| NVIDIA L4, driver 620.70.06, 23,034 MiB | 72 W | 1,392 | 150 s | 01:07Z to 01:30Z |
| NVIDIA A100 80GB PCIe, driver 620.70.06, 81,920 MiB | 300 W | 18,048 | 85 s | 01:07Z to 01:20Z |

- Modal's `A100-80GB` gave a PCIe card here and an SXM4 card (400 W) in the aborted first run below. The run file names the card.
- The two GPUs ran at the same time, not one after the other as section 5.11 says. They ran in separate containers, which share only the volume that caches the weights.
- Per GPU: five lengths. Each length has 5 untimed warm-up requests, then 30 pairs. A pair is a priming request, then a cold and a warm request in a seed-shuffled order (13 to 17 of each first per length), one second apart. Seed 0.
- Command: `uv run python -m harness.modal_ttft run --gpu <L4|A100-80GB> --out runs/ttft`. Run files `runs/ttft/20261208T010700Z-ttft-L4.json` and `runs/ttft/20261208T010720Z-ttft-A100-80GB.json` (not committed).
- The run files do not name the harness commit. The runs started 4.5 minutes after `5f5df16`, and Modal uploads the working tree, so the code they ran is not confirmed from the files. The runner now records it.

**Results.** Both runs valid: 475 requests each, all succeeded. Every cold request reused 0 tokens. Every warm request reused exactly the full blocks of its common prefix with the priming request. Every timed request found the engine idle. No preemption, and at every length the engine's counters rose by the 95 requests sent.

Generated by `uv run python -m harness.modal_ttft report runs/ttft/20261208T010700Z-ttft-L4.json runs/ttft/20261208T010720Z-ttft-A100-80GB.json`. Times in milliseconds; "engine TTFT" and "queue" are vLLM's per-request metrics.

| GPU | L | prompt tokens | pairs | cold p50 (p10-p90) | warm p50 (p10-p90) | cold - warm p50 [95% CI] | cold/warm | uncached tokens cold / warm | prefill tokens/s | engine TTFT cold / warm p50 | queue p50 | valid |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| L4 | 512 | 540 | 30 | 179 (174-184) | 75 (74-76) | 104 [102, 107] | 2.4 | 540 / 28 | 4936 | 170 / 66 | 0.0 | True |
| L4 | 1024 | 1052 | 30 | 291 (288-297) | 77 (76-77) | 214 [213, 216] | 3.8 | 1052 / 28 | 4780 | 281 / 67 | 0.0 | True |
| L4 | 2048 | 2076 | 30 | 607 (598-618) | 80 (79-81) | 526 [524, 530] | 7.6 | 2076 / 28 | 3892 | 595 / 67 | 0.0 | True |
| L4 | 4096 | 4124 | 30 | 1201 (1185-1262) | 86 (85-88) | 1115 [1107, 1132] | 14.0 | 4124 / 28 | 3674 | 1183 / 69 | 0.0 | True |
| L4 | 8192 | 8220 | 30 | 2548 (2459-2599) | 100 (99-105) | 2444 [2420, 2463] | 25.5 | 8220 / 28 | 3351 | 2521 / 72 | 0.0 | True |
| A100-80GB | 512 | 540 | 30 | 46 (46-46) | 19 (19-19) | 27 [27, 27] | 2.4 | 540 / 28 | 18908 | 41 / 14 | 0.0 | True |
| A100-80GB | 1024 | 1052 | 30 | 82 (81-82) | 20 (20-21) | 61 [61, 61] | 4.0 | 1052 / 28 | 16691 | 75 / 14 | 0.0 | True |
| A100-80GB | 2048 | 2076 | 30 | 152 (151-153) | 22 (22-24) | 130 [129, 130] | 6.8 | 2076 / 28 | 15812 | 144 / 15 | 0.0 | True |
| A100-80GB | 4096 | 4124 | 30 | 302 (302-303) | 27 (27-28) | 275 [275, 275] | 11.1 | 4124 / 28 | 14880 | 291 / 16 | 0.0 | True |
| A100-80GB | 8192 | 8220 | 30 | 633 (632-634) | 36 (36-37) | 597 [596, 597] | 17.5 | 8220 / 28 | 13732 | 616 / 19 | 0.0 | True |

Figures, from the same command with `--figures docs/figures/wrong-route-cost`:

- `docs/figures/wrong-route-cost-ttft-vs-length.png`: median TTFT against L.
- `docs/figures/wrong-route-cost-ttft-by-pair.png`: TTFT by pair index.

**Found**

- On an idle engine, a request routed to a pod without its prefix waits for the prefix's prefill. Its median TTFT exceeds the cached case by:
  - L4: 104 ms at 512 tokens of prefix, 2.44 s at 8,192;
  - A100 80 GB: 27 ms at 512, 0.60 s at 8,192.
- Each doubling of L multiplies that difference by 2.1 to 2.5 on both GPUs. That is a little faster than linear: the implied prefill throughput falls as L grows, from 4,900 to 3,400 tokens/s on the L4 and from 18,900 to 13,700 on the A100. On the L4 the lengths ran in order of size while the card was at its power limit, so part of its fall may be heat (below); the A100, whose clock held, shows the fall too.
- The A100's difference is 0.24 to 0.29 of the L4's at every length.
- The cached TTFT grows much less with L: from 75 to 100 ms on the L4 and from 19 to 36 ms on the A100.
- The engine's own TTFT (per-request metrics) is 5 to 28 ms below the client's median, and queue time is 0. At each length the gap is about the same for cold and warm, so it cancels in their difference. For warm requests on the A100 it is 26 to 47 % of the time. (Corrected; this said about half.)
- Spread over the 30 pairs:
  - A100: the 10th and 90th percentiles are within 2 ms of the median in every row, and no series drifts. The SM clock stayed at 1,395 to 1,410 MHz, at about 280 of 300 W.
  - L4: within about 4% of the median, except cold 4,096 and warm 8,192, whose 90th percentiles are 5% above it. Several cold series drift by 3 to 7% over the pairs: 512 from 174 to 183 ms, 2,048 from 598 to 631 ms, and 4,096 high in its first and last pairs.
  - The L4 ran at its 72 W power limit at the longer lengths. Its SM clock read 1,605, 1,365, 1,965, 1,740 and 1,260 MHz before the five lengths and 1,365, 1,350, 1,740, 1,260 and 1,350 MHz after them, at up to 77 °C. Three of the "before" readings equal the previous length's "after" to the last digit, so they are the same `nvidia-smi` sample, not a reading at the length's start. (Corrected: this said the clock fell from 1,605 to 1,965 MHz at each start to 1,260 to 1,365 MHz at each end.) By inference, the drift is the card's clock under sustained prefill; the readings support that only loosely.
- In every timed request the first chunk with a choice came before the first non-empty text, by at most 0.19 ms. TTFT is taken from the first.
- Against the protocol's rough expectation: the A100's cached TTFT (19 to 36 ms) is above the 10 to 15 ms expected. The L4's cold TTFT at 8,192 (2.55 s) is at the top of the 1.5 to 2.5 s expected.

**Failed attempts**

- The first run of each GPU, 00:52Z to 00:59Z, stopped at the preflight before any measured request: "max_num_batched_tokens not found in the engine log". The harness looked for a log line that the GPU runs did not show.
- The engine now runs with `VLLM_SERVER_DEV_MODE=1`, and the harness reads the effective settings from `/server_info`. No tunnel is opened, so by the code it is reachable only inside the container. This was checked first against a laptop CPU engine, as a smoke run.
- The second runs started faster (150 s against 225 s on the L4, 85 s against 160 s on the A100). By inference, the weights the first runs had put in the volume were reused.

**Cost** (Modal's billing report for the apps; GPU, CPU, memory and network together)

| Run | Cost |
|---|---|
| L4, valid | $0.53 |
| A100 80 GB, valid | $0.68 |
| The two stopped at the preflight | $0.26 |
| **Total** | **$1.47** |

The export saved at 01:33Z had only the two stopped runs. The two valid runs' figures were read again from `uv run modal billing report --start 2026-12-08 --end 2026-12-09 --show-resources --json`, saved in `runs/ttft/billing/` (not committed): $0.526 and $0.681.

**Not covered** (section 5.11): an engine under load, other models, tensor parallelism, CPU offloading, a `max_num_batched_tokens` other than 2,048, the cost in GPU time and throughput.

**Next**

1. Item 5 of section 5.9: lost events. Its protocol is written into `docs/design.md` first.

## 2026-12-07 — Modal spike: GPU engines reach the laptop's gateway through tunnels

Item 3 of `docs/design.md`, section 5.9 (P4a). A check of the setup, not a result.

**Setup**

- Two vLLM 0.34.0 engines (`vllm/vllm-openai:v0.34.0`, SmolLM2-135M-Instruct, max model length 2048), each on one NVIDIA L4 in its own Modal container. `nvidia-smi` in both: `NVIDIA L4, 620.70.06, 23034 MiB`. Modal's CUDA guide gave driver 610.57.04 when read earlier the same day; the hosts ran a later one.
- Each container exposes HTTP (8000), the KV-event PUB socket (5557) and its replay socket (5558) through three Modal TCP tunnels (`harness/modal_engines.py`).
- In the kind cluster, a stand-in pod per engine (`alpine/socat:1.8.0.3`) carries the engine labels and forwards its three ports to the tunnels; its container exits after four failed health probes in a row (`harness/modal_spike.py`).
- Gateway: AIBrix `1d3b1b00`, `cluster/aibrix-kvsync-blend-v5`. The local CPU engines, which serve the same model name, were scaled to 0 during the spike and back to 2 after it.
- Command: `uv run python -m harness.modal_spike --minutes 30 --out runs/modal-spike`, 22:49Z to 23:31Z. Output in `runs/modal-spike/` (not committed).

**Criteria** (all five passed)

1. Both containers served vLLM on an L4 with three tunnels each.
2. The gateway subscribed to both stand-in pods and logged a replay for each. The check accepted any `Replayed` line, and the run file keeps no gateway lines, so the sequence each replay started from is not recorded. (Corrected: this said "from sequence 0".)
3. A new prompt sent straight to `e0`, then through the gateway: `e0` scored 100 and `e1` 0, the request went to `e0`, and its `cached_tokens` were 1344, every full block of the prompt.
4. 30 such checks, one a minute, alternating the engines: 30 passed. No `Missed` line for either pod; neither stand-in restarted. The engine's `BlockStored` batch was already processed at the first poll of the gateway's log after the direct reply in 29 checks, 0.05 to 0.07 s later, and at the second poll, 0.63 s later, in one. Those times are the polls' own durations, upper bounds on the delay, not the delay itself.
5. vLLM's process group on `e0` killed: the stand-in's container restarted in place (restart count 0 to 1) and was Ready again; the gateway logged `Unsubscribed from KV events for pod default/modal-e0`, then `Subscribed` for it.

**Found**

- vLLM 0.34.0 on the L4 used KV blocks of 64 tokens (`vllm:cache_config_info`), not 16. The gateway learns the size from the events.
- The restart of criterion 5 is the approximation of section 5.9: the stand-in restarts once the engine stops answering, and the engine is not a container of the pod.

**Cost**

- $0.97 on Modal's billing report for the app (L4 $0.87, network egress $0.07, memory $0.02, CPU $0.01).

**Failed attempts**

- Twelve problems in the spike's code were found and fixed before it ran. Among them:
  - a kill that reached only vLLM's parent process, which could have left a crash loop on both GPUs;
  - Modal's need for `python` on PATH in a registry image;
  - a stand-in that restarted on one failed probe;
  - a transient error that would have ended the spike;
  - Modal's timeout error, which is not Python's `TimeoutError`.

**After the run**

- The stand-in pods are deleted, the gateway is back on `cluster/aibrix-kvsync`, and the local engines are back at two replicas.
- Modal lists the app as stopped, with no running task.

**Next**

1. Item 4 of section 5.9: the cost of a wrong route, on one engine on Modal (L4 and A100 80 GB). Its protocol is written into `docs/design.md` first.
2. The validation on GPU engines (item 8): the spike allows it on Modal.

## 2026-12-07 — The reset gap: duplicate search and a minimal reproduction

The reset's stale route of the eviction results (entry below), taken through section 5.3's step for a divergence that corrects itself: a minimal reproduction with one control, and a duplicate search.

**Duplicate search** (open and closed issues and pull requests of `vllm-project/aibrix`, 2026-12-07; terms `reset_prefix_cache`, `AllBlocksCleared`, `prefix cache reset`, `sleep state backstop`, `CheckSleepStateBackstop`, `idle engine kv event`, `clear prefix cache stale`, `2287`, `engine_sleep_state`, `reset prefix cache routing`)

- #2287 (closed 2026-10-18): "Prefix cache index not invalidated when a vLLM engine clears its prefix cache (reset/OOM/sleep)". Its reproduction is this one: reset pod A's cache, send the same prefix, and it is still routed to A. Its text already notes that vLLM publishes queued events only inside a scheduler step, so an idle engine may never send `AllBlocksCleared`.
  - It was fixed in two parts. #2385 (merged 2026-07-01) purges a pod's prefixes on `AllBlocksCleared`. #2735 (merged 2026-09-25, "Closes #2287") adds a backstop on the sleep-state metric, which purges when an engine goes from awake to asleep. #2735's text says of the event handler: "It's not complete". Its backstop covers sleep only.
  - In the thread, one comment asks to "wait until #2290 is implemented" (#2290 is an RFC on control-plane orchestration of sleep mode).
  - It was closed with a note to reopen it "if the problem persists or anything remains unaddressed".
- #3728 (this project's issue, closed 2026-12-07 after #3774) has the same shape: stale entries until the engine serves a request. Its fix compares containers' restart counts, which a reset does not change. In its thread a maintainer called the window after a restart "a short, self-correcting window" and low priority unless the reset is missed. A comment there (2026-12-03) already says that an idle engine keeping stale entries is "the limitation #2287 described".
- #2420 (closed 2026-10-19, "[Testing] vllm sleep/wakeup testing") calls `POST /reset_prefix_cache` after waking an engine from sleep level 2.
- No open issue or pull request tracks a reset of an awake engine. Related only: #3108 (a ModelClaim crash).
- Who can reach the reset: vLLM serves it only in development mode, and logs a warning that development endpoints should not be used in production. AIBrix's own runtime starts engines with `VLLM_SERVER_DEV_MODE=1` by default, to serve `/sleep` and `/wake_up` (`python/aibrix/aibrix/runtime/model_runtime.py`). Nothing in AIBrix's code calls `/reset_prefix_cache`.
- AIBrix's contribution rules and bug template, read again at upstream main `d7c5fccc`: unchanged on these points (issue first; `triage/accepted` before any pull request). Main moved from `1d3b1b00` by two commits (#3769, #3770) that touch none of the gateway paths involved.

**Reproduction**

- `repro/reset-idle-engine/repro.sh`:
  1. sends a new prompt twice through the gateway, and stops unless the second request reused the first one's prefix on the same pod (A);
  2. resets A's prefix cache with `POST /reset_prefix_cache`, from inside the pod, and stops unless the answer is `{"success":true}`;
  3. about 13 s later (14 s with `MODE=control`), with no request through the gateway in between, sends the prompt again (request 3), and about 6 s after that once more (request 4). (Corrected: this said 13 s and 3 s; reading request 3's scores takes 2 s before the 3 s pause.)
- With `MODE=control`, one unrelated request goes straight to A's engine 10 s after the reset. By reading vLLM, it makes A run a scheduler step, which publishes `AllBlocksCleared`; the eviction runs (entry below) saw that event arrive in the batch of the step that followed a reset.
- It prints, for each request, the pod it went to, `cached_tokens`, and the router's raw prefix-cache and load-balance scores per pod. A run whose reset failed, whose request 2 missed, or whose request 3 has no prefix-cache score for A is reported as inconclusive.
- Setup: AIBrix `1d3b1b00` (gateway image ID `1e0e4450bb2a`), `cluster/aibrix-kvsync-blend` (default auto-blend, `-vmodule=router=4`); the two vLLM 0.34.0 CPU engines of `cluster/vllm` (SmolLM2-135M-Instruct) with `VLLM_SERVER_DEV_MODE=1` added (`kubectl set env`, removed afterwards). kind `v1.32.0`, one node. No GPU.
- Command: `KCTX=kind-aibrix-rf MODE=<stale|control> repro/reset-idle-engine/repro.sh`, three runs of each mode, alternating. Output in `runs/20261207T2226*` to `T2229*`, `-repro-reset-idle-engine-<mode>.txt` (not committed).

| Mode | Runs | Request 2 | Request 3 | Request 4 |
|---|---|---|---|---|
| stale | 3 | routed to A, A scored 100, `cached_tokens` 768 | 3 of 3: routed to A, A scored 100, `cached_tokens` 0 | routed to A, A scored 100, `cached_tokens` 768 |
| control | 3 | the same | 3 of 3: A scored 0 (both pods 0; routed to A by the tie-break), `cached_tokens` 0 | the same as stale |

- Both pods' raw load-balance score was 0 on every request, so on request 3 of the stale runs the prefix-cache score alone decided the route.
- So at `1d3b1b00` the reproduction of #2287 still routes the first request after a reset of an awake, idle engine to that engine on its old entries. After that request the view is right again (request 4), and one request to the engine beforehand is enough to clear the entries (control).
- In these runs the other pod never held the prompt, so the stale route cost no extra miss: request 3 had nothing to reuse on either pod. A case where another pod holds the prefix, a mis-route, was not run.
- An earlier version of the script ran three times in each mode at 22:14Z to 22:17Z with the same outcome (stale: 3 of 3; control: 3 of 3, request 3 routed to the other pod each time). It did not check that the reset succeeded or that request 2 hit, and its control waited 13 s instead of the stale mode's 10 s. The script was fixed for these gaps and run again.

**Not verified**

- Idle times other than 13 s. By reading, the entries stay until a request reaches the engine, or until the sync index drops them after 20 minutes without use.
- Other ways vLLM resets an awake engine's cache: a pause that clears the cache, the checkpoint drain path. By reading only (`vllm/v1/engine/core.py`).
- Concurrent requests after a reset, SGLang engines, GPU engines, vLLM main.
- A fix. By reading, it needs a signal other than the event, such as a reset count in the engine's metrics; a search of vLLM 0.34.0 for one found none, and it was not exhaustive.

The engines and the gateway were put back as `cluster/vllm/up.sh` leaves them.

**Next**

1. Whether to file this: a new issue that refers to #2287, or a comment on #2287 asking to reopen it. The #3728 thread is the maintainers' recent view of such a window.
2. Item 3 of section 5.9: the Modal spike.

## 2026-12-07 — Eviction results: the view stays correct; a reset gives one stale route

The six runs of `docs/design.md`, section 5.10, from 21:49Z to 22:02Z.

**Setup**

- AIBrix `1d3b1b00`; gateway image ID `1e0e4450bb2a`, as `cluster/aibrix-kvsync-blend-v5` (default auto-blend, `-vmodule=router=4,zmq_client=5`).
- Two vLLM 0.34.0 CPU engines of `cluster/vllm-evict` (SmolLM2-135M-Instruct, 64 KV blocks of 128 tokens), recreated at the start of each run.
- kind `v1.32.0`, one node, Docker Desktop VM (9.7 GiB, 10 CPUs). The engine version, model, kind version and VM size come from the manifests and earlier entries; the run files do not record them. Harness commit `040a76f`, unchanged during the runs. Seeds 0, 1 and 2 of each scenario; all six runs valid, so no spare seed was used. No GPU.
- Command: `uv run python -m harness.evict <evict|evict-reset> --seed <s> --out runs/evict` per run. The run files and the gateway logs next to them are in `runs/evict/` (not committed).

**Results.** Generated by `uv run python -m harness.evict table runs/evict/*Z-evict.jsonl runs/evict/*Z-evict-reset.jsonl`; counts are of probes, eight per run.

| file | kind | seed | valid | victim | victim prefixes | fills (stop) | types 1-2 | view, victim pod | view, control pod | mis-routes | lag | unclassified | victim groups | reset: first probe to victim, AllBlocksCleared seq | problems |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 20261207T214922Z-evict.jsonl | evict | 0 | True | rcvpt | 6 | 16 (True) | {'match': 8} | {'match': 8} | {'match': 8} | 0 | 0 | {} | {'all:match': 3, 'none:match': 3} | - |  |
| 20261207T215131Z-evict.jsonl | evict | 1 | True | dp8lt | 4 | 23 (True) | {'match': 8} | {'match': 8} | {'match': 8} | 0 | 0 | {} | {'none:match': 1, 'some:match': 3} | - |  |
| 20261207T215347Z-evict.jsonl | evict | 2 | True | kmdrd | 5 | 20 (True) | {'match': 8} | {'match': 8} | {'match': 8} | 0 | 0 | {} | {'all:match': 1, 'some:match': 3, 'none:match': 1} | - |  |
| 20261207T215616Z-evict-reset.jsonl | evict-reset | 0 | True | zc8rs | 5 | - | {'match': 7, 'over': 1} | {'match': 7, 'over': 1} | {'match': 8} | 0 | 0 | {} | {'none:over': 1, 'none:match': 4} | 17, [5] |  |
| 20261207T215817Z-evict-reset.jsonl | evict-reset | 1 | True | nnnm4 | 4 | - | {'over': 1, 'match': 7} | {'over': 1, 'match': 7} | {'match': 8} | 0 | 0 | {} | {'none:over': 1, 'none:match': 3} | 16, [4] |  |
| 20261207T220004Z-evict-reset.jsonl | evict-reset | 2 | True | 4pwjj | 5 | - | {'over': 1, 'match': 7} | {'over': 1, 'match': 7} | {'match': 8} | 0 | 0 | {} | {'none:over': 1, 'none:match': 4} | 16, [5] |  |

- *Eviction.* In 24 of 24 probes, the gateway's score equalled the engine's hit on the routed pod (types 1 and 2), and both pods' scores equalled the blocks the subscriber's record says they held. That includes 6 probes of prefixes the victim held in part and 5 it held none of. No mis-route, no lag.
- *Reset.* In each run exactly one probe diverged: the first one the gateway routed to the reset pod. It scored 100 or 85 there, the pod held nothing and reused nothing (`E` = 0), so it is an over-estimate on both measures. The batch with `AllBlocksCleared` (sequence 4 or 5 of the victim) was the one that probe's step published; the other 21 probes matched.
- On every request of the six runs, the fills included, the subscriber's `h` on the serving pod times 128 equalled the engine's `cached_tokens`.
- In all three divergent probes the other pod held nothing of the prefix either (`H` = 0, `G` = 0). Against that pod, the stale route cost no extra miss; it decided which pod took the request.
- Each run's gateway log has `Tokenizer for model smollm2-135m is now unhealthy`, written while the previous engines were gone and before the new ones were subscribed. Every request routed afterwards has one `tokenized using chat template` line with the right count, so it had no effect that the checks can see.

**The four questions of section 5.3, for the reset's stale route**

1. It corrects itself at the reset engine's next scheduler step: after the first request that reaches it, through the gateway or not. Measured: the view stayed stale from the reset to the first probe routed to the reset pod, 10.1 to 11.6 s, with no request to that pod in between. By reading, it also corrects when the sync index drops the entries after 20 minutes without use (`AIBRIX_SYNC_EVICTION_DURATION_MINUTES`, `sync_hash.go`).
2. Exposed: deployments with KV-event sync whose engines reset their prefix cache while awake. vLLM serves `/reset_prefix_cache` only in development mode; its block pool's docstring names RLHF weight updates and benchmarking as uses. By reading, other vLLM paths also reset the cache: a pause of the scheduler that clears the cache (the default), and the checkpoint drain path (`vllm/v1/engine/core.py`). Sleep resets it too, which AIBrix's sleep-state backstop covers. Which of these are reachable in AIBrix deployments was not checked.
3. With sequential requests, one request per reset is routed on the stale view. With concurrent requests, every request that arrives before the engine's first batch would be, as in the restart bursts (by reading; not measured). Where another pod holds the prefix, such a request is a mis-route; in these runs the other pod held nothing, so no extra miss was measured.
4. Upstream record: #2287 (closed on 2026-10-18; fixed by #2385, merged 2026-07-01) reported this exact reproduction: reset the cache on pod A, send the same prefix, and it is still routed to A. Its text already said the event alone is not reliable, because an idle engine publishes it only inside a scheduler step. The fix purges on `AllBlocksCleared`, and a backstop on the sleep-state metric covers sleep (`handleAllBlocksCleared`, `pkg/kvevent/handler.go`; `CheckSleepStateBackstop`, `manager.go`). The handler's comment says the backstop covers the gap, but it acts only when an engine goes to sleep. So at `1d3b1b00` the reproduction of #2287 still gives one stale route per reset of an awake engine. Closing that gap would take a signal other than the event, for example a reset counter in the engine's metrics (by reading; not checked in vLLM). Section 5.3 files a divergence that corrects itself after a minimal reproduction and one control. Whether to file it, as a follow-up to #2287, is open.

**Not covered** (section 5.10): requests routed while an eviction's batch is unpublished (concurrent requests), lost events, duplicate block copies, GPU engines, three or more pods.

**Cluster.** Engines and gateway put back as `cluster/vllm/up.sh` leaves them (`cluster/vllm/vllm.yaml`, `cluster/aibrix-kvsync`).

**Next**

1. Whether the reset's stale route is filed as a follow-up to #2287. Filing it takes a minimal reproduction with one control (section 5.3) and a duplicate search first.
2. Item 3 of section 5.9: the Modal spike.

## 2026-12-07 — The eviction scenarios in the harness

The code of `docs/design.md`, section 5.10. No result yet: the runs below are smoke runs, checks of the code and the setup.

**Built**

- `harness/kvevents.py`: decodes vLLM's event batches and keeps, per engine, the blocks it holds from its events alone. Copies are counted per engine hash; a prompt's held blocks are found by token IDs and parent, from the start.
- `harness/subscriber.py`: per engine, a SUB socket and a replay (DEALER) socket through `kubectl port-forward`. It replays from sequence 0 at the start, applies live batches in order in a thread, and holds a batch that arrives early until the gap is filled. Before each request it waits for a quiet event stream and asks the replay socket for anything after its last batch. Every batch such a check returns is recorded.
- `harness/evictcheck.py`: the comparison (types 1 and 2, view errors per pod, mis-routes, gateway lag), the fill's stopping rule, the probe groups, and the validity checks.
- `harness/evict.py`: the scenarios `evict` and `evict-reset`, and a `table` command. A run that raises is still written, as an invalid run with what it gathered. The gateway's log since the run's start is saved next to the run file (`.gateway.log`).
- `cluster/vllm-evict`: the engines of `cluster/vllm` with `--num-gpu-blocks-override=64` and `VLLM_SERVER_DEV_MODE=1`.
- New harness dependencies: `pyzmq` and `msgpack`. 156 tests pass (39 new).

**Found while building**

- vLLM 0.34.0 sends block hashes as integers: the low 64 bits of its `sha256` hash, unless `VLLM_KV_EVENTS_USE_INT_BLOCK_HASHES=0` (`maybe_convert_block_hash`, `vllm/v1/core/kv_cache_utils.py`). Section 5.10 now says so.
- Twelve problems in the code, found by checking it against section 5.10, were fixed before the smoke runs below:
  - The gateway's log was not kept, so no run could be checked again.
  - An exception lost the whole run.
  - The gateway image was checked against the checkout's HEAD instead of the pin.
  - The record's own errors were not checked: malformed stores, removals of blocks not held, block size, medium.
  - `/tokenize` counts were not compared with `prompt_tokens`.
  - Fill prompts were tokenized during the fill.
  - A quiet period that was never reached went unrecorded.
  - A check recorded only batches new to the record, not every batch the engine returned.
  - Port-forwards leaked when the subscriber failed to start.
  - The table lacked the victim, the stop, the reset items and the failure reasons.
  - Some checks were missing or too strict.
  - The configuration check and the start snapshot could read different gateway pods.

**Smoke runs** (`runs/evict-smoke/`, not committed; seeds 90 to 93, outside those of the protocol)

- All four valid. The subscriber's `h` on the serving pod equalled the engine's `cached_tokens` on every request, the fills' included.
- `evict` (seeds 90 and 92): the stopping rule was met after 13 and 20 fill prompts of about 310 tokens. The probes fell into all three groups.
- `evict-reset` (seeds 91 and 93): the reset answered success; `AllBlocksCleared` arrived in the victim's batch 5, published with the first probe routed to it.
- Seeds 92 and 93 ran with the code as committed; 90 and 91 before those fixes.

**Next**

1. The six runs of section 5.10 (seeds 0, 1 and 2 of each scenario), then the engines and the gateway put back. Done (entry above).

## 2026-12-07 — Eviction: what vLLM and the gateway do, and a proposed protocol

The protocol proposed for the eviction scenarios is `docs/design.md`, section 5.10. Read in vLLM 0.34.0, from the engine image, and in AIBrix at `1d3b1b00`.

**Checked on the cluster** (checks of the setup, not results)

- `--num-gpu-blocks-override=64` on the CPU backend: the engine logged `Overriding num_gpu_blocks=364 with num_gpu_blocks_override=64` and `CPU KV cache size: 8,192 tokens`. So the engines' `VLLM_CPU_KVCACHE_SPACE=1` (1 GiB, set in `cluster/vllm/vllm.yaml`) is 364 blocks of 128 tokens. One block of a pool is the null block, which holds no KV.
- With `VLLM_SERVER_DEV_MODE=1` the engine logs a security warning for its development endpoints, and `POST /reset_prefix_cache` on the idle engine answered `{"success":true}`; its log has `Successfully reset prefix cache`.
- The engines were then deleted and applied again from `cluster/vllm/vllm.yaml`, as they were before.

**Read**

- vLLM evicts a cached block only when it hands the block out again. Blocks without a cached prefix go first, then cached ones in least-recently-freed order, and a finished request frees its blocks last block first. Each evicted block gives one `BlockRemoved`, with medium `GPU` on the CPU backend too.
- Events are queued during a scheduler step, handed to the publisher after it, and sent by a background thread. The reset's `AllBlocksCleared` waits for the next step, that is, for the next request.
- A cache hit is capped at the prompt's length minus one token, in whole blocks. A prompt whose length is an exact multiple of 128 never reuses its last block, which the definition of section 4 would count as an over-estimate. No earlier run is known to have had such a prompt; it was not checked.
- vLLM keeps duplicate copies of a block with the same content, and sends `BlockRemoved` when one copy is evicted while another stays. By reading, the gateway then drops the prefix entry: a view under-estimate, and a later block chained to the surviving copy is skipped as having an unknown parent. A lead, not measured.
- `BlockStored` carries token IDs and the parent's hash, so a subscriber can rebuild what an engine holds without computing vLLM's hashes. With the default `sha256`, vLLM's block hashes are the same in every process.
- In the gateway, a prefix added when a request is routed sets the same `GPU` tier bit that the engines' `BlockRemoved` clears, as long as the gateway tokenized the request as the engine did. When chat-template tokenization fails, it falls back to the plain text, whose entries no event can clear.
- By reading, sequential requests should show no divergence after an eviction, and an idle engine's reset should give one over-estimate: the first request routed to it.

**Next**

1. The subscriber and its tests, the engine copy `cluster/vllm-evict`, the two scenarios, and smoke runs.

## 2026-12-07 — Cluster rebuilt at upstream main `1d3b1b00`

Item 1 of the order in `docs/design.md`, section 5.9. Checks of the setup, not results.

**Done**

- `cluster/up.sh` pins `1d3b1b005a06`, upstream main on 2026-12-07, which contains the #3728 fix. `AIBRIX_COMMIT=1ec8682d404d` selects the previous pin, the cluster of the #3728 verification arms. The README says both.
- The kind cluster was deleted and created again (`cluster/down.sh`, `cluster/up.sh`, `cluster/vllm/up.sh`; `kindest/node:v1.32.0`). From 20:12:50Z to 20:21:21Z: `up.sh` took about 6 minutes, builds included; `vllm/up.sh` 2.5 minutes, the model download included. Log in `runs/setup/` (not committed).
- Images built from `1d3b1b005a06`, tagged with the full SHA and `nightly`: `aibrix/gateway-plugins` image ID `1e0e4450bb2a`, `aibrix/controller-manager` `018fd8d41d45`. The running gateway and controller pods have these image IDs.
- The gateway (`cluster/aibrix-kvsync`) logged `enableKVSync=true` and `kv_sync_enabled=true`, subscribed to both vLLM engines, and replayed 0 event batches from sequence 0 for each.
- `cluster/smoke.sh`: HTTP 200 from a mocked engine through the gateway.
- The gateway lines in this entry and the smoke response were read from the pods' logs and the terminal at the time; they are not kept in `runs/`. The run files record `harness.changed: true`, because `cluster/up.sh` was not yet committed.

**Smoke replays** (`harness.replay`, 12 requests each, then `harness.compare`)

| Gateway configuration | Seed | Routing record parsed | Classification |
|---|---|---|---|
| `cluster/aibrix-kvsync` (auto-blend off, `-vmodule=router=4`) | 0 | the prefix-cache router's, 12 of 12 | 12 match |
| `cluster/aibrix-kvsync-blend-v5` (default blend, `-vmodule=router=4,zmq_client=5`) | 1 | `Multi-strategy routing decision`, 12 of 12 | 12 match |

- Both log formats the harness reads parse at `1d3b1b00`.
- In the second replay, requests 0 and 1 scored 100 with 768 cached tokens (`G` = `E` = 100). Their system prompts were the first replay's (prefix text depends only on its ID, `docs/design.md`, section 4), and the engines still held them. The gateway had been restarted by the overlay change; its new pod replayed 3 event batches from sequence 0 from each engine and so knew the prefixes. One observation, not a measurement of the startup replay. The gateway pod started afterwards replayed 5 batches per engine, which fits: 3 from the first replay, and 2 for the second replay's new turn-1 blocks.
- The gateway was set back to `cluster/aibrix-kvsync` afterwards, the state `cluster/vllm/up.sh` leaves.

**Next**

1. The eviction protocol, written into `docs/design.md`, section 5.9, before any run: first check `--num-gpu-blocks-override` on the CPU backend and `/reset_prefix_cache` in vLLM 0.34.0.

## 2026-12-07 — Plan for checkpoint 2

The decisions, with their options and the rejected alternatives, are in `docs/design.md`, section 5.9. No code was written and no experiment was run.

**Read**

- Upstream main is at `1d3b1b00`, 13 commits after the pin `1ec8682d`.
  - In the KV-event code only the #3728 fix changed (`pkg/kvevent/manager.go`). `pkg/cache/kvcache` and `pkg/utils/syncprefixcacheindexer` did not change, nor did the format of the routing record the harness parses (`Multi-strategy routing decision`, `router.go`).
  - Also since the pin: #3775 (allocations in `NormalizeScores` and the multi-strategy ranking), #3747 and #3748 (the ext_proc path), #3734 (canary routing), #3771 (a batching mock engine in `development/app`; `app.py` and its Dockerfile are unchanged).
- Upstream already benchmarks routing cost against fleet size, in process:
  - `pkg/plugins/gateway/algorithms/fleet_routing_benchmark_test.go`, for RFC #3188: least-request, load-balance and prefix-cache at 50, 500 and 2,000 synthetic pods;
  - `BenchmarkPrefixCandidateScores` (`algorithms/prefixcache/seeded_match_benchmark_test.go`), with KV-event sync on and off;
  - the tables in `algorithms/candidatesim/RESULTS.md`;
  - a candidate stage bounds the work per request (`AIBRIX_ROUTING_CANDIDATE_K`, default 64).
- The fault paths, by reading only:
  - `AllBlocksCleared` purges the pod's entries (`pkg/kvevent/handler.go`, #2287). Its comment says that an idle or sleeping engine may never emit the event, because vLLM flushes queued events only inside a scheduler step, and that a backstop on the engine's sleep-state metric covers the sleeping case (`CheckSleepStateBackstop`, #2735).
  - A sequence gap is repaired by replay, and a gap that cannot be repaired clears the pod's cached view. A duplicate is skipped by its sequence number, and a batch that arrives early is held until the gap before it is filled (`pkg/cache/kvcache/zmq_client.go`). Upstream's unit tests cover these streams (`zmq_client_test.go`, `fault_injection_test.go`).
- The four leads on hold: of the files they cite, three changed between `1ec8682d` and `1d3b1b00`: `cmd/plugins/main.go` and `pkg/plugins/gateway/ENV_VARS.md` by #3734 (canary routing), and `pkg/kvevent/manager.go` by the #3728 fix. The passages the leads rely on are still there, at other lines. Their scripts were not rerun.
- Modal's documentation (tunnels guide, `modal.forward` reference, GPU guide, pricing page):
  - TCP tunnels exist: `modal.forward(port, unencrypted=True)` gives a host and a random port. Whether one container can open several is not stated.
  - Nothing is said about Docker or Kubernetes inside its containers.
  - An L4 costs $0.000206 per second ($0.74 per hour), an A100 80 GB $0.000747 ($2.69).

**GPU machines: none could be rented**

A machine with two GPUs, or two machines with one each, would let the laptop's scenarios and faults run against GPU engines as they are, given images rebuilt for amd64, a GPU engine image and NVIDIA's container runtime.

- Google Cloud: a new project had `GPUs (all regions)` at 0, which caps every region, and `NVIDIA L4 GPUs` in us-central1 at 1. Requests to raise both to 2 were refused within minutes; the refusal allows a new request after 48 hours.
- AWS: a new account had `Running On-Demand G and VT instances` at 0 vCPUs in us-east-2. A request for 16, for two machines with one L4 each, was refused.
- Lambda could not be used either; the reason was not recorded.
- Machine sizes read on the way: Google Cloud's `g2-standard-24` has two L4 GPUs; AWS's G6 family has no size with two, and its smallest with more than one is `g6.12xlarge`, with four; RunPod's pods are containers that cannot run their own Docker.

**Decided** (`docs/design.md`, section 5.9)

- The harness pins `1d3b1b00`, which contains the #3728 fix.
- Faults: eviction first, with a passive subscriber to each engine's events for mis-routes; then lost events through connection blackouts. No fake publisher. A relay in front of the engines is the fallback, if a blackout run shows something the blackouts cannot explain.
- Fleet size: upstream's in-process benchmarks at the pinned commit, not a running gateway with mock pods.
- GPUs: engines on Modal behind TCP tunnels and stand-in pods, after a spike on two engines with five pass criteria. The cost of a wrong route is measured on one engine, on L4 and on A100 80 GB.
- Optimisations: two profiles first, and an issue only for a cost they show.
- The four leads stay on hold.

**Not verified**

- Whether the CPU backend honours `--num-gpu-blocks-override`, and whether vLLM 0.34.0 serves `/reset_prefix_cache`.
- `iptables` and `nsenter` on the kind node.
- Three Modal tunnels from one container, and ZMQ through them.
- How many mock pods the laptop's cluster holds; three have run.
- That the routing time at tens of pods is too small for a running gateway's timing to resolve: inferred from upstream's table, not measured.
- Instance sizes and prices on AWS and Lambda beyond the pages read.

**Next**

1. Pin `1d3b1b00`, rebuild the cluster, and run the harness's smoke replay on the new gateway.
2. The eviction protocol, written into `docs/design.md`, section 5.9, before any run.

## 2026-12-07 — Repository brought up to date after the merge

**Done**

- `docs/design.md`:
  - Sections 5.6 and 7 record the merge.
  - Corrected the places that described the pull request's text as it was before it was shortened. The posted text says that `containerID` and the pod UID are not compared, and that a count reset to 0 counts. It states only the untested environments as not covered, and offers neither the UID nor `containerID` as a follow-up.
- The node-restart wording of section 5.6, listed as next in the two entries below, needed no change. The condition on the log directory ("missing or empty") has been in D3 (a) since 2026-12-04. The statement in the entry "Pull request for #3728 opened" that section 5.6 lacked it was wrong. D3 (a) now also says that `calcRestartCountByLogDir` is the same in Kubernetes v1.32.0, the cluster's version.
- README:
  - The pin is now `1ec8682d`.
  - Added the upstream issue and pull request, and the prerequisites: an arm64 host and about 10 GiB of memory for Docker.
  - Added the commands for the engines, the #3728 reproduction, and the verification arms, including how to build the head image from `pull/3774/head`.
  - Added how runs are checked.
  - The Results section still has no table: no script writes one into the README yet.
- `.github/workflows/ci.yml`: on push to main and on pull requests, `uv run --locked pytest` and `bash -n` on every tracked shell script. Both steps pass locally (117 tests).
- No new Docker setup. The cluster runs in Docker through kind, and the Go reproduction runs in Docker (`repro/engine-restart-window/go-test.Dockerfile`).

**Failed attempts**

- The first workflow used `astral-sh/setup-uv@v10`. setup-uv publishes no major-version tags since v8, so the reference cannot resolve. It is pinned to `v10.4.2` now. This was found before anything was pushed.

**Not verified**

- The workflow has not run on GitHub.
- The README's command that builds the head image from `pull/3774/head` was not run as written. The arms used an image built from the fork branch, which has since been deleted.

**Next**

1. Checkpoint 2 work: event replay and eviction in the harness, routing overhead versus fleet size, the blog post draft.

## 2026-12-07 — vllm-project/aibrix#3774 merged

**Done**

- #3774 was squash-merged into AIBrix main at 06:53Z as `4aa5a934b66793b067523d581860201c08f77dd2`, unchanged from head `c0aa8a82`; the commit message says `Fixes #3728`.
- CI ran after the review and passed: Go Lint and Unit Tests, Go Integration Tests, Installation E2E Tests, Installation Smoke / Helm, envoy-contracts, DCO and the docs build.
- Review: one maintainer approval with no requested changes. It ran `go test -race -tags=zmq ./pkg/kvevent/` at the head. It agreed with counting every container, sidecars included, and with comparing only containers that both updates report. On the bot's high-priority suggestion (treat a container status that appears or disappears as a restart), it noted that this would purge on a pod's first status update, with no case that needs it.
- Not resolved by the merge: the reply to the issue's open question on a supervisor restart inside a container, and to the point on a lost first event batch. Both were left out of the posted text.
- #3728 did not close on the merge, although GitHub listed #3774 as closing it; it was still open at 13:53Z and was closed as completed at 15:23Z.
- Fork cleanup: the fork's `main` fast-forwarded to upstream `1d3b1b00`, which contains `4aa5a934`; the fix branch deleted locally and on the fork.

**Next**

1. Correct the node-restart wording in `docs/design.md`, section 5.6.
2. Checkpoint 2 work: event replay and eviction in the harness, routing overhead versus fleet size, real engines on two small GPUs, an optimisation, the blog post draft.

## 2026-12-07 — Pull request for #3728 opened as vllm-project/aibrix#3774

**Done**

- Opened https://github.com/vllm-project/aibrix/pull/3774 from `<name>/bug_fix-kv-sync-in-place-restart` (head `c0aa8a82`, one commit, `pkg/kvevent/manager.go` +21/-2 and `pkg/kvevent/manager_update_subscription_test.go` +104). GitHub links it to #3728 as the issue it closes.
- The posted text is a short version of the checked text. Visible without opening folded blocks: about 4.4k characters, against 11.9k for the full version. Recent AIBrix pull requests that use the Verification template have bodies of 1.5k to 5.6k characters, and 36 of 40 drop the template's guidelines block, so it was dropped here too.
  - Kept: problem, change, the sidecar trade-off, the six-scenario table, the two controls, other checks, the untested environments, the unit-test command, the cluster setup (with the full engine manifest and kustomization), the reviewer script and both of its outputs, verbatim.
  - Left out, and ready as answers if asked: the conditions for a valid run, the 83 of 83 zero-score readings behind the 0/0 cells, the supervisor restart inside a container, a lost first event batch, the node restart that leaves the count at 0, and the pod recreated under the same name and IP.
- The node-restart case was narrowed while condensing: by the kubelet source (`calcRestartCountByLogDir`, the same in Kubernetes v1.31.8 and v1.32.0), the count stays 0 only if the container's log directory is also missing or empty; with `0.log` present it goes from 0 to 1 and the pod is purged. `docs/design.md`, section 5.6, still states the case without that condition.
- Before opening: upstream main at `265afa64` had not changed `pkg/kvevent` or `pkg/cache/kvcache` since `1ec8682d`, and the branch merged without conflicts. No other pull request referenced #3728.
- Checks right after opening: DCO passed; the docs build was pending; no Go CI run had started.
- Searched AIBrix pull requests for reviewers who could not reproduce a result: #3094 and #3382 were reviewed in a sandbox without real engines or a Docker daemon and merged on the author's measurements; in #3466 a claimed test failure did not reproduce and the text was corrected before merging.

**Next**

1. Answer review comments on #3774; each round in one push.
2. Correct the node-restart wording in `docs/design.md`, section 5.6.

## 2026-12-06 — The #3728 pull-request text checked against its evidence

**Done**

- Ran the steps for reviewers again on both images, H (`c0aa8a82`) at 20:27Z and B (`1ec8682d`) at 20:29Z; output in `runs/reviewer/20261206T2027*` and `20261206T2029*` (not committed). These two outputs are the ones in the pull-request text.
  - B: request 3 went to the restarted pod, scored 100, with `cached_tokens` 0; the `restarted; resetting` line came 1.9 s after its routing decision.
  - H: `Unsubscribed` while the pod was NotReady, then `Subscribed` and `Replayed 0 event batches from seq 0` when it was Ready; the restarted pod scored 0 on request 3.
  - In this H run `Unsubscribed` came within 2 s of NotReady (the script prints NotReady to the second), against 15 s and 43 s in the earlier runs. The pod had run for about 4 hours since its previous restart; that the kubelet's restart back-off had reset is a guess, not checked.
- Checked each statement of the pull-request text against the run files of the second run of both arms (`runs/arm-b2/`, `runs/arm-h2/`). Corrected:
  - Main routed at least one request to a restarted pod on stale entries in every run, not for every restarted pod: in the three StormService runs on main, the second restarted pod (`r8nvd`) held no prompt and was sent no request.
  - With the fix, 8 of the 9 restarted pods that no request reached have stale-score readings. The ninth, `fvcmk` in the StormService run with seed 1, held no prompt.
  - Load runs: on both images, 2 to 5 requests per run that were routed to the victim around `crictl stop` failed with 503 at the old container, before the new container started. With the fix, `Unsubscribed` came when the new container started, 33, 44 and 93 s after the stop. So `Unsubscribed` does not precede every request routed to the pod; it precedes every request routed to its new container, which is what the H log pattern checks (`log_pattern` in `harness/verify.py`).
  - Only one restart's pod updates were watched one by one (2026-12-02). The statement that `containerID` changed in the same update as `restartCount` rests on that one restart.
- `aibrix-runtime` is not only the name of the runtime sidecar that AIBrix's webhook injects (`pkg/webhook/sidecar_injection.go:34`). In the ModelClaim sample (`samples/modelclaim/warm-runtime-pool.yaml`) it is the pod's only container, and its agent starts the engines (`python/aibrix/aibrix/runtime/model_runtime.py`). Skipping containers of that name would miss those engines' restarts. Added to `docs/design.md`, section 5.6, as D1 (c), rejected; the decision stays D1 (a), every container. D3 (c) now names the one case that `containerID` would add: a node reboot that clears the container runtime's state (not reproduced).
- `repro/engine-restart-window/reviewer.sh`: corrected the prompt length in a comment (more than 768 tokens, since request 2 reuses six full blocks).

**Not verified**

- Whether ModelClaim pods use KV-event sync.
- `golangci-lint` and the new test at `-count=30` were not run again after 2026-12-05; the fork branch has not changed since.

**Next**

1. Push the fix branch to the fork and open the pull request.

## 2026-12-06 — Steps for reviewers of the #3728 fix, run on both images

**Done**

- `repro/engine-restart-window/reviewer.sh`: the cluster procedure of `docs/design.md`, section 5.7 ("Steps for reviewers"), for the pull request's text. What it does:
  - sends a new prompt twice;
  - stops the engine container of the pod that served it with `crictl stop` on its node;
  - once the pod is Ready, sends the prompt again.
- What it prints:
  - per request: the target pod, `cached_tokens` and the router's prefix-cache score for each pod;
  - the gateway's subscription, replay and publisher-reset lines for the restarted pod, in log order with the three routing decisions;
  - a result line.
- Run as written on each image, on the kind cluster of section 5.7:
  - two vLLM 0.34.0 CPU engines, `smollm2-135m`;
  - auto-blend on, `-vmodule=router=4,zmq_client=5`.
- Requests 1 and 2, on both images:
  - request 1 scored 0 on both pods, with `cached_tokens` 0, so the prompt was new;
  - request 2 went to the same pod, scored 100 there, with `cached_tokens` 768.
- `B` (`1ec8682d`, image ID `a6c1b6a8bc97`), 16:16Z:
  - request 3 went to the restarted pod, scored 100, with `cached_tokens` 0;
  - no `Unsubscribed` or `Subscribed` line for the pod;
  - the `restarted; resetting` line came 1.06 s after request 3's routing decision.
- `H` (`c0aa8a82`, image ID `6457fb84f862`), 16:18Z:
  - `Unsubscribed` came while the pod was NotReady, 43 s after it turned NotReady;
  - `Subscribed` and `Replayed 0 event batches from seq 0` came as it turned Ready;
  - on request 3 the restarted pod scored 0; the request went to the other pod, which also scored 0, with `cached_tokens` 0;
  - no reset line.
- Command: `KCTX=kind-aibrix-rf repro/engine-restart-window/reviewer.sh`, after `cluster/gateway-image.sh <tag>`. Output in `runs/reviewer/` (not committed).
- A first `H` run (16:14Z) gave the same result, with `Unsubscribed` 15 s after NotReady. It ran before a change to how the script stops its port-forward on exit.

**Found**

- **The delay before `Unsubscribed` varies.** From NotReady to `Unsubscribed` took 15 s at the container's third restart and 43 s at its fifth.
  - The line comes with the pod update that carries the new `restartCount`, sent when the new container starts.
  - The growing delay fits the kubelet's restart back-off. Not checked in the kubelet's log.
  - The pull request's expected output names the order of the lines, not their timing.

**Next**

1. Fetch upstream again; draft the pull request, with this procedure and its two outputs in its text.

## 2026-12-06 — Arms B and H of the #3728 verification, run again with the amended checks

**Done**

- Both arms of `docs/design.md`, section 5.7, run again with the amended harness (section 5.8, "Runs"):
  - harness commit `6528736`, with no change to `harness/` or `cluster/` during either arm, as every run row records;
  - the same kind cluster (one node; two vLLM 0.34.0 CPU engines, `smollm2-135m`; no GPU) and the same gateway images;
  - `B`: `aibrix/gateway-plugins:1ec8682d404d...`, image ID `a6c1b6a8bc97`; 2026-12-06 05:32Z to 06:49Z;
  - `H`: `aibrix/gateway-plugins:c0aa8a82577b...`, image ID `6457fb84f862`; 2026-12-06 06:49Z to 07:54Z.
- Each arm started from recreated engines: 24 runs in the order V1, V2, V4, V5, V6, V7, V8, V3, seeds 0 to 2.
- Command per arm: `uv run python -m harness.arm --gateway-image <tag> --out runs/arm-<b2|h2>`. The run files and each arm's full gateway log (`gateway-plugin-full.log`) are in `runs/arm-b2/` and `runs/arm-h2/` (not committed).
- All 48 runs are valid, with no problem recorded; none was repeated.

**Result.** The verification table, generated by

```
ls runs/arm-b2/2026*.jsonl runs/arm-h2/2026*.jsonl | xargs uv run python -m harness.summarize
```

The command also prints the per-scenario tables of section 4 and E1; section 5.7 does not use them.

| run file | scenario | gateway image | seed | valid | prefixes the faulted pod held | after-fault counts | requests without a routing record | on the faulted pod after its restart | stale / routed (restarted pods) | later repeats over / routed | stale scores | log pattern per faulted pod |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 20261206T053403Z-scenario-restart_container.jsonl | restart_container | 1ec8682d404d (a6c1b6a8bc97) | 0 | yes | j772j: 2 | match=7 over=1 under=0 skip=0 | 0 | j772j: match=3 over=1 under=0 skip=0 | 1/4 |  | 1/2 | j772j: B, resets 1 |
| 20261206T053653Z-scenario-restart_container.jsonl | restart_container | 1ec8682d404d (a6c1b6a8bc97) | 1 | yes | j772j: 1 | match=7 over=1 under=0 skip=0 | 0 | j772j: match=3 over=1 under=0 skip=0 | 1/4 |  | 1/1 | j772j: B, resets 1 |
| 20261206T054037Z-scenario-restart_container.jsonl | restart_container | 1ec8682d404d (a6c1b6a8bc97) | 2 | yes | j772j: 1 | match=7 over=1 under=0 skip=0 | 0 | j772j: match=3 over=1 under=0 skip=0 | 1/4 |  | 1/1 | j772j: B, resets 1 |
| 20261206T054233Z-scenario-crash_engine.jsonl | crash_engine | 1ec8682d404d (a6c1b6a8bc97) | 0 | yes | j772j: 1 | match=7 over=1 under=0 skip=0 | 0 | j772j: match=3 over=1 under=0 skip=0 | 1/4 |  | 1/1 | j772j: B, resets 1 |
| 20261206T054423Z-scenario-crash_engine.jsonl | crash_engine | 1ec8682d404d (a6c1b6a8bc97) | 1 | yes | j772j: 1 | match=7 over=1 under=0 skip=0 | 0 | j772j: match=3 over=1 under=0 skip=0 | 1/4 |  | 1/1 | j772j: B, resets 1 |
| 20261206T054653Z-scenario-crash_engine.jsonl | crash_engine | 1ec8682d404d (a6c1b6a8bc97) | 2 | yes | j772j: 1 | match=7 over=1 under=0 skip=0 | 0 | j772j: match=3 over=1 under=0 skip=0 | 1/4 |  | 1/1 | j772j: B, resets 1 |
| 20261206T055053Z-scenario-burst.jsonl | burst | 1ec8682d404d (a6c1b6a8bc97) | 0 | yes | l2n5p: 7 | match=5 over=7 under=0 skip=0 | 0 | l2n5p: match=0 over=7 under=0 skip=0 | 7/7 |  | 7/7 | l2n5p: B, resets 1 |
| 20261206T055223Z-scenario-burst.jsonl | burst | 1ec8682d404d (a6c1b6a8bc97) | 1 | yes | j772j: 10 | match=2 over=10 under=0 skip=0 | 0 | j772j: match=0 over=10 under=0 skip=0 | 10/10 |  | 10/10 | j772j: B, resets 1 |
| 20261206T055903Z-scenario-burst.jsonl | burst | 1ec8682d404d (a6c1b6a8bc97) | 2 | yes | l2n5p: 7 | match=5 over=7 under=0 skip=0 | 0 | l2n5p: match=0 over=7 under=0 skip=0 | 7/7 |  | 7/7 | l2n5p: B, resets 1 |
| 20261206T060052Z-scenario-idle.jsonl | idle | 1ec8682d404d (a6c1b6a8bc97) | 0 | yes | j772j: 6 | match=5 over=1 under=0 skip=0 | 0 | j772j: match=4 over=1 under=0 skip=0 | 1/5 |  | 1/6 | j772j: B, resets 1 |
| 20261206T061216Z-scenario-idle.jsonl | idle | 1ec8682d404d (a6c1b6a8bc97) | 1 | yes | j772j: 6 | match=5 over=1 under=0 skip=0 | 0 | j772j: match=2 over=1 under=0 skip=0 | 1/3 |  | 1/6 | j772j: B, resets 1 |
| 20261206T062237Z-scenario-idle.jsonl | idle | 1ec8682d404d (a6c1b6a8bc97) | 2 | yes | j772j: 7 | match=6 over=1 under=0 skip=0 | 0 | j772j: match=3 over=1 under=0 skip=0 | 1/4 |  | 1/7 | j772j: B, resets 1 |
| 20261206T062910Z-scenario-load.jsonl | load 2.0/s | 1ec8682d404d (a6c1b6a8bc97) | 0 | yes | l2n5p: 7 | match=121 over=2 under=0 skip=105 | 104 (0 on faulted pods) | l2n5p: match=12 over=2 under=0 skip=0 | 2/2 | 0/12 | 3/7 | l2n5p: B, resets 1 |
| 20261206T063148Z-scenario-load.jsonl | load 2.0/s | 1ec8682d404d (a6c1b6a8bc97) | 1 | yes | l2n5p: 8 | match=120 over=3 under=0 skip=130 | 129 (0 on faulted pods) | l2n5p: match=21 over=3 under=0 skip=0 | 3/3 | 0/21 | 3/8 | l2n5p: B, resets 1 |
| 20261206T063438Z-scenario-load.jsonl | load 2.0/s | 1ec8682d404d (a6c1b6a8bc97) | 2 | yes | l2n5p: 9 | match=122 over=3 under=0 skip=153 | 152 (0 on faulted pods) | l2n5p: match=24 over=3 under=0 skip=0 | 3/3 | 0/24 | 4/9 | l2n5p: B, resets 1 |
| 20261206T063739Z-scenario-pause_engine.jsonl | pause_engine | 1ec8682d404d (a6c1b6a8bc97) | 0 | yes | j772j: 2 | match=8 over=0 under=0 skip=0 | 0 | j772j: match=8 over=0 under=0 skip=0 |  |  |  | j772j: none |
| 20261206T063812Z-scenario-pause_engine.jsonl | pause_engine | 1ec8682d404d (a6c1b6a8bc97) | 1 | yes | j772j: 2 | match=8 over=0 under=0 skip=0 | 0 | j772j: match=8 over=0 under=0 skip=0 |  |  |  | j772j: none |
| 20261206T063843Z-scenario-pause_engine.jsonl | pause_engine | 1ec8682d404d (a6c1b6a8bc97) | 2 | yes | j772j: 2 | match=8 over=0 under=0 skip=0 | 0 | j772j: match=8 over=0 under=0 skip=0 |  |  |  | j772j: none |
| 20261206T064006Z-scenario-restart_container.jsonl | restart_container [sidecar] | 1ec8682d404d (a6c1b6a8bc97) | 0 | yes | 9s5vr: 2 | match=8 over=0 under=0 skip=0 | 0 | 9s5vr: match=8 over=0 under=0 skip=0 |  |  |  | 9s5vr: none |
| 20261206T064028Z-scenario-restart_container.jsonl | restart_container [sidecar] | 1ec8682d404d (a6c1b6a8bc97) | 1 | yes | 9s5vr: 2 | match=8 over=0 under=0 skip=0 | 0 | 9s5vr: match=8 over=0 under=0 skip=0 |  |  |  | 9s5vr: none |
| 20261206T064058Z-scenario-restart_container.jsonl | restart_container [sidecar] | 1ec8682d404d (a6c1b6a8bc97) | 2 | yes | 9s5vr: 2 | match=8 over=0 under=0 skip=0 | 0 | 9s5vr: match=8 over=0 under=0 skip=0 |  |  |  | 9s5vr: none |
| 20261206T064359Z-scenario-inplace_image_update.jsonl | inplace_image_update | 1ec8682d404d (a6c1b6a8bc97) | 0 | yes | 8nsck: 2; r8nvd: 0 | match=7 over=1 under=0 skip=0 | 0 | 8nsck: match=7 over=1 under=0 skip=0; r8nvd: match=0 over=0 under=0 skip=0 | 1/8 |  | 1/2 | 8nsck: B, resets 1; r8nvd: none |
| 20261206T064534Z-scenario-inplace_image_update.jsonl | inplace_image_update | 1ec8682d404d (a6c1b6a8bc97) | 1 | yes | 8nsck: 2; r8nvd: 0 | match=7 over=1 under=0 skip=0 | 0 | 8nsck: match=7 over=1 under=0 skip=0; r8nvd: match=0 over=0 under=0 skip=0 | 1/8 |  | 1/2 | 8nsck: B, resets 1; r8nvd: none |
| 20261206T064713Z-scenario-inplace_image_update.jsonl | inplace_image_update | 1ec8682d404d (a6c1b6a8bc97) | 2 | yes | 8nsck: 2; r8nvd: 0 | match=7 over=1 under=0 skip=0 | 0 | 8nsck: match=7 over=1 under=0 skip=0; r8nvd: match=0 over=0 under=0 skip=0 | 1/8 |  | 1/2 | 8nsck: B, resets 1; r8nvd: none |
| 20261206T065054Z-scenario-restart_container.jsonl | restart_container | c0aa8a82577b (6457fb84f862) | 0 | yes | fvmnq: 1 | match=8 over=0 under=0 skip=0 | 0 | fvmnq: match=0 over=0 under=0 skip=0 | 0/0 |  | 0/1 | fvmnq: H (no request routed to it), replayed 0 |
| 20261206T065159Z-scenario-restart_container.jsonl | restart_container | c0aa8a82577b (6457fb84f862) | 1 | yes | h4n2j: 2 | match=8 over=0 under=0 skip=0 | 0 | h4n2j: match=4 over=0 under=0 skip=0 | 0/4 |  | 0/2 | h4n2j: H, replayed 0 |
| 20261206T065304Z-scenario-restart_container.jsonl | restart_container | c0aa8a82577b (6457fb84f862) | 2 | yes | fvmnq: 1 | match=8 over=0 under=0 skip=0 | 0 | fvmnq: match=0 over=0 under=0 skip=0 | 0/0 |  | 0/1 | fvmnq: H (no request routed to it), replayed 0 |
| 20261206T065429Z-scenario-crash_engine.jsonl | crash_engine | c0aa8a82577b (6457fb84f862) | 0 | yes | h4n2j: 2 | match=8 over=0 under=0 skip=0 | 0 | h4n2j: match=4 over=0 under=0 skip=0 | 0/4 |  | 0/2 | h4n2j: H, replayed 0 |
| 20261206T065555Z-scenario-crash_engine.jsonl | crash_engine | c0aa8a82577b (6457fb84f862) | 1 | yes | h4n2j: 1 | match=8 over=0 under=0 skip=0 | 0 | h4n2j: match=0 over=0 under=0 skip=0 | 0/0 |  | 0/1 | h4n2j: H (no request routed to it), replayed 0 |
| 20261206T065728Z-scenario-crash_engine.jsonl | crash_engine | c0aa8a82577b (6457fb84f862) | 2 | yes | fvmnq: 2 | match=8 over=0 under=0 skip=0 | 0 | fvmnq: match=4 over=0 under=0 skip=0 | 0/4 |  | 0/2 | fvmnq: H, replayed 0 |
| 20261206T065855Z-scenario-burst.jsonl | burst | c0aa8a82577b (6457fb84f862) | 0 | yes | h4n2j: 7 | match=12 over=0 under=0 skip=0 | 0 | h4n2j: match=2 over=0 under=0 skip=0 | 0/2 |  | 0/7 | h4n2j: H, replayed 0 |
| 20261206T070104Z-scenario-burst.jsonl | burst | c0aa8a82577b (6457fb84f862) | 1 | yes | fvmnq: 10 | match=12 over=0 under=0 skip=0 | 0 | fvmnq: match=5 over=0 under=0 skip=0 | 0/5 |  | 0/10 | fvmnq: H, replayed 0 |
| 20261206T070314Z-scenario-burst.jsonl | burst | c0aa8a82577b (6457fb84f862) | 2 | yes | fvmnq: 7 | match=12 over=0 under=0 skip=0 | 0 | fvmnq: match=1 over=0 under=0 skip=0 | 0/1 |  | 0/7 | fvmnq: H, replayed 0 |
| 20261206T070602Z-scenario-idle.jsonl | idle | c0aa8a82577b (6457fb84f862) | 0 | yes | fvmnq: 10 | match=10 over=0 under=0 skip=0 | 0 | fvmnq: match=5 over=0 under=0 skip=0 | 0/5 |  | 0/10 | fvmnq: H, replayed 0 |
| 20261206T071514Z-scenario-idle.jsonl | idle | c0aa8a82577b (6457fb84f862) | 1 | yes | fvmnq: 7 | match=7 over=0 under=0 skip=0 | 0 | fvmnq: match=4 over=0 under=0 skip=0 | 0/4 |  | 0/7 | fvmnq: H, replayed 0 |
| 20261206T072510Z-scenario-idle.jsonl | idle | c0aa8a82577b (6457fb84f862) | 2 | yes | fvmnq: 6 | match=6 over=0 under=0 skip=0 | 0 | fvmnq: match=2 over=0 under=0 skip=0 | 0/2 |  | 0/6 | fvmnq: H, replayed 0 |
| 20261206T073146Z-scenario-load.jsonl | load 2.0/s | c0aa8a82577b (6457fb84f862) | 0 | yes | fvmnq: 6 | match=121 over=0 under=0 skip=177 | 175 (0 on faulted pods) | fvmnq: match=0 over=0 under=0 skip=0 | 0/0 | 0/0 | 0/6 | fvmnq: H (no request routed to it), replayed 0 |
| 20261206T073457Z-scenario-load.jsonl | load 2.0/s | c0aa8a82577b (6457fb84f862) | 1 | yes | fvmnq: 7 | match=124 over=0 under=0 skip=194 | 193 (0 on faulted pods) | fvmnq: match=0 over=0 under=0 skip=0 | 0/0 | 0/0 | 0/7 | fvmnq: H (no request routed to it), replayed 0 |
| 20261206T073819Z-scenario-load.jsonl | load 2.0/s | c0aa8a82577b (6457fb84f862) | 2 | yes | fvmnq: 8 | match=123 over=0 under=0 skip=290 | 289 (0 on faulted pods) | fvmnq: match=0 over=0 under=0 skip=0 | 0/0 | 0/0 | 0/8 | fvmnq: H (no request routed to it), replayed 0 |
| 20261206T074228Z-scenario-pause_engine.jsonl | pause_engine | c0aa8a82577b (6457fb84f862) | 0 | yes | fvmnq: 2 | match=8 over=0 under=0 skip=0 | 0 | fvmnq: match=8 over=0 under=0 skip=0 |  |  |  | fvmnq: none |
| 20261206T074303Z-scenario-pause_engine.jsonl | pause_engine | c0aa8a82577b (6457fb84f862) | 1 | yes | fvmnq: 2 | match=8 over=0 under=0 skip=0 | 0 | fvmnq: match=8 over=0 under=0 skip=0 |  |  |  | fvmnq: none |
| 20261206T074339Z-scenario-pause_engine.jsonl | pause_engine | c0aa8a82577b (6457fb84f862) | 2 | yes | fvmnq: 2 | match=8 over=0 under=0 skip=0 | 0 | fvmnq: match=8 over=0 under=0 skip=0 |  |  |  | fvmnq: none |
| 20261206T074502Z-scenario-restart_container.jsonl | restart_container [sidecar] | c0aa8a82577b (6457fb84f862) | 0 | yes | ctcpc: 2 | match=8 over=0 under=0 skip=0 | 0 | ctcpc: match=8 over=0 under=0 skip=0 |  |  |  | ctcpc: H, replayed 6 |
| 20261206T074525Z-scenario-restart_container.jsonl | restart_container [sidecar] | c0aa8a82577b (6457fb84f862) | 1 | yes | ctcpc: 2 | match=8 over=0 under=0 skip=0 | 0 | ctcpc: match=8 over=0 under=0 skip=0 |  |  |  | ctcpc: H, replayed 10 |
| 20261206T074557Z-scenario-restart_container.jsonl | restart_container [sidecar] | c0aa8a82577b (6457fb84f862) | 2 | yes | ctcpc: 2 | match=8 over=0 under=0 skip=0 | 0 | ctcpc: match=8 over=0 under=0 skip=0 |  |  |  | ctcpc: H, replayed 14 |
| 20261206T074900Z-scenario-inplace_image_update.jsonl | inplace_image_update | c0aa8a82577b (6457fb84f862) | 0 | yes | fvcmk: 1; nn2qr: 1 | match=8 over=0 under=0 skip=0 | 0 | fvcmk: match=0 over=0 under=0 skip=0; nn2qr: match=8 over=0 under=0 skip=0 | 0/8 |  | 0/2 | fvcmk: H (no request routed to it), replayed 0; nn2qr: H, replayed 0 |
| 20261206T075034Z-scenario-inplace_image_update.jsonl | inplace_image_update | c0aa8a82577b (6457fb84f862) | 1 | yes | fvcmk: 0; nn2qr: 2 | match=8 over=0 under=0 skip=0 | 0 | fvcmk: match=0 over=0 under=0 skip=0; nn2qr: match=8 over=0 under=0 skip=0 | 0/8 |  | 0/2 | fvcmk: H (no request routed to it), replayed 0; nn2qr: H, replayed 0 |
| 20261206T075215Z-scenario-inplace_image_update.jsonl | inplace_image_update | c0aa8a82577b (6457fb84f862) | 2 | yes | fvcmk: 0; nn2qr: 2 | match=8 over=0 under=0 skip=0 | 0 | fvcmk: match=8 over=0 under=0 skip=0; nn2qr: match=0 over=0 under=0 skip=0 | 0/8 |  | 0/2 | fvcmk: H, replayed 0; nn2qr: H (no request routed to it), replayed 0 |

**Against the pass criterion of section 5.7**, read from the table:

- V1 to V6, `H`:
  - no stale request in any run, and no stale score above 0;
  - the `H` pattern for every faulted pod, with no reset line.
  - In nine runs, one restarted pod got no request after its restart: V1 seeds 0 and 2, V2 seed 1, all three V6 runs, and one of the two pods in each V3 run. There the evidence is the log pattern and the stale scores.
- V1 to V6, `B`: at least one stale request and the `B` pattern in every run.
  - V1 and V2: 1 of 4 in each run.
  - V3: 1 of 8.
  - V4: 7/7, 10/10 and 7/7.
  - V5: 1/5, 1/3 and 1/4.
  - V6: 2/2, 3/3 and 3/3, with no later repeat over.
- No under-estimate in either arm.
- V7, both arms: no `Unsubscribed` line, and 8 of 8 requests after the flap match.
- V8:
  - `H`: `Unsubscribed`, `Subscribed` and `Replayed`, with N = 6, 10 and 14, and 8 of 8 requests match.
  - `B`: none of these lines, and 8 of 8 requests match.
  - No under-estimate on the sidecar pod in `H`, so D1 (a) shows no cost here.
- The unit-test and lint items of the criterion are those of the 2026-12-05 entry, not run again.
- The first arms (2026-12-05) gave the same verdict.

**Found**

- **`H` V6: no request reached the restarted pod in the 60 s after Ready**, in all three runs, as in the first `H` arm.
  - During the restart the other pod served every request and cached its prefixes.
  - After Ready, the routing records score that pod 100 and the restarted pod 0, with equal outstanding requests, so the blend keeps choosing it.
  - In `B` the restarted pod got 13, 23 and 25 requests in that window: its stale entries still scored it.
- **`B` V3: one restarted pod shows no pattern.** One of the two restarted pods held no prefix and got no request after the restart, so it shows pattern `none`.
  - Without earlier traffic the sequence-0 reset does not fire (`zmq_client.go:405`).
  - The other pod shows `B` in each run.
  - In the first `B` arm, two of three runs had traffic on both pods.
- **"Reset missing: yes" in the load table** for `B` V6 seed 0 and `H` V6 seeds 0 and 2. It comes from the old engine's last batch, logged 9 to 22 ms after the injection, as found on 2026-12-05.
- **Requests without a routing record.**
  - V6 only: 104, 129 and 152 in `B`; 175, 193 and 289 in `H`.
  - None reached a faulted pod after its boundary.
- **The verdict is not computed.** It is read from the table; no script applies the pass criterion.

**Next**

1. ~~Run the reviewer procedure of section 5.7 on both images~~ (done, entry above); fetch upstream again; draft the pull request.

## 2026-12-06 — The amended run checks: tests that pin them, and R6 revised

**Found in the amended checks** (`docs/design.md`, section 5.8)

- **Recomputation.** Recomputed over the 48 stored runs with their stored gateway lines and end snapshots, the amended checks change only the rows section 5.8 names. They raise no error, also on 3,000 generated record shapes with fields missing or None.
- **Tests that did not pin the rules.** Several amended rules could be implemented wrongly with every test still passing, for example:
  - the held prefixes taken from the last warm holder;
  - requests ordered by index rather than by routing time;
  - a request timed by its send time before its routing record;
  - the verification ignoring a first request without a time.

  Thirteen such wrong implementations were made in a copy of the harness; each now fails at least one test.
- **A gap in R6 as first decided.** It left out the prefixes the gateway adds for a pod at routing time from requests that failed, or that were routed between the injection and the boundary. In `B` V6 seed 0, request 46 (prefix 10) reached the victim 2.5 s after the injection and failed with 503.
- **The recorded commit.** The run row's "changed" flag for the harness commit turned on for any tracked change, `WORKLOG.md` included.

**Decisions** (section 5.8)

- R6 revised to (c): the held prefixes are those of every request routed to the pod before its boundary, of any status.

**Done**

- `harness/verify.py`: R6 as revised. The verification also counts how many requests after a failed one were over, and `harness/summarize.py` shows it.
- `harness/replay.py`: the changed flag covers `harness/` and `cluster/` only, new files included.
- Tests: 117, all passing (`uv run --group dev pytest`).
- Read back over the 48 stored runs, as a check of the code and not a result:
  - `B` V6 seed 0 gains one stale-score reading (prefix 10, score 0);
  - `B` V6 seed 1 changes as before;
  - every run stays valid.

**Next**

1. ~~Run both arms again (section 5.8, "Runs"); then add the table to this log~~ (done, in the entry above).

## 2026-12-05 — The #3728 fix; arms B and H of its verification

**Done**

- The fix, in the fork clone `../aibrix`, branch `<name>/bug_fix-kv-sync-in-place-restart`: commit `c0aa8a82577b` (`H`) on upstream main `1ec8682d404d` (`B`). It changes `pkg/kvevent/manager.go` and its test file only.
  - `isSamePod` now also compares the `restartCount` of each container that both pod updates report, matched by name. A container that restarts in place keeps the pod and its IP, so the old check (IP only) let `OnPodUpdate` keep the restarted engine's prefixes.
  - Decisions of `docs/design.md`, section 5.6: every container counts (D1 a), any change counts, a drop to 0 included (D3 a), and a container is compared only when both updates carry its status (D4 a). The pod UID is not compared (D2 a).
- `TestManagerPodUpdateContainerRestart`, five cases through `OnPodUpdate`: an engine restart in place, a readiness flap without a restart, a restart of another container, a count reset to 0, and container statuses that appear for the first time. The first, third and fourth expect a purge, an unsubscribe and a new subscription; the other two expect none.
- Checks of `H` (Docker, `golang:1.22` with libzmq, from `git archive c0aa8a82`):
  - `gofmt -l`, `go vet -tags=zmq ./pkg/kvevent/` and `git diff --check 1ec8682d c0aa8a82` report nothing;
  - `go test -tags=zmq ./pkg/kvevent/... ./pkg/cache/... -count=1` (what `make test-zmq` runs): four packages ok;
  - `go test -race -tags=zmq ./pkg/kvevent/... -count=1`: ok; the new test alone with `-race -count=30`: ok.
  - `golangci-lint` v2.13.1 (the Makefile's version) with `--build-tags=zmq`: 0 issues.
- `B` with `H`'s test file copied in: the in-place restart, other-container and reset cases fail on the purge assertion (`purges = []`); the readiness-flap and first-statuses cases pass.
- Mutations of `isSamePod`, each run against the package's tests: IP only (as `B`), only an increase counts, only the first container counts, a missing status read as 0, the whole status list compared, the IP check dropped, and every update treated as a new pod. Each fails at least one test.
- Arms `B` and `H` of section 5.7 on the kind cluster, each started from recreated engines, 24 runs each in the order V1, V2, V4, V5, V6, V7, V8, V3 with seeds 0 to 2:
  - `B`: `aibrix/gateway-plugins:1ec8682d404d...`, image ID `a6c1b6a8bc97`; 2026-12-04 22:51Z to 2026-12-05 00:13Z.
  - `H`: `aibrix/gateway-plugins:c0aa8a82577b...`, image ID `6457fb84f862`; 2026-12-06 01:14Z to 02:17Z.
  - Command: `uv run python -m harness.arm --gateway-image <tag> --out runs/arm-<b|h>`. Every run passed the validity checks of section 5.7, so no run was repeated. Run files in `runs/arm-b/` and `runs/arm-h/` (not committed).

**Found**

- The first version of the first-statuses case gave the engine `restartCount` 0. Then dropping `ok &&` from the comparison, so that a container missing from the earlier update reads as 0, failed no test. With the count at 1 that mutation fails the case.
- CI runs `make lint` without build tags. Every file of `pkg/kvevent` carries the `zmq` tag, so `golangci-lint` without tags finds no Go files there: CI does not lint the package.
- In one `H` load run (seed 2) the load table's "victim's first batch after restart" shows `processed 90`. That batch was logged 51 ms after `crictl stop` and before the new container started: the old engine's last batch. That column (from E1) counts from the injection, not from the container's start as section 5.7 now does. Section 5.7 does not use it.

**Found in the run checks** (`docs/design.md`, section 5.8)

- The run files keep what the checks read. Recomputed from them, all 48 verification rows equal the stored ones.
- **Two gateway behaviours the checks did not account for:**
  - When one candidate pod is left, the gateway routes without scoring and logs no routing record (`selectTargetPod`, `gateway.go`).
  - On every path, it adds a request's prefix to the target pod when it routes the request, failed requests included (`router.go:408`; `prefixcache/router.go:587-608`).
- **Requests without a routing record.** 1,088 requests, all in V6, have none. Two of them reached the restarted pod after it was Ready (`B` V6 seed 1), because the load-imbalance gate left one pod. The checks drop such requests, so the stale count took a repeat as the first request for its prefix: 2 stale of 3 instead of 2 of 2 and one unclassified.
- **The restart boundary.** It is `startedAt` in whole seconds, and lies up to a second before the container's start: 0.40 s before the injection in `B` V1 seed 0. No request to a faulted pod fell into that second.
- **Proposed amendments.** Seven amendments, R1 to R7, are proposed in section 5.8. Recomputed outside the harness, they change that one row and no pass or fail. No run is repeated.

**Decisions** (`docs/design.md`, section 5.8)

- R1 to R7, option (a) each:
  - requests on a faulted pod without a routing record, and failed ones, count as unclassified;
  - an engine's restart starts one second after its `startedAt`;
  - the table shows unclassified and skipped requests and requests without a record;
  - burst, idle and load also require warm routing records that match;
  - stale scores read every prefix a pod served before the fault;
  - every run checks the gateway's configuration.
- Both arms are run again with the amended harness, into `runs/arm-b2/` and `runs/arm-h2/`, rather than recomputed from the stored runs: the rows written at run time are the table's only source.

**Harness amended** (section 5.8)

- `harness/verify.py`:
  - R1, R2: requests on faulted pods are counted whatever their status and routing record;
  - R3: the one-second boundary;
  - R5, R7: the warm-record and configuration checks;
  - R6: the held prefixes.
- `harness/summarize.py`: R4.
- `harness/arm.py`: the configuration check is shared with every run.
- Tests: 106, all passing (`uv run --group dev pytest`). The new tests also cover a reset line under the fix and the order of an arm's runs.
- Read back over the 48 stored runs, the amended checks change only `B` V6 seed 1, as expected, and every run stays valid. This is a check of the code, not a result.
- **Logs kept.** The `H` gateway's full log is kept with the run files (`runs/arm-h/gateway-plugin-full.log`); `B`'s went with its pod.

**Not done**

- The A/B table from `harness.summarize` and its reading against the pass criterion of section 5.7. Both wait until the run checks they come from (`harness/verify.py`, `harness/faults.py`, `harness/scenario.py`, `harness/arm.py`) are confirmed, with the amendments of section 5.8 decided.
- The reviewer procedure of section 5.7, run on each image; the pull-request text.

**Next**

1. ~~Decide R1 to R7 (section 5.8)~~ (decided, above); ~~put them in the harness, with tests~~ (done, above); run both arms again; then add the table to this log.
2. Run the reviewer procedure on both images; fetch upstream again; draft the pull request.

## 2026-12-04 — Harness checks for verifying the #3728 fix

**Done**

- `harness/verify.py`: the run checks of `docs/design.md`, section 5.7. Every scenario now appends a verification row to its run file:
  - validity: the scenario's own checks; the gateway runs the image of the arm the run states and stays the same pod; the fault restarted what it should and nothing else; no system pod restarted;
  - stale requests, stale scores, and the log pattern per faulted pod.
  - `harness.summarize` prints one row per run with the gateway image.
- `harness/faults.py`:
  - `crash_engine`: SIGKILL of `VLLM::EngineCore`;
  - `pause_engine`: SIGSTOP of the container's PID 1 from the node until the pod is NotReady, then SIGCONT;
  - `restart_container` takes the container to restart (`--fault-container`, for a sidecar);
  - every restart records the new container's `startedAt`.
- `harness/cluster.py`: the gateway's image and image ID in each run row; a snapshot of the engine containers, the system pods and the gateway at the start and end of a run.
- `cluster/vllm-sidecar` (the engines with a `busybox` sidecar) and `cluster/gateway-image.sh` (run the gateway from a given image tag).
- Unit tests: 92, all passing (`uv run --group dev pytest`).

**Smoke runs** (not results)

- Setup: gateway `cluster/aibrix-kvsync-blend-v5` with `aibrix/gateway-plugins:1ec8682d404d...` (image ID `a6c1b6a8bc97`); the two vLLM CPU engines. Run files in `runs/smoke/` (not committed).
- Nine runs, all valid: `crash_engine`, `pause_engine`, `burst`, `idle` (30 s), `load` (30 s after Ready), a sidecar restart; then `restart_container`, `pause_engine` and `load` again after the corrections below.
- Every engine restart showed the pattern of main: no `Unsubscribed` or `Subscribed` line for the restarted pod, a publisher reset after the first request routed to it, and 1 to 7 stale requests.
- The pause and the sidecar restart logged no subscription line for their pod, and every request after them matched.
- `pause_engine`: the pod turned NotReady about 12 s after SIGSTOP and Ready again within 0.2 s of SIGCONT; `restartCount` and container ID unchanged. The readiness probe that was waiting on the stopped server got its answer at SIGCONT.
- The sidecar restart took 2.3 s from `crictl stop` to Ready.

**Corrections after the first smoke runs**

- In a load run the gateway routed a request to the victim 0.17 s after `crictl stop`. It failed with 503, and on main `1ec8682d` such a 503 carries the `target-pod` header and a routing record.
  - Counted from the injection, it was the first request routed to the restarted pod. With the fix that would fail the head's log pattern (its `Unsubscribed` line comes later), and, had the old engine served it, it could hide a stale request in V6's first-per-prefix count.
  - Requests now count from the restarted container's `startedAt` (`docs/design.md`, section 5.7, amendment 1).
- The checks now also require the run to state its arm (`--gateway-image`) and the gateway to run that image, and require the `Replayed` line to start at seq 0.
- Stale scores read the restarted pod's score for its old prefixes on requests routed anywhere, so a run in which no request reached the restarted pod still shows the index.
- A failed verification is recorded as an invalid run instead of stopping the scenario. A paused engine is resumed on SIGTERM or SIGHUP, and the resume is retried.
- The load summary's `routed_to_victim_before_reset` now counts only successful requests. It had included the 503s above (4 of 5 in the first smoke load run).

**Cluster**

- While another workload ran in the same Docker Desktop VM (about 1.3 GiB), the VM's available memory fell to 379 MiB (memory pressure "some" avg10 82%). The API server stopped answering for more than 80 s, and most system pods and the mocked engines restarted; the vLLM engines did not. The cluster recovered once that workload was stopped.
- The restarts of the entry "#3728 accepted; the design of its fix" (2026-12-04, "Cluster") looked the same. Whether they had the same cause is not known.

**Not done**

- Arms `B` and `H` of section 5.7, and the fix.
- ~~The amendments to section 5.7 are not confirmed.~~ Decided the same day.

**Next**

1. ~~Confirm the amendments to section 5.7~~ (decided, `docs/design.md`, section 5.7), then run arm `B`.
2. The fix in the fork with the tests of section 5.6, then arm `H`.

## 2026-12-04 — Cluster rebuilt at the pull request's base

**Done**

- The fork clone `../aibrix` has the branch `<name>/bug_fix-kv-sync-in-place-restart` at upstream main `1ec8682d404d` (`B`), with no changes. Local and fork `main` stay at `5eb34877`.
- `cluster/up.sh` now pins `1ec8682d404d`. `config/default` and the mock app (`development/app`) are unchanged since `5eb34877`, so the local overlays apply as before.
- The kind cluster was deleted and created again (`cluster/down.sh`, `cluster/up.sh`, `cluster/vllm/up.sh`; `kindest/node:v1.32.0`):
  - images `aibrix/controller-manager` and `aibrix/gateway-plugins` built from `1ec8682d404d`; the gateway pod runs image ID `sha256:a6c1b6a8bc97...`;
  - Envoy Gateway v1.9.4 runs on the node; its images have arm64 builds;
  - `cluster/smoke.sh`: HTTP 200 from a mocked engine through the gateway;
  - the gateway subscribed to both vLLM engines, and the startup replay returned 0 batches from sequence 0 for each.
- A smoke replay (`uv run python -m harness.replay --out runs/smoke`, seed 0, 12 requests, gateway as `cluster/aibrix-kvsync`): 12 match, 0 over, 0 under. A check of the setup, not a result.

**Next**

1. ~~The harness changes listed in `docs/design.md`, section 5.7, checked with smoke runs.~~ Done (entry above).

## 2026-12-04 — The cluster verification of the #3728 fix

**Done**

- The verification protocol for the fix is in `docs/design.md`, section 5.7:
  - two gateway images on one kind cluster: `B`, the commit the pull-request branch starts from, and `H`, `B` plus the fix. Everything else is installed from `B`;
  - eight scenarios, three runs per scenario and image: the issue's sequential, burst, idle and load cases; the three in-place restart triggers named on the issue (container stop, engine crash, StormService image change); a readiness flap without a restart; a sidecar restart;
  - what makes a run valid, what counts as stale, the pass criterion per scenario, and the harness changes the runs need.

**Found while writing it**

- Run files record the HEAD of the `../aibrix` checkout (`aibrix_commit`, `harness/replay.py`), not the gateway image that runs. With two gateway images on one cluster that would mislabel runs. The run files are to record the gateway pod's image and image ID.
- Upstream main `1ec8682d` against the pin `5eb34877`:
  - `pkg/kvevent`, `pkg/cache/kvcache` and `pkg/utils/syncprefixcacheindexer` are unchanged;
  - Envoy Gateway moved from v1.2.8 to v1.9.4 and Envoy from v1.33.2 to v1.39.6 (#3516); the gateway's policies use `targetRefs` instead of `targetRef`;
  - `algorithms/router.go` changed (#3724) and `prefixcache/preble.go` (#3712). The log lines the harness parses have the same text, and the parser does not depend on line numbers;
  - the Makefile builds the gateway from the package `./cmd/plugins` (#3655);
  - upstream's installation tests run on `kindest/node:v1.34.11`; the local cluster uses v1.32.0.
- `pkg/kvevent` is built only with the `zmq` tag, which only the gateway image uses (`Makefile:252`, `build/container/Dockerfile.gateway:47`). So the gateway image is the only difference between the two arms.
- By reading, a restart looks different in the gateway's log with the fix:
  - `Unsubscribed` when the update with the new `restartCount` arrives, and `Subscribed` and `Replayed N event batches from seq 0` once the pod is Ready;
  - no `restarted; resetting` line, because the new client starts at sequence -1 (`zmq_client.go:405`).
  - A replay that applies sequence 0 before the same batch arrives live would still log a reset. It would clear only the new client's entries. Not run.
- In the load scenario, a later request for the same prefix can be over while the request before it is still running, without any stale state. There the stale count takes only the first request per prefix routed to the restarted pod.
- AIBrix has no KV-sync suite under `test/e2e` (`test/kv-event-sync-e2e.rst`). For level T3, `AGENTS.md` also accepts a reproducible scenario run against a cluster with the change deployed.

**Decisions** (`docs/design.md`, section 5.7)

- The fix is verified on one cluster against a gateway image built from its base commit, under AIBrix's default routing, with the eight scenarios and the pass criterion of section 5.7.

**Not done**

- No harness change, no cluster run, no fix. The cluster still runs `5eb34877`.

**Next**

1. ~~Move the harness pin to `B` (upstream main when the branch is cut; `1ec8682d` now) and rebuild the cluster from scratch. Envoy Gateway v1.9.4 has not been run on the local kind node.~~ Done (entry above).
2. The harness changes listed in section 5.7, checked with smoke runs.
3. Branch from `B` in the fork clone, and implement the fix with the tests of section 5.6.
4. Arm `B`, then arm `H`; the table; the pull-request text.

## 2026-12-04 — #3728 accepted; the design of its fix

**On the issue**

- 03:13Z: another contributor offered to take the fix, comparing `pod.UID` and each container's `RestartCount` in `isSamePod`, and asked whether a sidecar restart should also purge.
- 03:47Z: a comment asked to take the fix. It said the unit test from the issue still fails on main `1ec8682d`, and described the planned cluster verification: the same in-place restarts, with the gateway built from main and from the pull request.
- 04:47Z: labelled `triage/accepted` and assigned to the issue's author. The maintainer asked for testing after the fix, showing that the described scenarios no longer occur, and for reproduction steps a reviewer can follow.

**Checks**

- `repro/engine-restart-window/run-unit-test.sh` against a worktree at upstream main `1ec8682d`: `TestReproEngineRestartInPlacePurgesPrefixes` fails for the expected reason (`purges = []`). `pkg/kvevent` and `pkg/cache/kvcache` are unchanged between `5eb34877` and `1ec8682d`.
- AIBrix's rules, re-read on 2026-12-04 (`CONTRIBUTING.md`, `.github/PULL_REQUEST_TEMPLATE.md` and `AGENTS.md`, last changed by #3685 on 2026-12-01): an external pull request that changes routing needs live-cluster evidence for the changed scenario (level T3 in `AGENTS.md`). Kind qualifies, with the engine or GPU the scenario depends on. AIBrix has no KV-sync suite under `test/e2e` (`test/kv-event-sync-e2e.rst`, rewritten in #3737).
- Precedent: #3730 gave its cluster evidence with `vllm/vllm-openai-cpu:v0.34.0` on kind. It was closed for a reason unrelated to the engine: the maintainer questioned the issue's scenario.

**Reading for the fix** (AIBrix `5eb34877`, vLLM 0.34.0, client-go and `k8s.io/api` v0.31.8)

- When `isSamePod` returns false, `OnPodUpdate` unsubscribes, purges, and subscribes again once the pod is Ready (`pkg/kvevent/manager.go:221-265`). `isSamePod` has no other caller.
- A new subscription asks for a replay from sequence 0 (`pkg/cache/kvcache/zmq_client.go:196-201`). vLLM keeps the last 10,000 batches for replay (`buffer_steps`, `vllm/config/kv_events.py`).
- client-go delivers an object whose key is already in the informer's store as an update (`processDeltas`, `tools/cache/controller.go`). A pod recreated under the same name during a watch gap therefore reaches `OnPodUpdate` as one update.
- `restartCount` "may be reset to 0" after a node restart (`ContainerStatus`, `core/v1/types.go`).
- `trtllm_server_info.go` keys on the pod UID, the address and every container's `restartCount`.

**Decisions** (`docs/design.md`)

- Removed from sections 4, 5.3 and 5.4: no further restart scenarios, E2 and E3 stay unrun, a filed divergence is left, E3 is not a pull request. These were written before the issue was accepted and would block the fix's verification. The decision of 2026-12-03 "No further restart scenarios. E2 and E3 stay unrun." (entry "Triage of four open leads") no longer applies.
- The fix (section 5.6): compare `restartCount` for inequality, for every regular container present in both updates, matched by name. The pod UID stays out of this fix.

**Cluster**

- The kind node last started at 15:07Z. At 16:21Z most system pods and one engine had restarted about 6 minutes earlier: kube-controller-manager 18 restarts in all, the gateway 9, the AIBrix controller 19, Envoy 13, engine `jxjhb` 7. The node reported no memory, disk or PID pressure. Cause not investigated.

**Not done**

- The pull request's verification protocol (E3 rewritten for the fix) is not written.
- `cluster/up.sh` stops unless AIBrix is at `5eb34877ee63`. The verification needs the pull request's base and head.
- The fork is not synced. No branch, no code.

**Next**

1. ~~Write the verification protocol into `docs/design.md`: gateway images from the base and from the head, the scenarios from the issue, the runs and the pass criterion. It is confirmed before it runs.~~ Written as section 5.7 (entry above).
2. Move the harness pin to the pull request's base and rebuild the cluster.
3. Sync the fork, branch, and implement the fix with the tests listed in section 5.6.
4. Run the verification. Write the pull request with reproduction steps that do not depend on this repository.

## 2026-12-04 — The four leads on hold

#3728 was labelled `triage/accepted` on 2026-12-04. The four leads reproduced on 2026-12-03 (entry below) are on hold, and that entry's "Next" list no longer applies. Nothing was filed for them, and their issue drafts were discarded. Their scripts stay in `repro/` and their results in the entry below. If a lead is picked up again, its duplicate search is repeated first.

## 2026-12-03 — Reproductions of the four triaged leads

Each lead of the triage below got a scripted reproduction with one control, as `docs/design.md`, section 5.3 sets for a finding that does not go further, and an issue draft (kept outside the repository, not posted). The triage's claims were checked against the source first, at the pin `5eb34877ee63` and at upstream main `a46976ad` (and the cited files again at `1ec8682d`, below).

**Setup** for every run: AIBrix `5eb34877ee63`; kind `v1.32.0`, one node, Docker Desktop (VM 9.7 GiB, 10 CPUs); the two vLLM 0.34.0 CPU engines of `cluster/vllm` (SmolLM2-135M-Instruct, block size 128) and the three mocked engines of `cluster/mock`; the gateway as `cluster/aibrix-kvsync` (auto-blend off, `-vmodule=router=4`) unless a script changes it. Run files are in `runs/` (not committed). No GPU.

**Corrections to the triage**

1. Upstream main changed six of the files the triage named, not only the guide: `cmd/plugins/main.go`, `config/gateway/gateway-plugin/gateway-plugin.yaml`, `deployment/standalone/docker-compose.yml`, `dist/chart/values.yaml`, `pkg/plugins/gateway/ENV_VARS.md` and `kv-event-sync.rst`. None of the changes touches the lines the leads rely on (the tokenizer-type values, the checks, the guide's variables and vLLM flags).
2. Lead 1, the combination with only `AIBRIX_PREFIX_CACHE_KV_EVENT_SYNC_ENABLED=true`: the kvevent manager's "Disabling" warning is not logged. `validateConfiguration` in `pkg/kvevent/manager.go` runs only from `NewManager`, which the cache calls only in `initKVEventSync`, which runs only when both flags are true (`cmd/plugins/main.go:336`). The cache logs `enableKVSync=false` and nothing else about sync.
3. Lead 1: step 1 of the guide's Quick Start also sets `AIBRIX_PREFIX_CACHE_REMOTE_TOKENIZER_ENDPOINT` (optional in its table). The conclusion is unchanged; the script leaves the variable unset.
4. Lead 2: no AIBrix sample is exposed. The three samples with `fieldRef` and no `apiVersion`, and the samples with probes (two of them added upstream since the pin, under `samples/observability/model-serving-signals/pd/`), keep the default role strategy (`Recreate`). The one `InPlaceIfPossible` sample has neither probes nor `fieldRef`. Exposed are templates that combine `InPlaceIfPossible` with either field.
5. Lead 2: the design doc's "only when container images are the only fields changed" states a condition, not a promise. The intent is clearer in the comment of `normalizePodSpecRuntimeFields`: defaults "should not force an otherwise image-only update to recreate the pod".

**Lead 1. KV-event sync stays off with the guide's settings**

- `repro/kv-sync-guide-config/repro.sh` restarts the gateway once per variant: with `AIBRIX_PREFIX_CACHE_TOKENIZER_TYPE=character`, the manifest's value, so the guide's settings (variant `guide`), and with `remote` (`control`). Each time it:
  1. prints the gateway's KV-event start-up lines and counts the engines it subscribed to;
  2. sends a chat request with an 898-token prompt straight to engine A, not through the gateway (a stand-in for a request routed by another gateway replica);
  3. sends the same request through the gateway (`routing-strategy: prefix-cache`) and reads the gateway's `matched_pods` for it;
  4. sends it straight to A again; A's `cached_tokens` shows that A holds the prompt.
- Command: `repro/kv-sync-guide-config/repro.sh`, four runs (the fourth with the script as revised under "Failed attempts").

| run file | variant | engines subscribed | gateway `matched_pods` | A's cached tokens (step 4) | routed to (cached tokens there) |
|---|---|---|---|---|---|
| 20261204T025321Z-repro-kv-sync-guide-config.txt | guide | 0 of 2 | `{}` | 896 of 898 | B (0) |
| | control | 2 of 2 | `{A:100}` | 896 of 898 | A (896) |
| 20261204T025954Z-repro-kv-sync-guide-config.txt | guide | 0 of 2 | `{}` | 896 of 898 | A (896) |
| | control | 2 of 2 | `{A:100}` | 896 of 898 | A (896) |
| 20261204T030133Z-repro-kv-sync-guide-config.txt | guide | 0 of 2 | `{}` | 896 of 898 | A (896) |
| | control | 2 of 2 | `{A:100}` | 896 of 898 | A (896) |
| 20261204T032815Z-repro-kv-sync-guide-config.txt | guide | 0 of 2 | `{}` | 896 of 898 | B (0) |
| | control | 2 of 2 | `{A:100}` | 896 of 898 | A (896) |

- With the guide's settings, in 4 of 4 runs the cache logged `Failed to initialize KV event sync: ... requires AIBRIX_PREFIX_CACHE_TOKENIZER_TYPE=remote (got "character")`, no engine was subscribed, and the router still logged `kv_sync_enabled=true`.
- With no match, the router fell back to the least-loaded pod, a random pick between two idle pods. By the definition in `docs/design.md`, section 4, the two requests routed to A are under-estimates (G = 0, E = 100). The two routed to B match by that definition (G = E = 0), but they are mis-routes: A held the prompt, known here by construction (steps 2 and 4), and B computed all 898 tokens.

**Lead 2. StormService `InPlaceIfPossible` recreates pods on an image-only change**

- `repro/inplace-fallback/repro.sh` now has two pairs, each with a control that spells the default out: `noapi` / `api` (`fieldRef` without and with `apiVersion: v1`, as before), and `probe` / `probefull` (a readiness probe with only `periodSeconds`, and the same with `timeoutSeconds`, `successThreshold` and `failureThreshold`). All four get the same image-only change.
- Command: `repro/inplace-fallback/repro.sh`, five runs (`runs/20261204T025321Z`, `T025954Z`, `T030031Z`, `T032106Z`, `T032815Z`, `-repro-inplace-fallback.txt`; the fourth with the images swapped, the fifth with the script as revised under "Failed attempts"). The same in 5 of 5:

| variant | same pod name, UID and IP | restartCount | RoleSet event |
|---|---|---|---|
| noapi | no | 0 -> 0 | `InPlaceFallback`, "non-image pod fields changed; falling back to recreate" |
| api | yes | 0 -> 1 | `InPlaceUpdateCompleted` 5-6 s after the change |
| probe | no | 0 -> 0 | `InPlaceFallback`, "non-image pod fields changed; falling back to recreate" |
| probefull | yes | 0 -> 1 | `InPlaceUpdateCompleted` 7-8 s after the change |

- A server-side dry run of a Pod with the `noapi` env and the `probe` probe returns `fieldRef` with `apiVersion: v1` and the probe with `timeoutSeconds: 1`, `successThreshold: 1`, `failureThreshold: 3`.
- The fourth run swapped the images (`IMAGE_A=docker.io/aibrix/vllm-mock:nightly IMAGE_B=busybox:stable`).
- `grpc.service` is defaulted as well: the gateway's own manifest leaves it out of its gRPC probes, and the live gateway pod has `"service":""`.
- No in-place test in AIBrix uses a probe or `fieldRef` (`pkg/controller/roleset`, `test/e2e/controller`, `test/integration/controller`, checked at `a46976ad`).

**Lead 3. The guide's vLLM arguments are not vLLM's**

- `repro/vllm-kv-event-flags/repro.sh` starts two pods from the engine image, one after the other, with the arguments of `cluster/vllm/vllm.yaml` except the KV-event ones: the guide's five flags, or `--kv-events-config` with the same five settings (control). Each pod has the `kv-events-enabled` label and a model name of its own.
- Command: `kubectl -n default scale deploy/vllm-smollm2 --replicas=1`, then `repro/vllm-kv-event-flags/repro.sh`, then `--replicas=2`. A third engine does not fit in memory. Two runs with the same result (`runs/20261204T030358Z` and `T033012Z`, `-repro-vllm-kv-event-flags.txt`).
- The guide's flags: the pod failed with exit code 2, `vllm: error: unrecognized arguments: --enable-kv-cache-events --kv-events-publisher=zmq --kv-events-endpoint=tcp://*:5557 --kv-events-replay-endpoint=tcp://*:5558 --kv-events-buffer-steps=10000`.
- Control: Ready within 2 minutes, listening on 5557 and 5558. The gateway subscribed to it, and its startup replay succeeded (`Replayed 0 event batches from seq 0`; printed by the script in the second run, read from the gateway log by hand in the first).
- In the image, `vllm/engine/arg_utils.py` defines `--kv-events-config` (line 1914) and no other KV-event argument; no file of the `vllm` package contains any of the five flags. In `KVEventsConfig`, `replay_endpoint` defaults to unset, so the JSON form must name it for the gateway's replay.
- No vLLM release checked ever had the five flags. In `vllm/engine/arg_utils.py` at the tags v0.7.0, v0.8.0, v0.8.4 and v0.8.5 there is no KV-event argument at all, and v0.8.5 has no `vllm/distributed/kv_events.py`; v0.9.0, v0.10.0 and v0.11.0 have `--kv-events-config` only (also checked at v0.8.5 and v0.9.0: `vllm/entrypoints/openai/cli_args.py` and `vllm/config.py`). So the guide's "vLLM version 0.7.0 or later" is wrong as well: KV events start in 0.9.0 among these tags.
- AIBrix's own semantic-router samples (`samples/semantic-router/models/*.yaml`) already pass `--kv-events-config`, with a comment that vLLM enables the publisher only through it. The guide is the only file in the repository with the five flags.

**Lead 4. The mock's `/tokenize` rejects the gateway's health probe**

- `repro/mock-tokenize-empty-prompt/repro.sh` sends the probe's body (`{"model":...,"prompt":"","add_special_tokens":false,"return_token_strs":false}`, as `vllmAdapter.PrepareTokenizeRequest` builds it) to a mock pod and to a vLLM pod (control), and a non-empty prompt to the mock. Then it sends a prefix-cache request for the mock's model through the gateway and prints the gateway's lines about that model's tokenizer.
- Command: `repro/mock-tokenize-empty-prompt/repro.sh`, three runs with the same result (`runs/20261204T025901Z`, `T032356Z` and `T033001Z`, `-repro-mock-tokenize-empty-prompt.txt`; the third with the script as revised under "Failed attempts"):
  - mock: HTTP 400, `'prompt' is a required parameter`;
  - vLLM: HTTP 200, `{"count":0,"max_model_len":2048,"tokens":[],"token_strs":null}`;
  - mock with `"hello world"`: HTTP 200, tokens `[100,101]`;
  - gateway, on a prefix-cache request for the mock's model: `Created tokenizer for model llama2-7b is not healthy`.
- The mock pods qualify as vLLM pods for the gateway's tokenizer pool by their container port 8000 (`isVLLMPod`, `tokenizer_pool.go`). After a failed probe the pool uses its default tokenizer for that endpoint until one health-check period has passed (30 s by default, `createRetryBackoff`); it probes again only when a request arrives after that.

**The four answers after the reproductions** (changes to the triage's table)

| Lead | Corrects itself | Who is exposed | Cost against correct behaviour | Evidence |
|---|---|---|---|---|
| 1 | No: no engine is subscribed | Gateways set up as the guide says, on any shipped manifest (`character`, or `tiktoken` in the compose file) | A prompt that only another path put on an engine is not matched (0 against 100 in the control). With two idle pods the request went to the pod without it in 2 of 4 runs (896 cached tokens not reused) | Script, 4 runs per variant |
| 2 | No | Roles with `InPlaceIfPossible` whose template has a probe with a defaulted field or a `fieldRef` without `apiVersion`; no AIBrix sample | Pods recreated (new name, UID and IP) where an in-place restart was expected | Script, 5 runs (one with the images swapped) |
| 3 | Not applicable: the engine exits at start | Whoever follows the guide's vLLM arguments: run with 0.34.0; by the release check, no vLLM version takes them | Setup time; no wrong routing | Script, 2 runs; release check |
| 4 | No; the gateway uses its local tokenizer and probes again only on a request after each health-check period | Development setups that point the remote tokenizer at the mock | The remote-tokenizer path cannot be exercised with the mock | Script, 3 runs |

- The fix sizes are unchanged. For lead 1, which of two directions to take is open: drop the `remote` requirement from the cache's check, or keep it and make the router follow the same check, with the guide listing the variable. `remote` is not a local tokenizer (`prefixcache.NewTokenizer` treats anything but `tiktoken` as `character`), and the type selects the local tokenizer in two places: the prefix-cache router's fallback when the remote tokenizer fails, and the PD prefill policies `prefix_cache`, `conductor` and `hybrid_cache_load`, which use it whatever the remote-tokenizer setting (`pd/router/router.go:372-380`). So requiring `remote` forces `character` on both, and a `tiktoken` deployment cannot keep it with KV event sync on.
- By section 5.3, lead 1 qualifies for further scenarios on both counts: its wrong view does not correct itself, and two of four runs showed a mis-route. How far to take it is open.

**Failed attempts**

- The first run of lead 1's script (`runs/20261204T025121Z-repro-kv-sync-guide-config.txt`) aborted: the gateway pod name it read ended with a space (`awk` printed the whole line), so every log read failed. Fixed (`print $1`). The script's exit trap restored the gateway's tokenizer type.
- The first run of lead 4's script (`runs/20261204T025748Z-repro-mock-tokenize-empty-prompt.txt`) got HTTP 500 from the mock for the non-empty prompt. macOS's bash 3.2 brace-expanded the quoted JSON literal inside `$(...)` within double quotes, so curl sent three malformed bodies. JSON bodies now go through variables. That run's probe results and gateway line were the same as the rerun's.
- Lead 2's extended script waited, after the image patch, only for the pod's spec image and a ready container. Right after the patch the spec already names the new image while the old container is still running and ready, so `restartCount` and the events could be read too early; the variant order (`noapi` first) hid this in the first four runs. It now waits for the running container's image ID to change. The fifth run gave the same result.
- Lead 1's script printed a missing routing record as a match of 0 (for example with one Ready engine, which takes the single-pod fast path), and it took engines that were Running but not Ready. It now prints `n/a` and takes Ready engines only. The fourth run used it.
- Lead 4's gateway check for the vLLM model could not fail: a successful tokenizer creation is logged only at verbosity 3, and that tokenizer probably existed already. The script now checks the mock's model only; the direct request to vLLM is the control. The third run used it.

**Duplicate search, repeated**

- The network was down during most of this work. Once it was back, the triage's search was repeated in open and closed issues and pull requests of `vllm-project/aibrix`, with the triage's terms plus `"KV event sync requires"`, `kv event sync quick start`, `"falling back to recreate"`, `kv-events-publisher`, `"is not healthy" tokenizer` and `vllm-mock tokenize`.
- Lead 3 has a prior report the triage missed: #1721 (2025-10-31) asked whether the five flags are vLLM's, since the latest vLLM had none of them. Its author closed it the same day, with no comment and no label; the guide was not changed. #1410, an open draft, adds samples that use the old flags.
- Leads 1, 2 and 4: none. Related only: #3180 and #3181 (a tokenizer variable that was never read), #1720 (event decoding errors with sync on), #1827 and #2402 (the in-place feature), #2438 (its docs).
- Upstream main has moved to `1ec8682d` (#3737 rewrote `test/kv-event-sync-e2e.rst`; #3714 adds autoscaling sources). None of the files the drafts cite changed.

**Not verified**

- Lead 1: what the guide's settings do to `BlockRemoved` events and engine restarts (by reading: nothing reaches the index), the one-flag combination (by reading), the default blend, more than one gateway replica.
- Lead 3: vLLM releases between v0.11.0 and v0.34.0 (only these two ends and the tags above were checked).
- Lead 4: chat-form tokenize requests to the mock (by reading, the mock rejects them: it requires `prompt`).

The cluster was left as before: the gateway as `cluster/aibrix-kvsync`, the engine Deployment at two replicas (one of its pods was replaced by the scale-down for lead 3).

**Next**

1. Issues for the leads from the drafts. By `CONTRIBUTING.md`, lead 3's fix is a pure documentation correction and may go straight to a pull request, which would refer to #1721.
2. How far to take lead 1 (section 5.3).
3. #3728 is still labelled `triage`.

## 2026-12-03 — Triage of four open leads

Four leads had been noted and then left (entries of 2026-11-28 and 2026-11-30, and the StormService fallback below): three without a duplicate search, and the mock `/tokenize` candidate without a reproduction. They are ranked here by the four questions of `docs/design.md`, section 5.3: does the wrong state correct itself, who is exposed, what does it cost against correct behaviour, how large is the fix.

**Method**

- Source read at the pin `5eb34877ee63`. Upstream main is at `a46976ad` (28 commits later). None of those commits touches the files named below, except `kv-event-sync.rst` (#3713, which changes a build command only).
- Duplicate search on 2026-12-03 in open and closed issues and pull requests of `vllm-project/aibrix`. The terms are listed per lead.
- No harness run. The cluster checks (lead 4, and vLLM's arguments in lead 3) were done by hand and are not repository scripts.

**Lead 1. KV-event sync stays off when the gateway is set up as the guide says**

- The guide's Quick Start (`docs/source/features/scaling-performance/kv-event-sync.rst`) sets two gateway variables: `AIBRIX_PREFIX_CACHE_USE_REMOTE_TOKENIZER=true` and `AIBRIX_PREFIX_CACHE_KV_EVENT_SYNC_ENABLED=true`. Its variable table has no third one. `docs/kv-event-sync-readme.md` names only the second.
- The cache also requires `AIBRIX_PREFIX_CACHE_TOKENIZER_TYPE=remote` (`validateKVEventConfiguration`, `pkg/cache/kv_event_manager_zmq.go:57-59`).
  - No manifest, chart values file or compose file in AIBrix sets it to `remote`. Seven set `character`: `config/gateway/gateway-plugin/gateway-plugin.yaml`, three overlays under `config/overlays` and three files in `dist/chart`. One sets `tiktoken`: `deployment/standalone/docker-compose.yml`.
  - The requirement is written down in one place, the in-tree reference `pkg/plugins/gateway/ENV_VARS.md` ("KV event sync requires all three to be set consistently"). The published routing guide lists only `character` and `tiktoken` as values (`prefix-cache-aware-routing.rst`), and `NewTokenizer` treats anything but `tiktoken` as `character` (`prefixcache/router.go:237`).
- When the check fails, the cache logs `Failed to initialize KV event sync` and continues: "this is not a fatal error" (`pkg/cache/cache_init.go:560-563`). The event manager is removed, so no pod is subscribed.
- The prefix-cache router decides separately, from the two flags alone (`prefixcache/router.go:304-372`). It builds the KV-sync router on the shared sync index, logs `kv_sync_enabled=true` and sets its indexer-status metric to `sync`.
- So, by reading: a gateway set up as the guide says routes through the KV-sync router on an index that no engine event reaches. The index holds only what the router writes when it routes. There is no `BlockRemoved`, no restart reset and no sleep backstop.
- A third combination is inconsistent as well. With only `AIBRIX_PREFIX_CACHE_KV_EVENT_SYNC_ENABLED=true`:
  - the cache does not start sync (`cmd/plugins/main.go:336`);
  - `validateConfiguration` in `pkg/kvevent/manager.go` logs "Disabling";
  - the router logs "Remote tokenizer will be automatically enabled" and builds the KV-sync router.
- Seen once on the cluster, during bring-up on 2026-11-30: the init error and the `kv_sync_enabled=true` line. Not scripted. Routing in that state has not been measured.
- The type check has been in this file since #1401 (2025-08-18), a refactor.
- Duplicates: none found. Terms: "KV event sync requires", "Failed to initialize KV event sync", `AIBRIX_PREFIX_CACHE_TOKENIZER_TYPE`, `kv_sync_enabled`, "kv event sync tokenizer type remote", "kv event sync not working quick start". Related: #3180 (closed) and #3181 (merged), about a documented tokenizer variable that was never read.

**Lead 2. StormService `InPlaceIfPossible` recreates pods on an image-only change** (reproduced earlier, entries below)

- The design doc promises an in-place update "only when container images are the only fields changed in the Pod template" (`docs/source/designs/aibrix-stormservice.rst`, "Pod in-place update eligibility").
- `normalizePodSpecRuntimeFields` (`pkg/controller/roleset/inplace_update.go`) states its purpose: Kubernetes defaults on live pods "should not force an otherwise image-only update to recreate the pod". It strips pod-level defaults. It does not strip probe defaults or `fieldRef.apiVersion`, the two that the rollouts and `repro/inplace-fallback/repro.sh` (entries below) showed to cause the fallback.
- Duplicates: none found. Terms: "InPlaceFallback", "InPlaceIfPossible", "falling back to recreate", "in-place update probe defaults", "fieldRef apiVersion in-place", `normalizePodForInPlaceComparison`. The feature came with #2402 (merged 2026-07-11), for the request #1827.

**Lead 3. The guide's vLLM arguments are not vLLM's**

- The guide tells vLLM users to pass `--enable-kv-cache-events`, `--kv-events-publisher=zmq`, `--kv-events-endpoint`, `--kv-events-replay-endpoint` and `--kv-events-buffer-steps` (two places in `kv-event-sync.rst`, unchanged at `a46976ad`).
- vLLM 0.34.0 has one KV-event argument, `--kv-events-config`, which takes JSON. In the engine image, `vllm/engine/arg_utils.py` mentions KV events on three lines and defines that one argument (line 1914). The spike of 2026-11-30 found that the vLLM 0.34 CLI does not accept the five flags.
- The same guide already shows the JSON form, for SGLang.
- Duplicates: none found. Terms: `kv-events-config`, `enable-kv-cache-events`. #1410 is an open draft from 2025-08 that adds KV-event sample manifests; its content was not read.
- Not checked: whether an older vLLM accepted the five flags, and the guide's "vLLM version 0.7.0 or later".

**Lead 4. The mock's `/tokenize` rejects the gateway's health probe** (candidate since 2026-11-28)

- `IsHealthy` sends an empty prompt with `add_special_tokens=false` and treats any error as unhealthy; its comment expects `{"tokens": [], "count": 0}` (`pkg/utils/tokenizer/remote_tokenizer.go:188-200`). The mock returns 400 for any falsy prompt (`if not prompt`, in `tokenize` of `development/app/app.py`).
- By hand, one request each from inside a pod, with that body:
  - the mock: 400, `'prompt' is a required parameter`;
  - a vLLM 0.34.0 engine: 200, `"count":0,"tokens":[]`;
  - a non-empty prompt: 200 from both.
- Effect, by reading: after a failed probe the gateway uses its local tokenizer and retries later (`docs/design.md`, section 3). No file under `test/`, `.github/` or `development/` sets `AIBRIX_PREFIX_CACHE_USE_REMOTE_TOKENIZER`, and the shipped manifests set it to `false`.
- Duplicates: none found. Terms: "tokenize empty prompt", "mock tokenize", "remote tokenizer health", "tokenize 400 mock".

**The four answers**

| Lead | Corrects itself | Who is exposed | Cost against correct behaviour | Fix | Evidence |
|---|---|---|---|---|---|
| 1. KV-event sync stays off | No | Gateways that turn KV-event sync on as the guide says, on any shipped manifest | No engine event reaches the index. Not measured | One line in the guide, or making the three checks agree | Reading at the pin and at `a46976ad`; seen once by hand |
| 2. In-place update recreates | No | StormService roles with `InPlaceIfPossible` whose template has a probe with a defaulted field or a `fieldRef` without `apiVersion`; three AIBrix samples | Pods are recreated (new name, UID and IP) where the doc promises an update in place | Wider normalisation in the controller | `fieldRef`: 3 of 3, one with the script; probe defaults: the StormService rollouts |
| 3. vLLM arguments in the guide | Not applicable: the engine refuses to start | Whoever follows the guide with vLLM 0.34.0 | Setup time; no wrong routing | A few lines in the guide | Reading; the 2026-11-30 spike |
| 4. Mock `/tokenize` | No; the gateway falls back to its local tokenizer | Development setups that point the remote tokenizer at the mock | The remote-tokenizer path cannot be exercised with the mock | A few lines in the mock | Reading; requests by hand |

- By these answers the order is 1, 2, 3, 4.
  - Lead 1 is the only one inside this project's question, and its wrong state does not correct itself. It is also the only one the rule of section 5.3 would take beyond a minimal reproduction. How far is decided once the reproduction exists.
  - Lead 2 has the strongest evidence, but it concerns the controller, not the gateway's view.
  - Leads 3 and 4 fail loudly or only in development.
- Leads 1 and 3 are in the same guide.

**Decisions** (`docs/design.md`, sections 5.3 to 5.5)

- A confirmed divergence is triaged with the four questions before any further run.
- No further restart scenarios. E2 and E3 stay unrun.
- Checkpoint 2 takes eviction and lost or replayed events first, and its GPU run also measures what one wrong route costs.
- A measured answer to the project's question counts as a result, alongside accepted issues and merged pull requests.

**Not verified**

- Lead 1 on the cluster with a script: the gateway's log, its subscriptions and its routing with only the guide's two variables set.
- Whether lead 1 changes with SGLang engines.

**Next**

1. Choose which leads to pursue. Lead 1 needs a scripted reproduction first, with the correctly configured gateway as the control.
2. #3728 is still labelled `triage`, with no reply yet to the answers of 2026-12-03.

## 2026-12-03 — Is the first event batch after a restart lost under load? (E1)

A maintainer asked on #3728 how often the seq-0 reset goes missing after an in-place restart while requests keep arriving. The design is in `docs/design.md`, section 4, "Lost first batch after a restart" (E1).

**Setup**

- AIBrix `5eb34877ee63`; kind; the two vLLM CPU engines of `cluster/vllm` (Deployment), SmolLM2-135M-Instruct, block size 128.
- Gateway: `cluster/aibrix-kvsync-blend-v5`, that is, the AIBrix default blend plus `-vmodule=router=4,zmq_client=5`.
- Command: `uv run python -m harness.scenario load --rate 2 --ready-timeout-s 900 --seed <n>`.
  1. 12 salted prefixes are warmed.
  2. Open-loop requests at 2/s start 10 s before a `crictl stop` of the engine holding the most prefixes.
  3. The load continues until 60 s after that engine is Ready.
- Seeds 0 to 9. Seed 5 ran with `--prefix-salt blend-load-restart_container-rate2-seed5-rerun1`:
  - its first attempt was cut off when the working session ended, after it had warmed the default seed-5 prefixes;
  - a second attempt exited before sending any request, printed nothing the output filter kept, and wrote no file. The cause is unknown. The third attempt's fresh-prefix check passed, so the second had sent nothing.
- Clock skew: 0.06 to 0.17 s.
- Table: `uv run python -m harness.summarize runs/*-scenario-load.jsonl`.

| run file | seed | blend | rate | victim held | victim served after Ready | victim's first batch after restart | reset missing | skipped / missed lines / gap resets | over on victim / routed to victim before reset | over on victim after reset | load requests |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 20261203T030135Z-scenario-load.jsonl | 0 | on | 2.0 | 6 | 10 | processed 0 | no | 0 / 0 / 0 | 1/1 | 0 | 311 (6 failed) |
| 20261203T030449Z-scenario-load.jsonl | 1 | on | 2.0 | 8 | 26 | processed 0 | no | 0 / 0 / 0 | 3/3 | 0 | 269 (6 failed) |
| 20261203T030738Z-scenario-load.jsonl | 2 | on | 2.0 | 7 | 33 | processed 0 | no | 0 / 0 / 0 | 1/1 | 0 | 298 (2 failed) |
| 20261203T031058Z-scenario-load.jsonl | 3 | on | 2.0 | 6 | 10 | processed 0 | no | 0 / 0 / 0 | 1/1 | 0 | 294 (2 failed) |
| 20261203T031416Z-scenario-load.jsonl | 4 | on | 2.0 | 8 | 10 | processed 0 | no | 0 / 0 / 0 | 1/1 | 0 | 337 (5 failed) |
| 20261203T032306Z-scenario-load.jsonl | 6 | on | 2.0 | 7 | 10 | processed 0 | no | 0 / 0 / 0 | 1/1 | 0 | 261 (4 failed) |
| 20261203T032556Z-scenario-load.jsonl | 7 | on | 2.0 | 7 | 38 | processed 0 | no | 0 / 0 / 0 | 3/3 | 0 | 585 (4 failed) |
| 20261203T033130Z-scenario-load.jsonl | 8 | on | 2.0 | 7 | 19 | processed 0 | no | 0 / 0 / 0 | 2/2 | 0 | 882 (6 failed) |
| 20261203T033929Z-scenario-load.jsonl | 9 | on | 2.0 | 6 | 18 | processed 0 | no | 0 / 0 / 0 | 1/1 | 0 | 856 (2 failed) |
| 20261203T034757Z-scenario-load.jsonl | 5 | on | 2.0 | 9 | 33 | processed 0 | no | 0 / 0 / 0 | 1/1 | 0 | 886 (5 failed) |

**Findings**

- 10 of 10 restarts: the victim's first batch after the restart was seq 0, and the gateway's reset line came right before it. No skipped duplicate, missed-event or gap line for the victim. The lost-first-batch case did not occur in this setup.
- 1 to 3 requests per restart were routed to the victim on its stale entries before the reset, and all were over. None were over after the reset.
- Most unclassified requests (`skip`) were sent while only the other engine was Ready. On that path the gateway picks the single ready pod without scoring and logs no routing record (the single-ready-pod fast path; comment at `algorithms/router.go:500`). All of them went to the other engine. The failed requests were 503s for requests in flight to the victim when it was stopped.
- Kubelet restart back-off grew across the runs, so the later runs waited longer for Ready and sent more requests (up to 886). The per-pod checks still matched: the victim's counter restarts from zero, and it is compared with the requests it got after the injection.

**Not verified**

- Other request rates, more than two engines, multiple nodes, GPU engines, SGLang, and a gateway that restarts or falls behind while an engine restarts.

**StormService in-place updates: one more defaulted field, by dry run**

- A server-side dry run of a Pod whose env uses `fieldRef: {fieldPath: status.podIP}` comes back with `apiVersion: v1` added. A dry run of the same env in a StormService role template keeps it without `apiVersion`. `normalizePodForInPlaceComparison` does not strip it.
- By the code, an image-only change of such a template therefore falls back to recreating the pods, like the probe defaults above. Three StormService samples in AIBrix use `fieldRef` without `apiVersion`: `samples/quickstart/tensorrt/tensor-rt-pd.yaml`, `samples/disaggregation/vllm/1e1p1d-ec-nixl.yaml` and `samples/ai-gateway-integration/disaggregation/vllm-sim-pd-stormservice.yaml`. A rollout confirmed it (next bullet).
- `repro/inplace-fallback/repro.sh` creates two one-pod StormServices with `InPlaceIfPossible` whose templates differ only in `fieldRef.apiVersion: v1`, and gives both the same image-only change (`busybox:stable` to `aibrix/vllm-mock:nightly`, both already on the node). Without `apiVersion`, the controller logged `InPlaceFallback` ("non-image pod fields changed; falling back to recreate") and the pod was replaced: new name, UID and IP. With it, the pod was updated in place: same name, UID and IP, `restartCount` 0 to 1, `InPlaceUpdateCompleted` 5 s later. Same result 3 times (twice by hand, in both image directions, and once with the script).
- The in-place sample and the in-place tests in AIBrix use templates without probes or `fieldRef`, which would explain why the tests pass.

**An engine crash as the trigger**

- vLLM 0.34.0 shuts its API server down when the engine core dies: `terminate_if_errored` in `vllm/entrypoints/launchers/launcher.py` checks every 5 s, unless `VLLM_KEEP_ALIVE_ON_ENGINE_DEATH=1`. With `restartPolicy: Always`, the kubelet then restarts the container in the same pod.
- `RESTART=engine-core repro/engine-restart-window/repro.sh` sends SIGKILL to the `VLLM::EngineCore` process only (blend off, `-vmodule=router=4`). Result, 3 of 3 runs (all on the same pod, which serves the script's fixed prompt; `restartCount` 9 to 12):
  - the API server logged `EngineDeadError` and "Shutting down", and exited with code 0, 2 to 4 s after the kill;
  - the container restarted with the same IP;
  - the next request for the warm prefix was routed back to it (`matched_pods` 100), and its hit counter did not move.
- AIBrix fixed the same class of problem for a cache wiped without a restart in #2287 (closed 2026-10-18). Its handler comment (`handleAllBlocksCleared`, `pkg/kvevent/handler.go`) says that events alone are not enough there, because vLLM only flushes KV events inside a scheduler step, so an idle engine may never send them. `CheckSleepStateBackstop` covers that case from the engine's sleep-state metric.
- By the code, the cost is higher when a prefix is held by several pods. The restarted pod's stale score ties with a warm pod's real score: both are 100, and `normalizeScores` gives both 1.0. Load-balance then decides, and the restarted pod, the least loaded, wins. A request that would have hit a warm cache misses. Not tested.

**Next**

1. ~~Reply on #3728 with these results.~~ Replied on #3728 on 2026-12-03: the E1 table in short form, and the in-place restart scenarios (engine crash, StormService in-place image change, container stop) with the burst and idle edge cases. The issue is still labelled `triage`.
2. E2 (a constructed loss) and E3 (the fix applied on the cluster) were not run. With no natural loss, E2 would not change the maintainer's stated criterion. E3 would be implementation before `triage/accepted`, and the regression test already shows the fix at unit level.

## 2026-12-03 — Restart through an in-place image update

Prompted by a maintainer question on #3728: in which real deployments does an engine restart inside the same pod?

**Done**

- Found three paths by reading, at `5eb34877ee63`:
  1. a crash or OOM kill, which the kubelet restarts in place under `restartPolicy: Always`;
  2. a failed liveness probe: `samples/quickstart/model.yaml` probes `/health` every 5 s with `failureThreshold: 3`, and vLLM 0.34.0 answers 503 there once the engine is dead (`vllm/entrypoints/serve/instrumentator/health.py`);
  3. an engine image upgrade through a StormService role with `updateStrategy.type: InPlaceIfPossible`, which patches only the image on the existing pod (`patchPodImagesForInPlaceUpdate`, `pkg/controller/roleset/inplace_update.go`).
- AIBrix already treats an in-place restart as a new instance in two other places: the TRT-LLM server-info cache keys on each container's `restartCount` (`pkg/plugins/gateway/algorithms/pd/engine/trtllm_server_info.go:105`), and the running-requests tracker salts the gateway's own instance ID (`pkg/cache/cache_running_requests.go:110`).
- Ran path 3 on the cluster:
  - new fault `inplace_image_update` (`harness/faults.py`) and cluster setup `cluster/vllm-stormservice/`: the same two vLLM CPU engines as before, managed by a StormService (`InPlaceUpdate` outside, `InPlaceIfPossible` with `maxUnavailable: 1` on the role);
  - the fault switches the role's image between `vllm/vllm-openai-cpu:v0.34.0-arm64` and a copy with one extra label. The copy has the same contents and a different image ID, which the controller needs to see the update complete. This is the only difference from a real upgrade;
  - the scenario is the sequential one (warm sessions, fault, 5 s settle, new sessions over the same prefixes), now restarting both engines;
  - gateway at the AIBrix default (auto-blend on).

**Results** (AIBrix `5eb34877ee63`; kind; two vLLM CPU engines, SmolLM2-135M, block size 128; runs: `uv run python -m harness.scenario inplace_image_update --engine-selector app=vllm-smollm2-ss --ready-timeout-s 900 --seed <n>`; table: `uv run python -m harness.summarize <run files>`)

| run file | fault | blend | seed | injected to Ready (s) | engines restarted in place | counts |
|---|---|---|---|---|---|---|
| 20261203T004840Z-scenario-inplace_image_update.jsonl | inplace_image_update | on | 0 | 79.0 | 2, same UID and IP: True | match=14 over=2 under=0 skip=0 |
| 20261203T005035Z-scenario-inplace_image_update.jsonl | inplace_image_update | on | 1 | 86.3 | 2, same UID and IP: True | match=14 over=2 under=0 skip=0 |
| 20261203T005237Z-scenario-inplace_image_update.jsonl | inplace_image_update | on | 2 | 85.8 | 2, same UID and IP: True | match=14 over=2 under=0 skip=0 |

- In each run the kubelet reported "Container vllm definition changed, will be restarted" and each engine's `restartCount` went up by one.
- The gateway logged no unsubscribe or subscribe for either pod during the update.
- In each run, the two overs were the first request after the update on each engine (router score 100, `cached_tokens` 0). The gateway's "publisher restarted; resetting" line for each pod followed that request; all later requests matched.

**Failed attempts**

- The first upgrade was not in place. The controller logged `InPlaceFallback`, "non-image pod fields changed; falling back to recreate", and replaced both pods. The live pod carries the probe values Kubernetes defaults (`scheme`, `timeoutSeconds`, `successThreshold`, `failureThreshold`), and `normalizePodForInPlaceComparison` does not strip them. With those values spelled out in the template, the update ran in place. So at this commit, a template whose probes leave them to defaults (as the probes of `cluster/vllm/vllm.yaml` did) is recreated, not restarted in place, and does not hit the restart window. (Corrected: this sentence first said the quickstart template leaves them to defaults. It does not: `samples/quickstart/model.yaml` spells out every probe field, and the StormService samples in AIBrix have no probes.) A later check found that port `protocol` does not matter: the StormService CRD schema defaults it to `TCP` on the template itself (`kubectl apply --dry-run=server`), so it was never the difference. Removing only the probe defaults again made the controller recreate the pods. Leaving out `periodSeconds` alone does the same: any probe field the API server defaults counts. Not reported upstream; no duplicate search yet.

- A later run of the same scenario (seed 3) started 26 minutes after the previous one. The gateway's index had expired (20 minutes after the last write or match), while the engines still held the unsalted prefixes, so all 8 warm requests were under and the run did not test the window (`match=7, over=1, under=8`). The sequential scenario now writes a checks row and fails a run whose warm phase is not all match (`harness.compare.warm_not_match`); `harness.summarize` applies the same check to older files. All 10 earlier sequential runs (`restart_container`, `delete_pod`, `inplace_image_update`) pass it. A seed-4 run right after gave `match=14, over=2` again.
- The port `protocol` is not one of the fields that blocked the in-place update; see the corrected paragraph above.
- The gateway logged `Tokenizer for model smollm2-135m is now unhealthy` during every upgrade. Not analysed.
- The three runs above send no request while the rollout runs: the fault waits until both engines are Ready, then 5 s. Ad-hoc runs outside the harness (not repository scripts, so no counts here) that sent a request to each engine as soon as it was Ready found the stale route on the engine upgraded second, but not on the one upgraded first. With two replicas and `maxUnavailable: 1`, the controller restarts the second pod as soon as the first is Ready. The gateway's remote tokenizer stays pinned to one Ready pod (`tokenizer_pool.go`). While that pod restarts, prefix scoring fails (`raw:N/A`) or falls back, or the first pod is the only Ready candidate. The request still reaches the restarted engine and misses, but the stale entry does not decide the route. To be measured with the harness before any number is used.

**Not verified**

- Paths 1 and 2 were not run as such; `crictl stop` (earlier entries) stands in for both.

## 2026-12-02 — Checking the restart issue draft against upstream main

**Done**

- Upstream main is at `5831249e`. Since `9ac4bd52171f`, nothing changed in `pkg/kvevent`, `pkg/cache/kvcache`, `algorithms/router.go`, `prefixcache/` or `load_balance.go`. `CONTRIBUTING.md`, `AGENTS.md` and the issue and PR templates are unchanged. No issue or pull request covers the restart window. #3124 reported a similar symptom for the hash indexer; its fix, #3125, expires each pod's entries after a fixed time rather than detecting restarts.
- Watched the pod's status updates during one `crictl stop` of an engine container. In order:
  1. the old container terminated: `restartCount` 0, NotReady;
  2. the new container running: `restartCount` 1, new container ID, still NotReady;
  3. the same again;
  4. Ready.
- The reproduction test sent two updates, skipping the second state. It now sends three: terminated, started, Ready.
- On `5831249e`, the three-update test fails with `purges = []` and the readiness-flap control passes. With a scratch `isSamePod` that also compares each container's `restartCount`, both pass with exactly one purge, and all of `pkg/kvevent` passes. The scratch change was not kept.
- A review of the issue draft, done with only the draft and the AIBrix source, reproduced the sequential case on the cluster: one stale match after one restart. It also found problems in the draft:
  - the failure line number did not match the test code shown in the draft. The draft's copy has no header comment, so the line moved;
  - #3124 was described as fixing the same problem;
  - "100 for every prefix" overstated the score: it is the share of the prompt's blocks the pod holds;
  - the engine pod label that makes the gateway subscribe (`model.aibrix.ai/kv-events-enabled`) was missing from the setup;
  - the request header and prompt length were missing.

  All are corrected in the draft. The test code shown in the draft was run as-is on `5831249e` and fails at line 51.
- `PostRouteUpdate` (`prefixcache/router.go:587-608`) writes the routed pod into the sync index. The burst prompts in the restart experiments are all distinct, so this does not change their counts.

- The draft gained a note on the load-imbalance gate (`load_balance.go:571`), prompted by #3718 (opened 2026-12-02; the same 5/9-over-4/9 effect for a pod added by scale-out). When the gate fires, it keeps only the least-loaded candidates. Right after a restart that is usually the restarted pod, so the gate does not prevent the stale route.
- Filed as https://github.com/vllm-project/aibrix/issues/3728 (2026-12-02, 22:57 UTC; labels `kind/bug`, `area/gateway`, `bug`, `triage`).

**Next**

1. Wait for `triage/accepted` on #3728. No fix or test change upstream before it; claim the issue by commenting once accepted.
2. Mock `/tokenize` reproduction.

## 2026-12-02 — Restart experiments: placement, spread arrivals, idle engine, default blend

Setup for every run below: AIBrix `5eb34877ee63`; local kind cluster with two vLLM CPU engines (`vllm/vllm-openai-cpu:v0.34.0-arm64`, SmolLM2-135M, block size 128); `restart_container` (crictl stop) unless stated; K = 12 prefixes; burst and stream requests start 5 s after the victim is Ready. Designs are in `docs/design.md`, section 4, "Restart experiments to complete". Every run passed its consistency checks (warm `cached_tokens` against counter deltas, per-pod sums over the phase, fresh prefixes). Tables are the output of `uv run python -m harness.summarize <run files>`; run files are in `runs/` (not committed). "Clock skew" is the kind node's clock minus the laptop's.

**D. Varied placement** (blend off; `harness.scenario burst --seed <n>`)

| run file | scenario | fault | blend | rate | seed | victim held | phase counts | over on victim / elsewhere | held prefixes to cold pod | over on victim / routed before reset | first routed to reset (s) | clock skew (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 20261202T192518Z-scenario-burst.jsonl | burst | restart_container | off |  | 0 | 8 | match=4 over=8 under=0 skip=0 | 8 / 0 | 8/8 | 8/12 | 1.476 | 0.054 |
| 20261202T192701Z-scenario-burst.jsonl | burst | restart_container | off |  | 1 | 8 | match=4 over=8 under=0 skip=0 | 8 / 0 | 8/8 | 8/12 | 3.065 | 0.1 |
| 20261202T192911Z-scenario-burst.jsonl | burst | restart_container | off |  | 2 | 7 | match=5 over=7 under=0 skip=0 | 7 / 0 | 7/7 | 7/12 | 2.055 | 0.086 |

- The victim held a different set of prefixes in each run (8, 8, 7). Every burst request for those prefixes was routed to the victim and was over; every other request matched. The earlier result (the same six prefixes in three runs) was not tied to one placement.

**B. Spread arrivals** (blend off; `harness.scenario stream --rate <r> --seed <n>`, 15 s open-loop, round-robin over K)

| run file | scenario | fault | blend | rate | seed | victim held | phase counts | over on victim / elsewhere | held prefixes to cold pod | over on victim / routed before reset | first routed to reset (s) | clock skew (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 20261202T193121Z-scenario-stream.jsonl | stream | restart_container | off | 1.0 | 0 | 6 | match=12 over=3 under=0 skip=0 | 3 / 0 | 7/8 | 3/4 | 3.061 | 0.084 |
| 20261202T193339Z-scenario-stream.jsonl | stream | restart_container | off | 1.0 | 1 | 7 | match=14 over=1 under=0 skip=0 | 1 / 0 | 8/9 | 1/2 | 1.256 | 0.065 |
| 20261202T193516Z-scenario-stream.jsonl | stream | restart_container | off | 1.0 | 2 | 6 | match=13 over=2 under=0 skip=0 | 2 / 0 | 5/7 | 2/4 | 3.335 | 0.081 |
| 20261202T193826Z-scenario-stream.jsonl | stream | restart_container | off | 4.0 | 0 | 9 | match=54 over=4 under=2 skip=0 | 4 / 0 | 24/45 | 4/4 | 0.941 | 0.064 |
| 20261202T194029Z-scenario-stream.jsonl | stream | restart_container | off | 4.0 | 1 | 8 | match=53 over=4 under=3 skip=0 | 4 / 0 | 25/40 | 4/5 | 1.226 | 0.079 |
| 20261202T194239Z-scenario-stream.jsonl | stream | restart_container | off | 4.0 | 2 | 8 | match=55 over=4 under=1 skip=0 | 4 / 0 | 27/40 | 4/5 | 1.083 | 0.084 |

- All overs were on the victim and all came before the gateway's reset; none after it, and none on the other pod.
- From the first request's routing to the reset: 1.3-3.3 s at 1 req/s, 0.9-1.2 s at 4 req/s. Requests routed in that time: 2-4 at 1 req/s, of which 1-3 were over on the victim; 4-5 at 4 req/s, of which 4 were over.
- At 4 req/s, 1-3 requests per run were under. Not analysed. A guess, not checked: a repeat of a prefix routed before the gateway received the events of the previous request for it.

**C. Idle engine after the restart** (blend off; `harness.scenario idle --seed <n> --prefix-salt idle-restart_container-seed<n>-rerun<m>`, 300 s idle after Ready)

| run file | seed | victim held | first request after idle | after-idle counts | reset during idle | reset (gateway time) |
|---|---|---|---|---|---|---|
| 20261202T200418Z-scenario-idle.jsonl | 0 | 8 | over (G=100, E=0) | match=7 over=1 under=0 skip=0 | False | 2026-12-02T20:10:32.934+00:00 |
| 20261202T201744Z-scenario-idle.jsonl | 1 | 7 | over (G=100, E=0) | match=6 over=1 under=0 skip=0 | False | 2026-12-02T20:31:26.200+00:00 |
| 20261202T203234Z-scenario-idle.jsonl | 2 | 8 | over (G=100, E=0) | match=7 over=1 under=0 skip=0 | False | 2026-12-02T20:44:37.876+00:00 |

- No reset during the 300 s idle in any run. The first request after the idle was routed to the victim with G = 100 and E = 0. The reset followed it, and the rest matched. With no request, the stale entries stayed for at least 300 s; the 20-minute idle eviction of the sync index was not tested.

**A. Default blend** (`cluster/aibrix-kvsync-blend`: the harness overlay without the two auto-blend weights; every routing record was the multi-strategy decision, so requests were scored as `prefix-cache:5,load-balance:4`)

- A1, sequential (`harness.scenario restart_container --seed <n>`): `match=15, over=1, under=0, skip=0` in each of the three runs (`runs/20261202T204622Z`, `T205029Z`, `T205204Z`). The over is the first request after the restart, routed to the victim with G = 100 and E = 0, as with the blend off.
- A2 (`burst --seed <n>`) and A3, the control (`burst --burst-fault delete_pod --seed <n>`):

| run file | scenario | fault | blend | rate | seed | victim held | phase counts | over on victim / elsewhere | held prefixes to cold pod | over on victim / routed before reset | first routed to reset (s) | clock skew (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 20261202T205345Z-scenario-burst.jsonl | burst | restart_container | on |  | 0 | 7 | match=5 over=7 under=0 skip=0 | 7 / 0 | 7/7 | 7/12 | 3.45 | 0.043 |
| 20261202T205611Z-scenario-burst.jsonl | burst | restart_container | on |  | 1 | 6 | match=6 over=6 under=0 skip=0 | 6 / 0 | 6/6 | 6/12 | 1.696 | 0.066 |
| 20261202T205923Z-scenario-burst.jsonl | burst | restart_container | on |  | 2 | 7 | match=5 over=7 under=0 skip=0 | 7 / 0 | 7/7 | 7/12 | 1.72 | 0.062 |
| 20261202T210351Z-scenario-burst.jsonl | burst | delete_pod | on |  | 0 | 7 | match=12 over=0 under=0 skip=0 | 0 / 0 | 3/7 |  |  | 0.048 |
| 20261202T210530Z-scenario-burst.jsonl | burst | delete_pod | on |  | 1 | 9 | match=12 over=0 under=0 skip=0 | 0 / 0 | 5/9 |  |  | 0.05 |
| 20261202T210708Z-scenario-burst.jsonl | burst | delete_pod | on |  | 2 | 8 | match=12 over=0 under=0 skip=0 | 0 / 0 | 2/8 |  |  | 0.135 |

- A2: 20 of 20 requests for the victim's prefixes went to the restarted victim, all over. A3: with the victim's entries purged with the pod, 10 of 24 went to its cold replacement and 0 were over. So under the default blend, the stale entries decided where the burst went; without them, load-balance and the tie-break split it.
- As expected from code reading: with two pods, min-max normalization makes each scorer a 0/1 vote, and prefix-cache's 5/9 outweighs load-balance's 4/9. The burst requests were sent 5.1 s after Ready, inside load-balance's 60 s capacity warm-up, in both A2 and A3.

**Failed attempts**

- The first three idle runs (19:47-19:53Z) failed before classifying anything. After 10 restarts within about 20 minutes, the kubelet's restart back-off plus the engine's start-up exceeded the harness's 300 s wait for Ready, and the next runs found the engine still starting. Fix: `--ready-timeout-s`, and the runner waits for both engines to be Ready before each run.
- The first attempt at idle seeds 1-2 and at all A runs (20:11-20:15Z) failed the same way, from a different cause. `crictl stop` returned an error at its 2 s default connection timeout, on a busy node, although the container was stopped. The run aborted, and the following runs started while that engine was down. Fix: `crictl --timeout 60s`, with its error reported.
- Engines keep their caches between runs, so prefixes reused across experiments would not be new to the engines. Each experiment now has its own prefix salt (blend setting, scenario, fault, rate, seed), and a run fails if a prefix's first warm request hit the cache. The aborted idle attempts used salts that the reruns then avoided (`rerun1`, `rerun2`).

**Decisions**

- Window metrics compare the gateway's own log times (routing decision against the publisher reset), not the laptop's send times. The two clocks differed by 0.04-0.14 s in these runs.
- In a stream a prefix repeats, so overs on the other pod are reported separately; there were none.

**Not tested**: three or more pods (normalization is no longer 0/1); OOM-killed or liveness-probe restarts; the latency cost of a misrouted request; GPU engines; SGLang.

**Next**

1. Redraft the restart-window issue from these results.
2. Mock `/tokenize` reproduction.

## 2026-12-02 — Checking the restart reproduction before the issue

**Done**

- Upstream main is at `9ac4bd52171f`. `pkg/kvevent` and `pkg/cache/kvcache` are unchanged from the pin `5eb34877ee63`. No new issue or pull request since 2026-11-30 covers the restart window.
- Ran the Go reproduction on `9ac4bd52171f`, in Docker (`repro/engine-restart-window/go-test.Dockerfile`). It still fails with `purges = []`.
- Added `TestControlReadinessFlapKeepsPrefixes` to the reproduction. A NotReady flap with the same `restartCount` and container ID must purge nothing. It passes on `9ac4bd52171f`.
- Checked the test against a scratch change: an `isSamePod` that also returns false when a container's ID changes. The change was in a throwaway worktree and was not kept.

**Failed or found**

- The reproduction could not pass under that change. Its fixture check called `isSamePod(running, restarted)`, the function the change edits, so the check failed with "fixture must keep the pod subscribable...", not the assertion.
  - The check now compares the pod IPs directly.
  - With the scratch change, the reproduction and the control both pass, and so does the whole `pkg/kvevent` package (52 tests).
  - Without the change, the reproduction fails and the control passes.
- Code reading at `9ac4bd52171f` (not run):
  - No other path clears the restarted pod's entries before its first event batch. Nothing else purges or overrides them:
    - The informer passes the update to `OnPodUpdate`.
    - The sleep backstop purges only on an awake-to-asleep change.
    - Idle eviction in the sync index takes 20 minutes.
    - The router only adds prefixes.
    - The ZMQ SUB socket reconnects inside libzmq without a replay.
  - If the restarted engine's sequence-0 batch is lost, later batches whose sequence is at or below the old last sequence are dropped as duplicates (`zmq_client.go:412-415`). The window would then last until the new engine's sequence passes the old one.
  - An engine restarted inside its container by a supervisor changes neither `restartCount` nor the container ID. The AIBrix model runtime restarts engines that stay unready (`python/aibrix/aibrix/runtime/model_runtime.py`). A fix based on container status would not cover that case.
  - A sidecar such as `aibrix-runtime` that restarts would trigger a purge unless the check looks only at the engine container.

**Next**

1. File the restart-window issue.
2. Reproduce the mock `/tokenize` empty-prompt rejection.

## 2026-12-01 — Restart scenarios: the gateway routes to a restarted engine's empty cache

**Done**

- `harness.compare` classifies each request by the confirmed definition (`docs/design.md`, section 4) as match, over or under. The engine block size is read from `vllm:cache_config_info` (128).
- `harness.faults`:
  - Restarts an engine container inside its pod by stopping it with `crictl stop` on the kind node. The kubelet starts it again, and the pod keeps its name, UID and IP.
  - Deletes an engine pod.
- `harness.scenario`: warm the caches, inject one fault into the engine that served prefix 0, replay new sessions over the same prefixes, and classify every request. Unit tests: 23, all passing.
- Runs on the local cluster (AIBrix `5eb34877ee63`; two vLLM 0.34.0 CPU engines, `SmolLM2-135M-Instruct`; Docker Desktop VM 9.7 GiB, 10 CPUs). Each run has 2 shared prefixes, 4 sessions and 2 turns per phase, so 16 requests:

  | Scenario | Seeds | Runs | over | under | match |
  |---|---|---|---|---|---|
  | `restart_container` | 0, 1, 2 | 3 | 1 per run | 0 | 15 per run |
  | `delete_pod` | 0 | 1 | 0 | 0 | 16 |

  Command: `uv run python -m harness.scenario <fault> --seed <n>`. Run files in `runs/` (not committed).

**Findings**

- **After an engine restarts inside the same pod, the gateway keeps that pod's index entries until the engine publishes its first KV event, and routes on them.** In all 3 restart runs, the first request after the restart for the restarted engine's prefix went to that engine with a gateway match of 100 and an engine hit of 0. Timeline of seed 0:
  - 15:49:30: the container was stopped.
  - 15:50:07: it was Ready again, same IP.
  - 15:50:12.588: the request was routed to it with `matched_pods={...ljrs7:100}`.
  - 15:50:13.482: the gateway logged "KV event publisher ... restarted; resetting sequence and cached view" (`pkg/cache/kvcache/zmq_client.go:539`). This is the sequence-0 reset from #3140, triggered by the event batch of that very request. Later requests matched.
- Why: `OnPodUpdate` (`pkg/kvevent/manager.go`) purges a pod's entries only when its IP, model or LoRA changes or when it stops being subscribable. A container restart changes none of these: `restartCount` is not checked. #3402 keeps a pod's prefixes on purpose when it only loses readiness. The only remaining signal is the engine's first post-restart event, which vLLM publishes only after it has processed a request.
- How long the stale window lasts:
  - It starts when the pod is Ready again and ends at the first event batch.
  - With sequential requests it cost exactly one request per restart.
  - Not measured: concurrent load, where every request in the window would be affected, and an idle engine, whose stale entries would persist until it serves something.
  - Not tested: #3140 notes that a missed sequence-0 batch cannot be told apart from a duplicate, so a lost first batch could make the window longer.
- Pod deletion is handled: the replacement pod got fresh entries and all 16 requests matched (1 run).
- Duplicate search (2026-12-01, open and closed issues and PRs; terms "restart kv event", "container restart prefix", "restartCount", "stale prefix restart", "kv event sync restart", "publisher restarted"): no issue or PR covers this. Related: #3140, #3402, #2287.

- Minimal reproduction in `repro/engine-restart-window/`:
  - `repro.sh` runs on any cluster with KV-event sync and two vLLM pods. It warms a prefix, restarts the serving engine container in place with `kubectl exec <pod> -c vllm -- kill 1`, and resends the same request. Restarting through PID 1 keeps the pod and its IP and raises `restartCount`; the process exits cleanly (Completed, exit 0).
    - Result: 3 of 3 runs routed the request back to the restarted engine with gateway `matched_pods={...:100}` and 0 prefix-cache hit tokens on that engine.
  - `restart_repro_test.go` is a Go test against `pkg/kvevent` at `5eb34877ee63`. It sends `OnPodUpdate` the two updates of an in-place restart (NotReady, then Ready with `restartCount` 0 -> 1, same IP) and expects one `RemovePrefix` for the pod.
    - It fails for that reason: `purges = []`.
    - `run-unit-test.sh` runs it in Docker, reusing the apt layers and the Go module cache of the gateway image build. The second run downloaded no modules; the first run's downloads were not checked.
  - A fourth `repro.sh` run, on the other engine pod, reproduced it again (4 of 4 in all).
- Upstream check against `vllm-project/aibrix` main at `5405744311d9` (17 commits after the pin):
  - None of those commits touch `pkg/kvevent` or `pkg/cache/kvcache`. The Go test fails the same way on `5405744311d9`.
  - No open or closed issue or pull request reports this window. Searched: restart, restartCount, OnPodUpdate, stale prefix, publisher restart, AllBlocksCleared, purge prefix cache, container restart, and similar terms.
  - Closest related work:
    - #3140 added the seq-0 reset and notes that a missed zero batch cannot be detected.
    - #2287, closed by #2735, is the same shape for a cache reset or sleep without a restart. It also notes that vLLM publishes KV events only from inside a scheduler step.
    - #3402 keeps a pod's subscription and prefixes when it only loses readiness, so a fix must tell a container restart apart from a readiness flap.
  - The pull-request template now requires live-cluster evidence for routing changes from external contributors. Local kind clusters qualify.
- Concurrent burst after a restart (`docs/design.md`, section 4, confirmed the same day):
  - The engines now run with `--enable-prompt-tokens-details`, so each response carries the request's `cached_tokens`.
  - Command: `uv run python -m harness.scenario burst --seed N` for N = 0, 1, 2. Setup: K = 12 prefixes; two vLLM 0.34 CPU engines (SmolLM2-135M, block size 128) on kind; AIBrix `5eb34877ee63`.
  - Results:

    | Seed | Prefixes on the victim | Burst match | Burst over | Over on the victim | Gateway reset after the burst was sent |
    |---|---|---|---|---|---|
    | 0 | 6 | 6 | 6 | 6 | 1.7 s |
    | 1 | 6 | 6 | 6 | 6 | 1.8 s |
    | 2 | 6 | 6 | 6 | 6 | 2.8 s |

  - Both consistency checks passed in all three runs: per-request `cached_tokens` equalled the counter delta in the warm phase, and the per-pod sum equalled the counter delta over the burst.
  - Every burst request for a prefix the victim held was routed to it on the stale entries, with `G` = 100 (85 for one 7-block prompt) and `E` = 0. With requests that arrive together, the window covers all of them, not one.
  - The gateway's reset came about 2 s after the burst was sent, before any burst request finished. The first batch is published after the engine's first scheduler step, not after a whole request.
  - The victim's requests finished 9.1 to 10.6 s after sending; those on the other pod finished after 4.8 to 7.5 s. This was observed on CPU engines only and is not claimed as a latency result.
  - The three runs are not independent placements. The prefixes depend only on their ID, and new prefixes are placed the same way each time, so the victim held the same six prefixes in every run. The seed changes only the user questions.
- A smoke run with K = 4 (`runs/smoke/`) found the same thing on a smaller scale: the victim held 2 prefixes, and both were over.

**Failed or not done**

- The runs use the harness configuration with auto-blend off (`docs/design.md`, section 4). With the default blend, stale entries still raise the restarted pod's prefix-cache score, but how often that changes the routing decision has not been measured.
- Requests that arrive spread over the window (rather than together), an idle engine after restart, and a lost first batch were not run.
- The Go test was not run against a fixed `OnPodUpdate`. No fix is written before the issue is accepted.

**Next**

1. Issue draft for the restart window, carrying the reproduction in its own text.
2. Reproduce the mock `/tokenize` empty-prompt rejection.
3. Decide whether to stay on AIBrix or switch to llm-d-router (end of checkpoint 1).

## 2026-11-30 — Harness language; local cluster; vLLM CPU spike

**Done**

- Wrote down the harness-language options and the two candidate defects in `docs/design.md` (sections 5.2 and 7).
- Local cluster scripts in `cluster/`: a one-node kind cluster (`kindest/node:v1.32.0`), with AIBrix built from `../aibrix` at `5eb34877ee63`.
  - Installed: the controller-manager, the gateway plugins, Redis, Envoy Gateway v1.2.8, and three mocked vLLM pods for `llama2-7b`.
  - Left out of AIBrix's `config/default`: metadata-service, gpu-optimizer and kuberay-operator, which the gateway's cache and load view does not use. As a result, `/v1/models` through the gateway has no backend.
  - The mock runs without its `aibrix-runtime` sidecar.
- First run on a Mac with Docker Desktop (VM: 9.7 GiB, 10 CPUs): `cluster/up.sh` took about 18 minutes, most of it building images and pulling.
- `cluster/smoke.sh` returned HTTP 200 through the gateway with `routing-strategy: prefix-cache`. The `target-pod` and `target-pod-ip` response headers name the pod that served the request, which gives the harness a way to record routing decisions.
- vLLM CPU spike (`docs/design.md`, section 5.1). It worked. `cluster/vllm/up.sh` adds two vLLM 0.34.0 CPU engines (`vllm/vllm-openai-cpu:v0.34.0-arm64`, model `HuggingFaceTB/SmolLM2-135M-Instruct`) that publish KV events, and turns on KV-event sync in the gateway.
  - The gateway subscribed to both engines, and the startup replay succeeded for both.
  - Six chat requests with a 674-token shared system prompt all went to the same pod. That pod: 3200 prefix-cache hits out of 4048 queried tokens, and one `BlockStored` batch received by the gateway, with 0 missed. The other pod served nothing. One run, checked by hand.
- First part of the harness (Python, `harness/`): a seeded multi-turn, shared-prefix workload and a sequential replay (`uv run python -m harness.replay`). Each request records:
  - the routing decision (`target-pod`);
  - the gateway's per-pod prefix-match percentage, from its log, joined by `request-id`;
  - each engine's prefix-cache counter change.

  Unit tests: `uv run --group dev pytest` (9 tests).
- Gateway configuration for the harness in `cluster/aibrix-kvsync`: KV-event sync on, `-vmodule=router=4`, and auto-blend off.
- Replay with 4 sessions, 2 shared prefixes and 3 turns (12 requests, seed 0) on freshly restarted engines:
  - The two prefixes went to different pods.
  - For all 12 requests, the gateway's match percentage on the chosen pod equalled the engine's hits converted to the same scale. For example, the gateway reported 85 and the engine hit 768 of 912 tokens: 6 of 7 full 128-token blocks.
  - One run. No divergence is claimed: the comparison definition (`docs/design.md`, section 4) is a proposal awaiting confirmation.

**Decisions**

- The harness is written in Python (`docs/design.md`, section 5.2). It shares no code with the gateway, so a mistake built into AIBrix's own Go types cannot also hide in the harness. The checkpoint-2 fake publisher can follow vLLM's Python publisher (`vllm/distributed/kv_events.py`) closely. Fixes, regression tests and Go benchmarks stay in Go in the AIBrix fork.

**Findings**

- Waiting on a Deployment's `Available` condition is not enough for the gateway plugins. They run one replica with `maxUnavailable: 1`, so the Deployment reports Available while no pod is ready. The first run of `up.sh` returned before the gateway plugins and the Envoy proxy were ready. The script now uses `kubectl rollout status` and also waits for the Envoy proxy Deployment.
- vLLM 0.34 takes the KV-event settings as one JSON argument, `--kv-events-config` (fields in `vllm/config/kv_events.py`). The flags in AIBrix's `docs/source/features/scaling-performance/kv-event-sync.rst` (`--enable-kv-cache-events`, `--kv-events-publisher`, ...) are not accepted by the vLLM 0.34 CLI. Possible doc issue; no duplicate search yet.
- KV-event sync needs three gateway settings, not the two the AIBrix doc lists: `AIBRIX_PREFIX_CACHE_KV_EVENT_SYNC_ENABLED=true`, `AIBRIX_PREFIX_CACHE_USE_REMOTE_TOKENIZER=true`, and `AIBRIX_PREFIX_CACHE_TOKENIZER_TYPE=remote`. AIBrix's gateway deployment sets the last one to `character`.
  - With only the first two set, cache initialisation fails with "KV event sync requires AIBRIX_PREFIX_CACHE_TOKENIZER_TYPE=remote" (`pkg/cache/kv_event_manager_zmq.go`).
  - Yet the prefix-cache router still logs `kv_sync_enabled=true` (`pkg/plugins/gateway/algorithms/prefixcache/router.go`).
  - `pkg/kvevent/manager.go`, `validateConfiguration`, checks only the remote-tokenizer flag.
  - Three places validate the same configuration differently. How the router behaves when it believes KV sync is on but the index was never initialised has not been checked. Possible issue candidate; not yet investigated or searched for duplicates.
- Memory on the laptop:
  - With a 3 GiB limit and `torch.compile` on, both engine pods were OOM-killed (exit 137) right after allocating the 1 GiB KV cache.
  - With `--compilation-config={"mode":0}` and a 4 GiB limit, one engine uses about 2.7 GiB of anonymous memory plus about 1 GiB of reclaimable file cache.
  - Two engines leave the node at about 8.3 of 9.7 GiB. A third pod does not fit, so the Deployment uses the `Recreate` strategy.
  - `VLLM_ENABLE_V1_MULTIPROCESSING=0` did not merge the engine-core process into the API server in this image, so it was removed.
- A bare `prefix-cache` request is routed as `prefix-cache:5,load-balance:4` by default (auto-blend, `appendLoadBalanceBlend` in `pkg/plugins/gateway/algorithms/router.go`). The blended path scores pods through `ScoreAll` and logs no per-pod prefix match. With both auto-blend load-balance weights at 0, the prefix-cache router's own `Route` runs and logs `matched_pods` per request.
- A global `-v=4` on the gateway does not work for this. Metric-refresh lines every 50 ms rotated the container log within seconds, and the routing lines of a 12-request run were lost. `-vmodule=router=4` limits verbosity 4 to the two `router.go` files.
- klog writes map values as JSON objects (`matched_pods={"default/pod":100}`), not as `map[...]`. The first parser assumed the latter.
- The first two replays (with auto-blend on) sent every request to one pod, and the gateway recorded no per-pod match. They are superseded by the run above.

**Failed or not done**

- The fixed wait logic was verified only by re-running `up.sh` on the existing cluster (`SKIP_BUILD=1`). It has not been tested on a fresh cluster.
- KV-event sync is off in the base install (`cluster/up.sh`); `cluster/vllm/up.sh` turns it on. The mock publishes no KV events.
- `cluster/vllm/up.sh` was run once end to end, but that run timed out on the OOM-killed pods. The final manifest was applied by hand, and the script was then re-run on the running cluster. It has not been run from a fresh cluster.
- Whether the six requests went to one pod because of the index or because of load balancing was not separated; that needs the harness and a control run.

**Next**

Checkpoint 1 target: AIBrix runs locally; vLLM CPU spike done; the harness replays shared-prefix requests and injects restarts; the two candidate defects verified or rejected; issues filed for the confirmed ones.

1. ~~Local cluster scripts~~ (done, see above).
2. ~~vLLM CPU spike~~ (done, see above).
3. Reproduce the mock `/tokenize` empty-prompt rejection on the cluster, and search for duplicates.
4. Harness: replay shared-prefix requests and record the routing decision for each one. Define what is compared with engine state and what counts as a divergence.
5. Harness: inject restarts (engine container restart in the same pod, and pod deletion).
6. Verify or reject the restart candidate, on CPU engines if the spike worked, otherwise on one rented L4. If it is confirmed, write a minimal reproduction.
7. Issues for the confirmed candidates.
8. Decide whether to stay on AIBrix or switch to llm-d-router.

## 2026-11-29 — Reading the KV-event path

**Done**

- Read the KV-event path at `5eb34877ee63`:
  - `pkg/utils/syncprefixcacheindexer/events.go`;
  - the pod lifecycle handlers in `pkg/kvevent/manager.go`;
  - the sequence handling in `pkg/cache/kvcache/zmq_client.go`.

**Findings**

- Candidate defect: an engine restart inside the same pod may leave stale index entries (`docs/design.md`, section 7). Not verified.
- `AllBlocksCleared` in `syncprefixcacheindexer` is an empty placeholder. Its handler `ProcessAllBlocksCleared` is not called outside tests, and its comment says the event is "not implemented". In fact the event is handled on a different path: `pkg/kvevent/handler.go` → `PurgePodPrefixCache` → `RemovePrefix`. This is a stale comment plus dead code: a low-value cleanup that has not been filed.

## 2026-11-28 — Kickoff

**Done**

- Checked the plan's time-sensitive facts against GitHub and vendor pages:
  - AIBrix: v0.8.0 is still the latest release, about 5,200 stars, Apache-2.0.
  - Contribution rules: the issue-first policy and the templates are unchanged since late October, and a DCO check runs on pull requests.
  - The precedent fix, #2907, merged in 4 days.
  - Modal GPU prices are unchanged.
- Read the AIBrix source at `5eb34877ee63` to see how the gateway learns engine KV state (`docs/design.md`, section 3).

**Findings**

- The mocked vLLM app publishes no KV events. On the laptop, the gateway's cache index cannot be compared with engine state using the mock alone.
- The mock's `/tokenize` fails the gateway's remote-tokenizer health probe, because the probe sends an empty prompt and the mock returns 400. The mock also rejects chat-form tokenize requests. Without the simulator, its token IDs do not depend on content. Found by source reading only; not run. This could be a small, clear issue candidate: the mock does not behave like vLLM's `/tokenize` contract. No duplicate was found.
- `test/kv-event-sync-e2e.rst` refers to a test file that no longer exists.
- KV-event fault handling has had many recent fixes (#3140, #3203, #3385, #3114, #3125). Fault-only defects may be harder to find than planned.
- The vLLM CPU image for arm64 exists (`vllm/vllm-openai-cpu:v0.34.0-arm64`). Whether it runs under Docker Desktop with KV events enabled has not been tested.

- Set up the local environment:
  - Forked AIBrix and cloned it to `../aibrix` (`origin` is the fork, `upstream` is `vllm-project/aibrix`).
  - Pinned AIBrix commit: `5eb34877ee63`, the same commit the source reading used.
  - Docker Desktop is running with a VM of about 9.7 GiB of memory and 10 CPUs.
  - kind is installed.

**Failed or not done**

- Nothing has been run on a cluster yet.

**Decisions**

- How the laptop gets engine KV state (`docs/design.md`, section 5.1). Decided: run a vLLM CPU spike in week 1, capped at one day. If it fails, wait for real engines on rented GPUs. Build a harness-side fake publisher in week 2.
- Still open: whether the harness is written in Go or Python (`docs/design.md`, section 5.2).
