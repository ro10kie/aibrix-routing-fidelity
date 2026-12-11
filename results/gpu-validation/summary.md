# Summary: gpu-validation

Written by `uv run python -m harness.wrapup summary gpu-validation` from the run files below (git-ignored, under `runs/`); `summary.json` holds the same data. Do not edit by hand.

`WORKLOG.md@<commit>:<line>` is that line of `WORKLOG.md` as of the commit (`git show <commit>:WORKLOG.md`); new entries go on top and move the lines of later versions.

**Finding:** The laptop's restart, eviction and reset results hold on two vLLM engines on NVIDIA L4 GPUs (block size 64), with the gateway at the pin, which contains the fix. Limits: only that gateway ran, not the base without the fix, so the base's stale window after a restart was not reproduced on GPUs; the restart was a stand-in's (docs/design.md 5.9 P4a and 5.12): vLLM's process group on Modal was killed, and the stand-in pod that carries the engine's labels and forwards its ports restarted its container in place once the engine stopped answering, so the engine was not a container of the restarted pod; whether async scheduling was on was not read

## Headline numbers

- runs valid on two vLLM engines on Modal NVIDIA L4 GPUs (restart, evict, evict-reset; seeds 0-2 each); no spare seed used (value: 9 of 9; runs: 9; source: `harness.modal_validate.run_valid(harness.modal_validate.read_rows(p)) for each GPU run file; seeds from the session file's runs list`; WORKLOG.md@45a5a84:1614)
- stale requests after a restart, in every run, with the gateway at the pin, which contains the fix (#3774, 4aa5a934): it unsubscribed the restarted pod before any request was routed to it, then subscribed and replayed (seed 2: no request reached the restarted pod; its 2 stale scores were 0) (value: 0; runs: 3; source: `harness.modal_validate.outcome(rows)['stale'], ['pattern'], ['routed_after'] and ['stale_scores'] for the three restart run files`; WORKLOG.md@45a5a84:1643-1644)
- eviction probes matched (gateway score equal to the engine's hit); no mis-route, no lag (value: 24 of 24; runs: 3; source: `harness.modal_validate.outcome(rows)['types'], ['misroute'], ['lag'] for the three evict run files`; WORKLOG.md@45a5a84:1647)
- over-estimate per run after a reset of an idle engine's cache, in every run: the first probe routed to the reset pod (index 16); the other 21 probes matched (value: 1; runs: 3; source: `harness.modal_validate.outcome(rows)['types'], ['first_probe_to_victim'], ['first_probe_kind'] for the three evict-reset run files`; WORKLOG.md@45a5a84:1650)

## Derived numbers

- Restart: the gateway logged Unsubscribed 0.980, 1.381, 1.801 s after the stand-in container's start (seeds 0, 1, 2; WORKLOG: 1.0, 1.4, 1.8 s) (method: verification.patterns[fault.pod].unsubscribed_utc minus fault.container_started_utc (whole seconds) in each restart run file; WORKLOG.md@45a5a84:1643)
- Restart: Subscribed and Replayed 51.35, 61.32, 56.35 s after Unsubscribed (seeds 0, 1, 2; WORKLOG: 51 to 61 s) (method: verification.patterns[fault.pod].subscribed_utc minus unsubscribed_utc in each restart run file; WORKLOG.md@45a5a84:1643)

## Where the run files differ from WORKLOG.md

- Wording, not a number (WORKLOG.md@45a5a84:1643): the entry says Subscribed and Replayed came 'once it was Ready'. In the run files subscribed_utc is 1.93, 1.63, 1.03 s before the fault row's ready_utc (seeds 0, 1, 2). ready_utc is when the harness's poll saw the pod Ready (harness.faults._wait_pod), an upper bound on the pod's Ready time.
- The gateway's image is recorded as aibrix/gateway-plugins:nightly (image id sha256:1e0e4450bb2a…): its tag holds no commit. The commit 1d3b1b00 comes from the evict and evict-reset files' pinned_commit, whose gateway_problems check (harness.evict.gateway_image_problems at the run commit) found the running image to be the local build of that commit; the restart files record the same image id in expected_gateway. aibrix_commit (the fork checkout's HEAD) records the same commit. WORKLOG.md@45a5a84:1605 names the gateway as the pin 1d3b1b00 (local :nightly, the pinned build), which contains the merge of #3774, 4aa5a934; the laptop's restart runs it is compared with ran the fix at the pull request's head.
- vLLM 0.34.0 and the image digest sha256:20fdb089… (WORKLOG.md@45a5a84:1600) are not in the .jsonl files or in the session's .json file. The engine version 0.34.0 is in runs/gpu-validate/session.log, the session's console log: its 23 engine startup lines all name v0.34.0. The digest is in none of the GPU run files or the session's files; it is harness/modal_engines.py's IMAGE_REF at the recorded harness commit ed13139.
- The table command at WORKLOG.md@45a5a84:1619 has the placeholder '--laptop <those files>'. They are the six runs/evict/2026*-evict*.jsonl files (the glob runs/evict/*.jsonl also takes runs/evict/runs.jsonl, and modal_validate.table then fails) and three runs/arm-h2 restart files; WORKLOG.md@45a5a84:1616 names arm H at c0aa8a82 but not its directory (runs/arm-h2, not runs/arm-h). The laptop runs' builds: the restart files gateway image tag c0aa8a82, harness 6528736e; the evict and evict-reset files gateway pinned_commit 1d3b1b00 (image tag nightly), harness 040a76f7. `aibrix` and `harness` here list the GPU runs only.
- Cost (smoke $0.30, runs $0.83, total $1.13; WORKLOG.md@45a5a84:1665-1669): not in the run files; it came from Modal's billing report and cannot be recomputed.

## Provenance

- Runs: 9
- AIBrix (the gateway that ran): `1d3b1b005a06f3c548f672aee8a400a1054dbc0d`
- Harness: `ed13139543d020b24d97812aed1d584cc85e9a59`
- Hardware: 2 vLLM engines on Modal, one NVIDIA L4 each (driver 620.70.06, 23034 MiB), 128 KV blocks of 64 tokens per engine; the gateway and the stand-in pods on the laptop's local kind cluster (source: runs/gpu-validate/20261208T024909Z-gpu-session.json: engines.<e>.gpu (model, driver, memory), engines.<e>.cache.block_size and .num_gpu_blocks; Modal and the kind cluster: WORKLOG.md@45a5a84:1600-1605)

## Run files

| file | bytes | sha256 |
|---|---:|---|
| `runs/gpu-validate/20261208T022121Z-scenario-modal_kill.jsonl` | 31,204 | `53d89a5e5b466cc080613fa5ae9a68c5b3b2c074fe429574d42e2c1e548ce1e2` |
| `runs/gpu-validate/20261208T022443Z-scenario-modal_kill.jsonl` | 31,107 | `e934319ab6645cd50830608b620fe17535149ba0a67cf7060af481afa549885f` |
| `runs/gpu-validate/20261208T022800Z-scenario-modal_kill.jsonl` | 31,175 | `85c285aa640446bac6e7422d8d814a5be6b0103f566fa43c78fdaeb4821d4b0a` |
| `runs/gpu-validate/20261208T022957Z-evict.jsonl` | 256,721 | `c2f18b3f12a1aac62cfb39df4fada74f2466210dc0bf05e2f3ef7264412b291b` |
| `runs/gpu-validate/20261208T023329Z-evict.jsonl` | 249,506 | `ffd79ae5f5fdc81d27c9c8aa72c553d1bda2f2c3d7427b9a67674c774358d9b6` |
| `runs/gpu-validate/20261208T023653Z-evict.jsonl` | 263,309 | `a6a94842296dbbfd1671c34d0cd2fcbcff73b059849459900800b7807c0a4e64` |
| `runs/gpu-validate/20261208T024027Z-evict-reset.jsonl` | 224,482 | `5b632790168c04d8a6acf68b9f6172ab4ba6eadbf903b3c9cf86ad9d6653bd63` |
| `runs/gpu-validate/20261208T024320Z-evict-reset.jsonl` | 215,597 | `79373a19e6587cea3733512bfb3bb7efeecaed6c7ce89564a5537b0ed9b71b8e` |
| `runs/gpu-validate/20261208T024608Z-evict-reset.jsonl` | 210,732 | `1409888ed2c3a1ca40d66ccf6250e8934577786e85e5d9305b5f8edcdb9a641e` |
| `runs/gpu-validate/20261208T024909Z-gpu-session.json` | 10,664 | `a31a590e9432fae5a4c22c52b8a508e9ebcc6f54e06d24a29cb0093105e0c10e` |
| `runs/gpu-validate/session.log` | 1,227,742 | `a5b222295d5775c74df31a3f18e8b5ec142cafd43ca3dcf06e27037f32bed015` |
| `runs/gpu-validate/table.md` | 4,198 | `a67953b5754e1a1c699858997bcb0d9cf828f9391861415f466a31f771ea778e` |
| `runs/evict/20261207T214922Z-evict.jsonl` | 264,540 | `37e88b0d2cb8151aca27dff45fae5c678390ba5d8dfc41f6d6c584fcb075658c` |
| `runs/evict/20261207T215131Z-evict.jsonl` | 286,297 | `f2c7c0540c09d2ed5ca2780f1ba92d852f9533ff2cb917f943c16ff966f015fd` |
| `runs/evict/20261207T215347Z-evict.jsonl` | 275,171 | `7d39c304f8673f0847388339da675990bf4cf95202078dcda336fb116901b3ce` |
| `runs/evict/20261207T215616Z-evict-reset.jsonl` | 209,631 | `fadfff32997a4f466c80a7fc410cc8b976dec2f1616234948d82806d02fdb1e3` |
| `runs/evict/20261207T215817Z-evict-reset.jsonl` | 205,887 | `106a8b6fb5bc90f28fc9d577174b123f17b16292b9706b26e9babebe6463f861` |
| `runs/evict/20261207T220004Z-evict-reset.jsonl` | 209,594 | `d51b23cf7be4abd2d97fbb4d5b077108b7d9b3e2a2a829b69d438c4258d70fe9` |
| `runs/arm-h2/20261206T065054Z-scenario-restart_container.jsonl` | 30,340 | `430debdffd82aab48be1b09ea624d895b7a7fc67d99a2bb8c79725b2aafb4805` |
| `runs/arm-h2/20261206T065159Z-scenario-restart_container.jsonl` | 29,913 | `713ed5b5a4fac255e28149ad1424b4fb4951c6aa1195b283dc10507c5003eb66` |
| `runs/arm-h2/20261206T065304Z-scenario-restart_container.jsonl` | 29,755 | `b57b5af43c61f72f77a709b98caade5b2f7d63b0171d97134f8815cbe654cea9` |

## Command

```
uv run python -m harness.wrapup summary gpu-validation
```
