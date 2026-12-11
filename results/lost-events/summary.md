# Summary: lost-events

Written by `uv run python -m harness.wrapup summary lost-events` from the run files below (git-ignored, under `runs/`); `summary.json` holds the same data. Do not edit by hand.

`WORKLOG.md@<commit>:<line>` is that line of `WORKLOG.md` as of the commit (`git show <commit>:WORKLOG.md`); new entries go on top and move the lines of later versions.

**Finding:** Blackouts that the gateway's connection notices are repaired from the engine's buffer once the engine publishes again, or end in a cleared view when the replay fails; a half-open KV-event subscription is never noticed, and the gateway keeps routing on its stale view

## Headline numbers

- blackouts the connection notices (a reset) after which the gateway's connection to the engine was open again on a new local port, in 9 of 9 runs: at the harness's first or second poll, at most 0.62 s after polling began, which is after the rule's removal and a listing of the rules; the harness polls every 0.5 s, so 0.62 s is an upper bound, not a reconnect time. With the replay reachable the gap was replayed once the engine published again (6 runs; 0, 1, 1 over-estimates before that in blackout-idle); with it blocked the victim's view was cleared (3 runs: under-estimates 1, 2, 3, mis-routes 2, 2, 3, no over-estimate) (value: 9 of 9; runs: 9; source: `run.blackout.reconnect_s (harness.lost.Runner.wait_connection, a reading every 0.5 s) and the gateway's local ports in run.blackout.conn.before and .after of the 9 reset runs in runs/lost; the stream_lines, probes[].kind and counts.misroute of harness.lostcheck.result(...) on each`; WORKLOG.md@45a5a84:1521-1538)
- probes over-estimated under a half-open subscription (2, 5, 5 of 8 per run), which the gateway never noticed: no Missed, reconnect or replay line after subscribing (value: 12 of 24; runs: 3; source: `harness.lostcheck.result(...)['counts']['type'] and ['stream_lines'] on runs/lost/*-halfopen.jsonl and their gateway logs`; WORKLOG.md@45a5a84:1540-1541)
- minimal reproductions with a REJECT rule where the gateway processed 0 batches from the engine and scored 0 for prompts it held; 3 of 3 controls recovered (value: 3 of 3; runs: 6; source: `the score, processed-count and RESULT lines of repro/halfopen-subscriber/repro.sh (MODE=halfopen|control), read by harness.wrapup.lost.parse_repro`; WORKLOG.md@45a5a84:1416-1417)
- partitions that outlast the engine's TCP retransmission timeout (tcp_retries2 5, 60 s) and leave the same state: the engine's end gone at the lift, no events received; 3 of 3 controls (at 15) received events (value: 3 of 3; runs: 6; source: `the score, processed-count, lift and RESULT lines of repro/halfopen-subscriber/repro.sh (MODE=partition|partition-control), read by harness.wrapup.lost.parse_repro`; WORKLOG.md@45a5a84:1347-1348)

## Derived numbers

