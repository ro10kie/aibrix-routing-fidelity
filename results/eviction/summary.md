# Summary: eviction

Written by `uv run python -m harness.wrapup summary eviction` from the run files below (git-ignored, under `runs/`); `summary.json` holds the same data. Do not edit by hand.

`WORKLOG.md@<commit>:<line>` is that line of `WORKLOG.md` as of the commit (`git show <commit>:WORKLOG.md`); new entries go on top and move the lines of later versions.

**Finding:** Eviction leaves the gateway's view correct; a prefix-cache reset of an awake, idle engine leaves one stale over-estimate per reset

## Headline numbers

- eviction probes where the gateway's score on the routed pod equalled the engine's hit; 0 mis-routes, 0 probes routed before the gateway had the engines' events (value: 24 of 24; runs: 3; source: `harness.evictcheck.result(run, records, subs, gateway_log_lines, block_size, pods) counts.type, summed over the evict runs; counts.misroute and counts.lag, summed likewise`; WORKLOG.md@45a5a84:1903)
- runs where a reset of an awake, idle engine's prefix cache left exactly 1 over-estimate, at the first probe routed to the reset pod (value: 3 of 3; runs: 3; source: `harness.evictcheck.result(run, records, subs, gateway_log_lines, block_size, pods) probes[].kind and target_pod, with first_probe_to_victim as in harness.evict.Runner.checks`; WORKLOG.md@45a5a84:1904)
- probes of those runs matched; the rest are those over-estimates (value: 21 of 24; runs: 3; source: `harness.evictcheck.result(run, records, subs, gateway_log_lines, block_size, pods) counts.type, summed over the evict-reset runs`; WORKLOG.md@45a5a84:1904)

## Derived numbers

- After the reset the view stayed stale for 11.62, 10.14, 10.23 s (10.1 to 11.6 s), until the first probe routed to the reset pod, with no request to that pod in between (method: per evict-reset run: sent_utc of the first probe record with served_by == run.victim minus run.reset_utc, from the run rows; no harness function prints it; WORKLOG.md@45a5a84:1911)

## Where the run files differ from WORKLOG.md

- The run rows do not record the gateway's commit in its image: the tag is aibrix/gateway-plugins:nightly. The AIBrix commit here is the run rows' pinned_commit; at run time harness.evict.gateway_image_problems compared the running image with the local build of that commit and found no problem in any run (gateway_problems empty). Image digest 1e0e4450bb2a, as WORKLOG.md@45a5a84:1887 names it.
- The run files do not record the hardware (WORKLOG.md@45a5a84:1889 says so); it is taken from WORKLOG.md@45a5a84:1888-1889.

## Provenance

- Runs: 6
- AIBrix (the gateway that ran): `1d3b1b005a06f3c548f672aee8a400a1054dbc0d`
- Harness: `040a76f79b49a95fa2828f93554864a761f28bba`
- Hardware: Local kind v1.32.0 cluster, one node, in a Docker Desktop VM (9.7 GiB, 10 CPUs); two vLLM 0.34.0 CPU engines (SmolLM2-135M-Instruct, 64 KV blocks of 128 tokens); no GPU (source: WORKLOG.md@45a5a84:1888-1889)

## Run files

| file | bytes | sha256 |
|---|---:|---|
| `runs/evict/20261207T214922Z-evict.jsonl` | 264,540 | `37e88b0d2cb8151aca27dff45fae5c678390ba5d8dfc41f6d6c584fcb075658c` |
| `runs/evict/20261207T214922Z-evict.gateway.log` | 55,275 | `024a1fc1a2345d44d2bee060fdafa2e0c624b384297961f79d65c26741e89236` |
| `runs/evict/20261207T215131Z-evict.jsonl` | 286,297 | `f2c7c0540c09d2ed5ca2780f1ba92d852f9533ff2cb917f943c16ff966f015fd` |
| `runs/evict/20261207T215131Z-evict.gateway.log` | 56,361 | `93a05d7dde562eae5b8a25365095d8c0d39fa709b3c97af9d0aa7b07b2168be2` |
| `runs/evict/20261207T215347Z-evict.jsonl` | 275,171 | `7d39c304f8673f0847388339da675990bf4cf95202078dcda336fb116901b3ce` |
| `runs/evict/20261207T215347Z-evict.gateway.log` | 55,961 | `999e9dbaba8b72e4d4908e7aa3ed51ff8cc658de6b1e52df1eb0a1702b81a379` |
| `runs/evict/20261207T215616Z-evict-reset.jsonl` | 209,631 | `fadfff32997a4f466c80a7fc410cc8b976dec2f1616234948d82806d02fdb1e3` |
| `runs/evict/20261207T215616Z-evict-reset.gateway.log` | 53,234 | `ee6dbded932bd333dd6a8f8a00ae0e8023346e4b8461b11ab5d25b19b9de600d` |
| `runs/evict/20261207T215817Z-evict-reset.jsonl` | 205,887 | `106a8b6fb5bc90f28fc9d577174b123f17b16292b9706b26e9babebe6463f861` |
| `runs/evict/20261207T215817Z-evict-reset.gateway.log` | 53,234 | `fc960f0e46995118e8ca289073e7b8a48a267a29a06a28287027ffa98f88af85` |
| `runs/evict/20261207T220004Z-evict-reset.jsonl` | 209,594 | `d51b23cf7be4abd2d97fbb4d5b077108b7d9b3e2a2a829b69d438c4258d70fe9` |
| `runs/evict/20261207T220004Z-evict-reset.gateway.log` | 53,233 | `b3d7383f49238f3b75be0fba80b00b01a9048bb63d949a6ea47d5f668281157c` |
| `runs/evict/runs.jsonl` | 510 | `2a33a0b8f806ae4d5f00908e34a2e5e3f4dc91369432ad8db18cfcc82571bd6a` |

## Command

```
uv run python -m harness.wrapup summary eviction
```
