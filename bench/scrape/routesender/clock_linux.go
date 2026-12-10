//go:build linux

package main

import "golang.org/x/sys/unix"

// sleepUntil sleeps until target, absolute CLOCK_MONOTONIC ns, with
// clock_nanosleep(TIMER_ABSTIME), retried on EINTR.
func sleepUntil(target int64) {
	ts := unix.NsecToTimespec(target)
	for unix.ClockNanosleep(unix.CLOCK_MONOTONIC, unix.TIMER_ABSTIME, &ts, nil) == unix.EINTR {
	}
}

// schedFIFO50 reports whether the calling thread runs at SCHED_FIFO 50.
func schedFIFO50() (bool, error) {
	a, err := unix.SchedGetAttr(0, 0)
	if err != nil {
		return false, err
	}
	return a.Policy == unix.SCHED_FIFO && a.Priority == 50, nil
}
