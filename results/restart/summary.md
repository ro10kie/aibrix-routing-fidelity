# Summary: restart

Written by `uv run python -m harness.wrapup summary restart` from the run files below (git-ignored, under `runs/`); `summary.json` holds the same data. Do not edit by hand.

`WORKLOG.md@<commit>:<line>` is that line of `WORKLOG.md` as of the commit (`git show <commit>:WORKLOG.md`); new entries go on top and move the lines of later versions.

**Finding:** An engine restarted inside its pod keeps its old index entries until its first event batch, and the gateway routes on them; the fix (#3774) removes the window

## Headline numbers

- over-estimate after each in-place restart (AIBrix `5eb34877ee63`, sequential requests, blend off); 15 match, 0 under, in every run (value: 1; runs: 3; source: `harness.summarize.sequential_row(harness.summarize.load(f)) for the 3 restart_container run files of 2026-12-01 (harness.compare.compare_run)`; WORKLOG.md@45a5a84:3028)
- requests for a prefix the restarted engine held were over-estimated on it, in a concurrent burst after an in-place restart (AIBrix `5eb34877ee63`, K = 12, blend off), in every run. These 3 runs predate the fresh-prefix check (harness.scenario.fresh_check): their checks rows hold no stale_prefixes. In them the first warm request of 4, 12 and 12 of the 12 prefixes already reused cached blocks (cached_tokens not 0), left in the engines' caches before the run, so the warm phase did not place those prefixes by itself, and today's burst rule, which counts a run only if no prefix is stale, would count none of them. The counts are as the stored rows give them (value: 6 of 6; runs: 3; source: `harness.compare.compare_run, harness.scenario.publisher_resets and harness.scenario.window_summary on the 3 burst run files of 2026-12-01; harness.scenario.fresh_check on their warm records`; WORKLOG.md@45a5a84:3071-3073)
- runs that restart an engine with a request routed on stale entries, base `1ec8682d404d` against the fix `c0aa8a82577b` (48 runs valid. Under the fix, no request reached a restarted pod in 6 of the 18 runs, so their 0 is 0 of 0; in 9 runs a restarted pod got no request, and there the evidence is the log pattern and the stale scores, except for 1 such pod with no stale-score reading, where it is the log pattern alone) (value: 18 of 18 vs 0 of 18; runs: 36; source: `the verification rows of runs/arm-b2 and runs/arm-h2 (harness.verify.verification, written at run time), read by harness.summarize.load and tabled by harness.summarize.verify_row; the table equals WORKLOG.md@45a5a84:2224-2273`; WORKLOG.md@45a5a84:2278-2281)
- stale-score readings of restarted pods were 0 under the fix (value: 83 of 83; runs: 18; source: `stale_scores of the verification rows of runs/arm-h2 (harness.verify.verification), read by harness.summarize.load`; WORKLOG.md@45a5a84:2126)

## Derived numbers

- In the 3 burst runs the gateway's publisher reset came 1.7, 1.8 and 2.8 s after the burst was sent (seeds 0, 1, 2) (method: the first 'KV event publisher ... restarted' time after fault.injected_utc in fault.gateway_log (harness.scenario.publisher_resets; the gateway's clock) minus the earliest sent_utc of the burst requests (the laptop's clock), rounded to 0.1 s; these files record no clock skew; WORKLOG.md@45a5a84:3071-3073)

## Where the run files differ from WORKLOG.md

- The 2026-12-01 burst files have no summary row, so harness.summarize prints 'failed checks: ok=True' with empty cells for them. Their numbers here come from harness.compare.compare_run, harness.scenario.publisher_resets and harness.scenario.window_summary, called on the stored rows as harness.scenario calls them.
- WORKLOG.md@45a5a84:3038 gives 15:50:12.588 as the time the first request after the restart (seed 0) was routed; the run file does not hold it, because its gateway records carry no time.
- The 2026-12-01 run rows record no gateway image. The AIBrix listed for them, 5eb34877ee63, is their aibrix_commit (the HEAD of the local AIBrix checkout), which WORKLOG.md@45a5a84:3024 names as the AIBrix of these runs.
- In runs/arm-b2, 24 of 24 run rows record aibrix_commit c0aa8a82577b (the HEAD of the local AIBrix checkout) while their gateway image is 1ec8682d404d; the commit listed is the gateway image's.
- Only the arm-b2 and arm-h2 run rows record a harness commit; the 2026-12-01 rows record none.
- No run file records the hardware; it is taken from WORKLOG.md@45a5a84:3024 (the 2026-12-01 runs, and the VM's size) and WORKLOG.md@45a5a84:2209 (the arms: the same kind cluster; that entry does not restate the VM's size).

## Provenance

- Runs: 54
- AIBrix (the gateway that ran): `5eb34877ee6330bd781ac02773ae0f1341e25cad`, `1ec8682d404deaf47f2b4b336824fcbc775cf619`, `c0aa8a82577beba12ca0d7031c883a85d8244ccf`
- Harness: `6528736eb91d15102cd202de6e895dcd73427d32`
- Hardware: local kind cluster, one node, in a Docker Desktop VM with 9.7 GiB and 10 CPUs; two vLLM 0.34.0 CPU engines serving SmolLM2-135M-Instruct; no GPU (source: WORKLOG.md@45a5a84:3024 (the 2026-12-01 runs, and the VM's size) and WORKLOG.md@45a5a84:2209 (the arms: the same kind cluster; that entry does not restate the VM's size); not in the run files)

## Run files

| file | bytes | sha256 |
|---|---:|---|
| `runs/20261201T154917Z-scenario-restart_container.jsonl` | 14,862 | `f7075326d6e265a269c00e6cd4c9b43fda62fef0fa4f7e29a98b08f08aac8e7f` |
| `runs/20261201T155048Z-scenario-restart_container.jsonl` | 14,885 | `98c224091407ac5626769aa9e9464d9d5f647e15540cdc76e2c1e12abf93fbf2` |
| `runs/20261201T155205Z-scenario-restart_container.jsonl` | 14,889 | `630d88e5de85ccf13a7c1ba61ef2ad86ff4b17b861c865a09b061b4717d3f404` |
| `runs/20261201T223415Z-scenario-burst.jsonl` | 32,626 | `3f0400db7eb940f7ade92ac7ea3eb44815e4c3f3465a243827e0770a512bba79` |
| `runs/20261201T223602Z-scenario-burst.jsonl` | 32,868 | `594e8a47126c6e456fecaa2e1befa6f4e1e25626c9085f5fe9a1b315a86e34a9` |
| `runs/20261201T223755Z-scenario-burst.jsonl` | 32,870 | `9b453cbbf1e929ccb7f4f40dc946f45fe0af5108be3b85a3bcb7094faec3f831` |
| `runs/arm-b2/arm.jsonl` | 4,899 | `295131d2c5962712f74f37a5e2aabbb24db04fb56f004ad156cf8fcc3fd5df5d` |
| `runs/arm-b2/20261206T053403Z-scenario-restart_container.jsonl` | 29,640 | `2931277ece4a2decb67c916a33f3feadef6f122b100318421842613e7e8fef2c` |
| `runs/arm-b2/20261206T053653Z-scenario-restart_container.jsonl` | 29,509 | `88e655ea491e284f01f1e0b33ae0b60cbd6bee2aeb18fe8c03a5adb14ab7c1c2` |
| `runs/arm-b2/20261206T054037Z-scenario-restart_container.jsonl` | 29,509 | `4ee6ca0026e8ab968497e41f31c7ae5292ab2fe8148868c145086094f1c11603` |
| `runs/arm-b2/20261206T054233Z-scenario-crash_engine.jsonl` | 29,523 | `7e51093e1053331348be40b954156dd9553b6be13a08492f87430b6eed22fd20` |
| `runs/arm-b2/20261206T054423Z-scenario-crash_engine.jsonl` | 29,498 | `431574423fcf89c33658908c9ac6fbea0dbf2024846437adc8792f5854807a47` |
| `runs/arm-b2/20261206T054653Z-scenario-crash_engine.jsonl` | 29,496 | `ad5418d2897f05b56c3d58eb766a8f81dcef3b58cb4ebed09d5dc1a791ff198d` |
| `runs/arm-b2/20261206T055053Z-scenario-burst.jsonl` | 56,773 | `0f9251f28ea63437271e44ff737c133f49975251bbf342cbe0995ee26d1fc278` |
| `runs/arm-b2/20261206T055223Z-scenario-burst.jsonl` | 57,192 | `620404751fe848abbb6441d86dd2d0b77d7c5edea4e8b5caa8b17d7793fccd78` |
| `runs/arm-b2/20261206T055903Z-scenario-burst.jsonl` | 56,789 | `b1e46716176e95076fd85677368a434986c1c91c8d1d263876d51bb4453b46a9` |
| `runs/arm-b2/20261206T060052Z-scenario-idle.jsonl` | 48,885 | `17f5a30ebd5ecbca6f99602e084487c992f824d403ed375357d0311d37c97fde` |
| `runs/arm-b2/20261206T061216Z-scenario-idle.jsonl` | 48,887 | `a07557831178cf95f6f878c926179c041bfcf8a241acc4fa76a121de8a1cf36e` |
| `runs/arm-b2/20261206T062237Z-scenario-idle.jsonl` | 50,284 | `f8be7722aa49eea45b8d768fdeb21659c67325599337b557c2f45f60aa49ee39` |
| `runs/arm-b2/20261206T062910Z-scenario-load.jsonl` | 281,819 | `7d6f707cdf24ae4d35cf3be0637533a420edb30bd42059828dea28871755cea1` |
| `runs/arm-b2/20261206T063148Z-scenario-load.jsonl` | 296,175 | `23437c156b607024fed511f52bb48aac5b993d46849c494fdc1663876caa1bda` |
| `runs/arm-b2/20261206T063438Z-scenario-load.jsonl` | 310,255 | `983720ca524eb5422ccab6b9bc0f1385847c8fb6ffd4c0fd65f942a88a91f941` |
| `runs/arm-b2/20261206T063739Z-scenario-pause_engine.jsonl` | 29,101 | `3176fee074961e6a87d40ef9dd0f280cadb10bd18ef03e9b718054980981c4dd` |
| `runs/arm-b2/20261206T063812Z-scenario-pause_engine.jsonl` | 29,094 | `72583413c66a57d617961762970eff5c37c965c6ddce62c339114a8f88b39198` |
| `runs/arm-b2/20261206T063843Z-scenario-pause_engine.jsonl` | 29,095 | `768db804b8a02ac6a1029d78ded31fa74c313b110e22a61ec0b41d56e85e9239` |
| `runs/arm-b2/20261206T064006Z-scenario-restart_container.jsonl` | 29,513 | `5c724ca8f7a57a0386bdd5fde31a0b9bceaad5ca5b6c2d39c4bff0f134f25b59` |
| `runs/arm-b2/20261206T064028Z-scenario-restart_container.jsonl` | 29,508 | `0406d76f7389d7f9a495c9eab5132bca0cf171acd240410ddba106de5a024e10` |
| `runs/arm-b2/20261206T064058Z-scenario-restart_container.jsonl` | 29,510 | `a646671d11ef402dc2186c2f747c6969c590c8c39e2429a207bf9cc1a810edbf` |
| `runs/arm-b2/20261206T064359Z-scenario-inplace_image_update.jsonl` | 35,302 | `230292e49182d41871af5a28b2c969587d4d30f931941f806fe36319711aa731` |
| `runs/arm-b2/20261206T064534Z-scenario-inplace_image_update.jsonl` | 34,665 | `f90a1968be38af61d6fc28727a7e8c166e934afe2d207988676b1e4a98d9cc70` |
| `runs/arm-b2/20261206T064713Z-scenario-inplace_image_update.jsonl` | 34,668 | `74ed538c9e573bbdae8ff8550be6f7aae48c9dd2d5265c62fc9941e2d6697d87` |
| `runs/arm-h2/arm.jsonl` | 4,899 | `2011ca5dc40069462b8a3cc121cb086a94e49d7a014a63df6338cc1cd0f17a23` |
| `runs/arm-h2/20261206T065054Z-scenario-restart_container.jsonl` | 30,340 | `430debdffd82aab48be1b09ea624d895b7a7fc67d99a2bb8c79725b2aafb4805` |
| `runs/arm-h2/20261206T065159Z-scenario-restart_container.jsonl` | 29,913 | `713ed5b5a4fac255e28149ad1424b4fb4951c6aa1195b283dc10507c5003eb66` |
| `runs/arm-h2/20261206T065304Z-scenario-restart_container.jsonl` | 29,755 | `b57b5af43c61f72f77a709b98caade5b2f7d63b0171d97134f8815cbe654cea9` |
| `runs/arm-h2/20261206T065429Z-scenario-crash_engine.jsonl` | 29,928 | `9195cbd3567e42eb81a051253a814a89992f25ecce89b7de48fbe56a0c919046` |
| `runs/arm-h2/20261206T065555Z-scenario-crash_engine.jsonl` | 29,737 | `a46d1d7b7ff09bca92c7a013af7e4bd81855bee8955837001ed64210a69925b5` |
| `runs/arm-h2/20261206T065728Z-scenario-crash_engine.jsonl` | 29,900 | `fd5d97f5ef4b38cbbd5f3db6b8d6d3a3acd3ae6228fe1bc701d3f9060514becb` |
| `runs/arm-h2/20261206T065855Z-scenario-burst.jsonl` | 56,952 | `7d62cd4fcb15a394a479b0ed4174c5bf16e5fbf318e5a0d78f68aa7710329ce3` |
| `runs/arm-h2/20261206T070104Z-scenario-burst.jsonl` | 57,320 | `7f20040bd288d3fc44b22acdb8ed6f5afda1c6d9aad3e2fc0c009ce02aee548d` |
| `runs/arm-h2/20261206T070314Z-scenario-burst.jsonl` | 56,954 | `e8e9ca4a1ba39f3fe9c28e2066df50cb4e3407453a8a6ae9fa13afb666bd2904` |
| `runs/arm-h2/20261206T070602Z-scenario-idle.jsonl` | 54,762 | `b208a8f91063eae7e4da38a3896236f871864c70b3dfd894ebcac6c56678a966` |
| `runs/arm-h2/20261206T071514Z-scenario-idle.jsonl` | 50,515 | `c161cc2efe1f6501b5e01bf3de0796d31a9f94af143de6f1a1d79073b50284c3` |
| `runs/arm-h2/20261206T072510Z-scenario-idle.jsonl` | 49,087 | `776cd0351f6a9ef4bc4aef6f90f589dee49b51dc19134c0a90bcb8d989e23dd4` |
| `runs/arm-h2/20261206T073146Z-scenario-load.jsonl` | 318,575 | `bef1afb3c557b81f9c8f9a744e10e2c6126fe41473bde79e455093cff8b9c68a` |
| `runs/arm-h2/20261206T073457Z-scenario-load.jsonl` | 331,327 | `87a351d378571fab85cd91775e62ad82ad61e998e14b2f9fd576a340e0674480` |
| `runs/arm-h2/20261206T073819Z-scenario-load.jsonl` | 380,446 | `07516fd99585d86b672e8646ae6ad8f0242dc281f8afab3f32cf6e96c7825c49` |
| `runs/arm-h2/20261206T074228Z-scenario-pause_engine.jsonl` | 29,100 | `ea5237b88273b09240c8fa09bb7ffa74c76ece9f8b8eb4ff0c8ad64adcc761b3` |
| `runs/arm-h2/20261206T074303Z-scenario-pause_engine.jsonl` | 29,096 | `adfbeee0b561593e14677fa76cb11dd1b9cb613ccce1b407aa01be98db12e0e3` |
| `runs/arm-h2/20261206T074339Z-scenario-pause_engine.jsonl` | 29,094 | `4a18ae4bdf7d57a966b6281327993e2493102afcdca618d09f4b2c88bebd483c` |
| `runs/arm-h2/20261206T074502Z-scenario-restart_container.jsonl` | 30,060 | `c776a9c0dca18978a0fa4f5fe3904d010ba5d7c694dbb76c215faf4c4da90b8e` |
| `runs/arm-h2/20261206T074525Z-scenario-restart_container.jsonl` | 29,795 | `37abc557b90ca94dae6124925525c646d8bae3258489f54a459c48097b088a2b` |
| `runs/arm-h2/20261206T074557Z-scenario-restart_container.jsonl` | 29,799 | `bea41f9e60a7a4af0f5872a741875d30f57658b41e13902d45a0f8e604fa927e` |
| `runs/arm-h2/20261206T074900Z-scenario-inplace_image_update.jsonl` | 35,520 | `e257fe0f02a8a30862c89937169dde714400ab51e34280b0773b071d54bd36b4` |
| `runs/arm-h2/20261206T075034Z-scenario-inplace_image_update.jsonl` | 35,512 | `6088ca9bbcd6d9f1b6b89f3569d54018840cfe77dd5c936bf06642edf8b40bc4` |
| `runs/arm-h2/20261206T075215Z-scenario-inplace_image_update.jsonl` | 35,514 | `d4995329ad8d00875f449a6eda60d61fc2dcf23bb56fde3bd0ed540de1c1a83c` |

## Command

```
uv run python -m harness.wrapup summary restart
```
