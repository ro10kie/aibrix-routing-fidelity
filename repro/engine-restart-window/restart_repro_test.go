//go:build zmq

// Reproduction for the engine-restart window, written against AIBrix
// 5eb34877ee63. Copied into pkg/kvevent of an AIBrix checkout by
// run-unit-test.sh; it is not part of AIBrix.
//
// When the engine container of a KV-event pod restarts in place, the kubelet
// keeps the pod (same name, UID and IP) and raises the container's
// restartCount. The engine starts with an empty KV cache, so the gateway's
// entries for that pod are stale. This test sends OnPodUpdate the two updates
// the kubelet produces (the engine stops and the pod turns NotReady, then the
// restarted engine turns Ready) and expects the pod's prefixes to be purged.
// At 5eb34877ee63 nothing is purged, so the test fails.

package kvevent

import (
	"reflect"
	"testing"

	v1 "k8s.io/api/core/v1"
)

func withEngine(pod *v1.Pod, restarts int32, containerID string, ready bool) *v1.Pod {
	p := pod.DeepCopy()
	setPodReady(p, ready)
	p.Status.ContainerStatuses = []v1.ContainerStatus{{
		Name: "vllm", RestartCount: restarts, ContainerID: containerID, Ready: ready,
	}}
	return p
}

func TestReproEngineRestartInPlacePurgesPrefixes(t *testing.T) {
	m, indexer := newUpdateTestManager(t)
	countSubscriberStarts(m)

	running := withEngine(updateTestPod(), 0, "containerd://first", true)
	key := "default/relabeled"
	if err := m.subscribeToPod(m.ctx, key, podInfoFromPod(running)); err != nil {
		t.Fatal(err)
	}
	if c, ok := m.subscribers.Load(key); ok {
		t.Cleanup(c.Stop)
	}

	stopped := withEngine(running, 0, "containerd://first", false)
	restarted := withEngine(running, 1, "containerd://second", true)
	if running.Status.PodIP != restarted.Status.PodIP || !isPodSubscribable(stopped) {
		t.Fatal("fixture must keep the pod subscribable at the same IP, as an in-place restart does")
	}

	m.OnPodUpdate(running, stopped)
	m.OnPodUpdate(stopped, restarted)

	want := []removePrefixCall{{"old-model", 11, key}}
	if !reflect.DeepEqual(indexer.removePrefixCalls, want) {
		t.Fatalf("engine container restarted in place (restartCount 0 -> 1, same pod and IP): "+
			"purges = %+v, want %+v; the pod's prefixes stay in the index although its cache is empty",
			indexer.removePrefixCalls, want)
	}
}

// Control: a readiness flap with no container restart (same restartCount and
// containerID) must keep the pod's prefixes, as the gateway does today.
func TestControlReadinessFlapKeepsPrefixes(t *testing.T) {
	m, indexer := newUpdateTestManager(t)
	countSubscriberStarts(m)

	running := withEngine(updateTestPod(), 0, "containerd://first", true)
	key := "default/relabeled"
	if err := m.subscribeToPod(m.ctx, key, podInfoFromPod(running)); err != nil {
		t.Fatal(err)
	}
	if c, ok := m.subscribers.Load(key); ok {
		t.Cleanup(c.Stop)
	}

	notReady := withEngine(running, 0, "containerd://first", false)
	readyAgain := withEngine(running, 0, "containerd://first", true)
	m.OnPodUpdate(running, notReady)
	m.OnPodUpdate(notReady, readyAgain)

	if len(indexer.removePrefixCalls) != 0 {
		t.Fatalf("readiness flap without a restart: purges = %+v, want none", indexer.removePrefixCalls)
	}
}
