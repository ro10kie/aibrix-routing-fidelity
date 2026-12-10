# M3: what would go upstream (m3-20865462)

Made by `uv run python -m harness.routeloop table results/scrape/m3-20865462`. Drafts only; docs/design.md, section 5.18. Numbers are from table.md.

Outcome: O1 (1 CPU, 32 pods), O2 (2 CPUs, 32 pods), O1 (2 CPUs, 64 pods)

## Preface

- In process: the gateway's `validateModelAvailability` then `selectTargetPod`, wired as `main` does, with the post-route update; strategy `prefix-cache` (blended to `prefix-cache:5,load-balance:4`).
- Loop off by closing the pods' ports, so its scrapes fail and back off.
- Redis on loopback, sharing CPU 0 with the fake engines; its run delay per window, median: 219.562 ms with the loop on, 76.546 ms off. Nothing here separates the loop's in-process work from the fake engine's and loopback's extra work on CPU 0.
- Pod blacklist and load-balance capacity warm-up off.
- klog as shipped, to a file on tmpfs, not a container's pipe.
- Open loop, Poisson, 16 decisions a second per pod, timed from send to reply.
- 5 rounds of 40 s windows, two with the loop off and one with it on, in shuffled order.
- AIBrix `20865462`, n2-standard-8, go1.22.6, upstream's sample metrics payload uncompressed.
- A 1-CPU (2-CPU) quota; GOMAXPROCS from automaxprocs.
- A lower bound: without headers, request counting, Envoy or streaming.

## O1: effect where the loop does not keep up (1 CPU, 32 pods)

With the loop scraping 32 pods under a 1-CPU quota, routing decisions had p99 at least 217.081 ms against 1.245 ms with its scrapes failing (the pods' ports closed) (5 rounds, median of the per-round differences 215.855 ms, median ratio 177.061); each ext_proc message waited 60.460 ms at p99 against 0.607 ms (reported, not judged). The proposed changes in #3818 would raise scrapes a second and lower record age in this cell, not this latency: here the lever is the CPU limit or the refresh interval (#2569).

## O2: effect where the loop partly keeps up (2 CPUs, 32 pods)

With the loop scraping 32 pods under a 2-CPU quota, where it partly keeps up (the loop-on windows reached 98.891 % to 99.351 % of the target), routing decisions had p99 38.336 ms against 0.747 ms with its scrapes failing (the pods' ports closed) (5 rounds, median of the per-round differences 37.575 ms, median ratio 51.625); each ext_proc message waited 27.942 ms at p99 against 0.240 ms (reported, not judged).

## O1: effect where the loop does not keep up (2 CPUs, 64 pods)

With the loop scraping 64 pods under a 2-CPU quota, routing decisions had p99 at least 70.804 ms against 1.536 ms with its scrapes failing (the pods' ports closed) (5 rounds, median of the per-round differences 69.265 ms, median ratio 46.017); each ext_proc message waited 39.028 ms at p99 against 0.757 ms (reported, not judged). The proposed changes in #3818 would raise scrapes a second and lower record age in this cell, not this latency: here the lever is the CPU limit or the refresh interval (#2569).

