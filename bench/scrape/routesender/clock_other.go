//go:build !linux

package main

import (
	"errors"
	"time"
)

// sleepUntil stands in for the absolute sleep off Linux, so the unit tests run
// on macOS; the measurement runs only on Linux.
func sleepUntil(target int64) {
	if d := target - rfNow(); d > 0 {
		time.Sleep(time.Duration(d))
	}
}

// schedFIFO50 always fails off Linux: the sender runs a window only on Linux.
func schedFIFO50() (bool, error) {
	return false, errors.New("SCHED_FIFO is checked on Linux only")
}