- Of the 12 halfopen over-estimates, 6 were on prefixes the victim had lost blocks of by the lift; the other 6 (seed 1: probes 37, 40, 42; seed 2: probes 39, 40, 41) were still held in full then (method: harness.kvevents.EngineRecord rebuilt from the victim's subscriber batches up to run.blackout.seq_at_lift; held_blocks(probe token_ids, block_size) compared with run.shared_blocks[prefix_id] (harness.wrapup.lost.cascade); WORKLOG.md@45a5a84:1542-1543)
- The last over-estimate of each halfopen run came 48.6, 55.5, 54.9 s after the lift; seeds 1 and 2 ended there, and in seed 0 three probes followed, all matches (method: the probe's request sent_utc minus the utc of the 'delete' step of the first rule in run.blackout.log, for the last probe classified over by harness.lostcheck.result; WORKLOG.md@45a5a84:1546)

## Where the run files differ from WORKLOG.md

- WORKLOG.md@45a5a84:1521 says the gateway 'connected again within 0.04 to 0.62 s'. These are the times at which the harness's poll first saw the new connection: 0.04 to 0.05 s in 6 runs (the first poll, which ends before the first 0.5 s sleep) and 0.6 to 0.62 s in 3 (the first or second poll), counted from after the rule's deletion and the listing that follows it; the connection may have been open earlier. They bound the reconnect from above; they do not measure it.
- The halfopen runs also record run.blackout.reconnect_s (0.04, 0.05, 0.04 s). It is not a reconnect: the gateway's side still had the connection from before the blackout, on the same local port, at the end of its 30 s wait (WORKLOG.md@45a5a84:1526).
- WORKLOG.md@45a5a84:1542-1543 does not say what a prefix held in full is measured against. With the prefix's shared blocks (run.shared_blocks) the split is 6 and 6; with the probe's full blocks of its whole prompt (B) it is 7 and 5. No harness command prints this split.
- WORKLOG.md@45a5a84:1546 reports 49, 56 and 55 s after the lift with no time origin; from the rule's delete to the probe's send the run files give 48.6, 55.5, 54.9 s, which round to those.
- The gateway image's tag (nightly) names no commit. In the lost-event runs the AIBrix commit is the run row's pinned_commit, which each run's own check (harness.evict.gateway_image_problems, empty in 12 of 12 runs) tied to the running gateway's image ID; WORKLOG.md@45a5a84:1488 names the same commit. The repro.sh outputs record only that image ID and no AIBrix commit; theirs is the same image ID as the lost-event runs'.
- The repro.sh outputs record no harness or script commit. The partition runs' script commit baaa57c comes from WORKLOG.md@45a5a84:1320 only; the counted REJECT runs (05:18Z to 05:37Z) ran before repro.sh was first committed (2bd3ceb, 05:37:45Z), and WORKLOG names no script commit for them.
- The hardware is not recorded in the run files; it is quoted from WORKLOG.md@45a5a84:1487-1489, and from WORKLOG.md@45a5a84:1336 and WORKLOG.md@45a5a84:1407-1408 for the reproduction and partition runs.

## Provenance

- Runs: 24
- AIBrix (the gateway that ran): `1d3b1b005a06f3c548f672aee8a400a1054dbc0d`
- Harness: `4e7a0e8659a9b3497b20930d7a8f9f8d32e5d0cb`
- Hardware: kind cluster, one node, Kubernetes v1.32.0 in Docker Desktop's VM (node kernel 7.0.14-linuxkit); two vLLM 0.34.0 CPU engines (vllm/vllm-openai-cpu:v0.34.0-arm64) serving SmolLM2-135M-Instruct, 64 KV blocks of 128 tokens in the lost-event runs; no GPU (source: WORKLOG.md@45a5a84:1487-1489 (the lost-event runs; WORKLOG.md@45a5a84:1407-1408 and WORKLOG.md@45a5a84:1336 give the same cluster and engines, without the block override, for the reproduction and partition runs); not recorded in the run files)

## Run files

| file | bytes | sha256 |
|---|---:|---|
| `runs/lost/20261208T035418Z-blackout-idle.jsonl` | 289,747 | `fbf0215742e66894aa07616391a0911816bda6d25a7cf4afa7920c341d4b6087` |
| `runs/lost/20261208T035654Z-blackout-idle.jsonl` | 263,834 | `bc9a4f6754eacae52dc8c8a945fa6b74572449285aec8c5b9318be7b47d02131` |
| `runs/lost/20261208T035921Z-blackout-idle.jsonl` | 290,276 | `0bf3133554a30a6fdad96517d15d2f42475abefe843155a47f27f8ad32c5e7a0` |
| `runs/lost/20261208T040201Z-blackout-reveal.jsonl` | 284,118 | `ed967098dfd834c262a9cfec5be3de90edf737c2333c95684d10eb2a174b1124` |
| `runs/lost/20261208T040426Z-blackout-reveal.jsonl` | 282,843 | `f3c0134d840f5e55b993a90a3e236e0131a4033d1d5913a2b72f9fd2687a4ca7` |
| `runs/lost/20261208T040653Z-blackout-reveal.jsonl` | 299,804 | `de231fb5e658ee088c51cb44a5f0a6f9eaca6653a774979e557fc9c0d65324e1` |
| `runs/lost/20261208T040925Z-blackout-noreplay.jsonl` | 294,707 | `27c54361f6636cb2abd3d59d144d7e5178e0e3d877b5cb5316f95370d37affbc` |
| `runs/lost/20261208T041230Z-blackout-noreplay.jsonl` | 285,592 | `fe0226a38287af08f04339367690d0fdca24cc924cf1e94cf4f7263ff02060af` |
| `runs/lost/20261208T041506Z-blackout-noreplay.jsonl` | 270,935 | `87ae6474c2fe226f0411d30b1804ad2afc278088c62e9ab3f0d63c0ec46a60e6` |
| `runs/lost/20261208T041737Z-halfopen.jsonl` | 289,950 | `b9b87cb860ad2d6929615bde6057f2e492e2f411307a2cf4bd3c432b92b8271a` |
| `runs/lost/20261208T042030Z-halfopen.jsonl` | 284,955 | `4bad135093ff51fa48a1f5006dfdf809473d80fcece2fe024041693cb30f1d8a` |
| `runs/lost/20261208T042322Z-halfopen.jsonl` | 283,766 | `e2049a5348300c2339ed91108fd80557e8475e932a68f90df6c143dbbceb92c3` |
| `runs/lost/20261208T035418Z-blackout-idle.gateway.log` | 54,145 | `28e688e0557f42a801bfe742bdcd2502993fc0d8751954f224259cdf676c202b` |
| `runs/lost/20261208T035654Z-blackout-idle.gateway.log` | 53,691 | `8d68b96da206fd3342520280656c3260f214472444e7df141445a1771bfa2a2b` |
| `runs/lost/20261208T035921Z-blackout-idle.gateway.log` | 53,593 | `7e0c4832cee4673c2e3c8925c12083f7094f627e81dbc5a3caaa50e2f1e49691` |
| `runs/lost/20261208T040201Z-blackout-reveal.gateway.log` | 53,704 | `49911a6c1233ed255323bf6483d449adca9bfe2ca7c483af73b4ac9ae45c6318` |
| `runs/lost/20261208T040426Z-blackout-reveal.gateway.log` | 53,798 | `b5f46aff3e8096a183c1ecbf10991c740397561aa567448aec10fbbde4e76904` |
| `runs/lost/20261208T040653Z-blackout-reveal.gateway.log` | 53,802 | `d28a07531413c034509ad3d443808c00b3a893b34bb83c4a5ec85a492c79d350` |
| `runs/lost/20261208T040925Z-blackout-noreplay.gateway.log` | 54,245 | `0292c73dc5eb7821324ffd723d4e04914a906b3dd73ff853da161e47000027e5` |
| `runs/lost/20261208T041230Z-blackout-noreplay.gateway.log` | 54,070 | `32cd466ebe9a9bfe78869de2fec98658ce1b53f957f2b240b3a7fdd58dc2025f` |
| `runs/lost/20261208T041506Z-blackout-noreplay.gateway.log` | 54,207 | `6e6b674353059f2fb077d18e5ec10f9a11603d3f1d99458879086ff80dadb651` |
| `runs/lost/20261208T041737Z-halfopen.gateway.log` | 52,591 | `adf58259f9b764df5d79d89d0354d9e4b69a27ab5739fbec21d28528458e5286` |
| `runs/lost/20261208T042030Z-halfopen.gateway.log` | 52,606 | `b0db736bc4a26eeb2b7553ed500f8419a32ef2f1bd37f9129093a7b8f4b4728e` |
| `runs/lost/20261208T042322Z-halfopen.gateway.log` | 52,601 | `2636f4955600732fe9f4ba989e91e7238197a5a975e9e012c364641ed2878bbb` |
| `runs/20261208T051847Z-repro-halfopen-subscriber-halfopen.txt` | 1,994 | `13037e413fcba6d75ebde5f7fec2e0853fccbcc36b5805fd26ee5e037b341153` |
| `runs/20261208T052154Z-repro-halfopen-subscriber-control.txt` | 1,967 | `b4034af1bc65dcb9cca6d893acb1b98a697ac7f2afe86eb31b2ee6a37fb97146` |
| `runs/20261208T052459Z-repro-halfopen-subscriber-halfopen.txt` | 1,994 | `12c08a112626429ac74ff3b3b836ea555bc7e1c43a123e49b9a8e0cdd2a5bed2` |
| `runs/20261208T052805Z-repro-halfopen-subscriber-control.txt` | 1,967 | `78ebd46d9ae6dc394cc65869567f89a32a7d7579cf9f6297c826696f63a87b1f` |
| `runs/20261208T053111Z-repro-halfopen-subscriber-halfopen.txt` | 1,995 | `cc1961ec7e5ea3c64336bbe9ce80274639cd1fe77c96844b20da7c5ef8fec48b` |
| `runs/20261208T053417Z-repro-halfopen-subscriber-control.txt` | 1,967 | `780d6b1c5f5d387af1d105537959ae3cf899e18dc62a8da9410784a22d0b34bf` |
| `runs/20261208T134219Z-repro-halfopen-partition.txt` | 2,417 | `457d0e91c882c3c2861853eaeedd2edcee74cf6be42aa85b5ee5c7ad1e9bb99d` |
| `runs/20261208T134750Z-repro-halfopen-partition-control.txt` | 2,432 | `4119ee221fadbe4ae6e0e86d59bcc17c8030e5ea657ecdbb236f86883920986e` |
| `runs/20261208T135247Z-repro-halfopen-partition.txt` | 2,422 | `d5fb7b4188960567888238792ef73e799d15a21ae891f428a6255a4943344601` |
| `runs/20261208T135840Z-repro-halfopen-partition-control.txt` | 2,431 | `cc680522d57cd8bb4f55c265014413351a210a09051b7dab875654ad1527eba7` |
| `runs/20261208T140326Z-repro-halfopen-partition.txt` | 2,417 | `d12c77e81ad0eb5b5d8f50d754eec9798419d840a53bfe4663671222c1b7bc83` |
| `runs/20261208T140856Z-repro-halfopen-partition-control.txt` | 2,430 | `0269e499d9661290fc03d033d6a637a33d69358056ad385c5ecb70e6b8cf6222` |

## Command

```
uv run python -m harness.wrapup summary lost-events
```
