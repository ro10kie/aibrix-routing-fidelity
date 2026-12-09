# Two helpers that the measurement runners source on the rented machine
# (docs/design.md, section 5.17, amendment E1):
#
# - rf_state: one line describing how busy the machine is right now. The
#   runners write it into meta.txt before each timed round and each profile,
#   so that a noisy round can be recognised afterwards.
# - rf_wait_idle <max seconds>: waits until the machine is idle, so that the
#   first timed round does not start while the build's load is still decaying
#   or while apt is running in the background.
#
# bootstrap.sh also stops Debian's apt timers and unattended upgrades before
# the run (its step stop-apt-units); the apt/dpkg count in rf_state is the
# record, at each round's start, that no package work ran anyway.
#
# This file is sourced, not run. It sets no shell options of its own: the
# runners use `set -euo pipefail`, and every command here that may fail on
# purpose is guarded.
#
# Settings (environment):
#   RF_LOADAVG  file with the load averages (default /proc/loadavg; the tests
#               point it at a temporary file)
#   RF_POLL_S   seconds between two checks in rf_wait_idle (default 15)
#
# Works with bash 3.2 (macOS, smokes and tests) and bash 5 (Debian 12).

# The 1-minute load average must be at or below this for "idle". After a
# 4-CPU build the 1-minute average sits near 4 and decays with a one-minute
# time constant, so it reaches 0.5 after about two minutes (60 s x ln 8).
RF_IDLE_LOAD=0.5

# Prints the three load averages, or "n/a" when the file cannot be read
# (macOS has no /proc/loadavg).
rf_load() {
  local f="${RF_LOADAVG:-/proc/loadavg}" line l1 l5 l15 rest
  if [ ! -r "$f" ]; then
    echo "n/a"
    return 0
  fi
  line="$(cat "$f")"
  # A here-string ends with a newline, so read succeeds even if the file
  # has none.
  read -r l1 l5 l15 rest <<< "$line"
  echo "$l1 $l5 $l15"
}

# Prints the machine's total steal time in clock ticks: the time the
# hypervisor gave our virtual CPUs to someone else. It is the 8th value of
# the "cpu" line of /proc/stat. "n/a" where there is no /proc/stat.
rf_steal() {
  local name user nice system idle iowait irq softirq steal rest
  if [ ! -r /proc/stat ]; then
    echo "n/a"
    return 0
  fi
  read -r name user nice system idle iowait irq softirq steal rest < /proc/stat
  echo "${steal:-n/a}"
}

# rf_pgrep_count <pgrep options and pattern>: prints how many processes
# match. pgrep -c prints the count. It exits with 1 when nothing matched (and
# still prints 0); any other non-zero status is an error: this function then
# prints "pgrep failed" on stderr and returns 1.
rf_pgrep_count() {
  local n rc=0
  n="$(pgrep -c "$@")" || rc=$?
  if [ "$rc" = 0 ] || [ "$rc" = 1 ]; then
    echo "${n:-0}"
    return 0
  fi
  echo "pgrep failed (exit $rc)" >&2
  return 1
}

# Prints how many apt or dpkg processes run: those that change or download
# packages, which would compete with a timed round. On macOS it prints "n/a".
# Two counts are added:
#   1. By process name (-x: the whole name must match): apt, apt-get, dpkg,
#      and apt.systemd.daily, the script that apt-daily.service and
#      apt-daily-upgrade.service run. The kernel keeps only the first 15
#      characters of a name, hence "apt.systemd.dai".
#      pgrep is called once per name, and each pattern is at most 15
#      characters long. procps-ng's pgrep (4.0.2, src/pgrep.c, end of
#      select_procs, lines 759-761) prints "pattern that searches for
#      process name longer than 15 characters will result in zero matches"
#      on stderr whenever a name search (no -f) found nothing and its
#      pattern is longer than 15 characters. It measures the whole pattern,
#      so one alternation of all four names
#      ('apt|apt-get|dpkg|apt\.systemd\.dai', 34 characters) printed it at
#      every check where none of them ran. The count was still right: the
#      search is made first, and the warning only follows a count of 0.
#      The dots in "apt.systemd.dai" are not escaped, because the escaped
#      pattern would be 17 characters long. A dot matches any character, so
#      the pattern would also match another 15-character name such as
#      "apt-systemd-dai"; that can only over-count, never hide apt.
#   2. By command line (-f): the unattended-upgrade program, which installs
#      upgrades. Its name, cut to 15 characters, is "unattended-upgr", and so
#      is the name of unattended-upgrade-shutdown, a helper that Debian's
#      unattended-upgrades.service keeps running, idle, for the whole time
#      the machine is up. Matching the name would count that idle helper on
#      every machine with the package installed. Their command lines differ:
#        /usr/bin/python3 /usr/bin/unattended-upgrade ...            counted
#        /usr/bin/python3 /usr/share/unattended-upgrades/unattended-upgrade-shutdown --wait-for-signal
#                                                                    not counted
#      The pattern asks for "/unattended-upgrade" followed by a space or the
#      end of the line, which only the first has.
# Returns 1, after printing "pgrep failed" on stderr, if pgrep cannot be
# run: a missing or broken pgrep must not look like "no apt running".
rf_apt_count() {
  local name n total=0
  if [ "$(uname -s)" != Linux ]; then
    echo "n/a"
    return 0
  fi
  # 1. By name, one exact-name search per name (see above).
  for name in apt apt-get dpkg apt.systemd.dai; do
    n="$(rf_pgrep_count -x "$name")" || return 1
    total=$((total + n))
  done
  # 2. By command line. pgrep prints no length warning for -f.
  n="$(rf_pgrep_count -f '/unattended-upgrade( |$)')" || return 1
  echo $((total + n))
}

# One line: "HH:MM:SSZ, load <1 5 15 min>, steal_ticks <n>, apt/dpkg processes <n>".
# Returns 1 if the apt count cannot be read.
rf_state() {
  local now load steal apt
  now="$(date -u +%H:%M:%SZ)"
  load="$(rf_load)"
  steal="$(rf_steal)"
  apt="$(rf_apt_count)" || return 1
  echo "$now, load $load, steal_ticks $steal, apt/dpkg processes $apt"
}

# rf_wait_idle <max seconds>
# Checks every RF_POLL_S seconds whether the 1-minute load is at most
# RF_IDLE_LOAD and no apt/dpkg process runs.
# Returns:
#   0  idle (prints nothing);
#   1  not idle after <max seconds>; prints "not idle: <rf_state>" on stdout,
#      so that the caller can record the state;
#   2  the state could not be read (for example pgrep failed); this is an
#      error, not "not idle".
# The caller decides what to do with 1 (the M1 runner records it and goes on).
rf_wait_idle() {
  local max="$1" poll="${RF_POLL_S:-15}" start="$SECONDS" load l1 apt
  while :; do
    apt="$(rf_apt_count)" || return 2
    load="$(rf_load)"
    l1="${load%% *}"
    # An unreadable load ("n/a") never counts as idle. awk does the decimal
    # comparison, because bash only compares integers.
    if [ "$apt" = 0 ] && [ "$l1" != n/a ] &&
      awk -v l="$l1" -v t="$RF_IDLE_LOAD" 'BEGIN { exit !(l + 0 <= t + 0) }'; then
      return 0
    fi
    if [ $((SECONDS - start)) -ge "$max" ]; then
      echo "not idle: $(rf_state || echo 'state unreadable')"
      return 1
    fi
    sleep "$poll"
  done
}
