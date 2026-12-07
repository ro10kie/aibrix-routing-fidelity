"""The Modal spike's pure parts (harness/modal_spike.py): the stand-in pod and
criterion 3 for one request."""

from harness.modal_spike import check_record, standin_manifest

TUNNELS = {"http": ["r1.modal.host", 1001], "pub": ["r2.modal.host", 1002], "replay": ["r3.modal.host", 1003]}
PODS = ["modal-e0", "modal-e1"]


def test_standin_looks_like_an_engine_and_forwards_three_ports():
    m = standin_manifest("e0", TUNNELS)
    labels = m["metadata"]["labels"]
    assert m["metadata"]["name"] == "modal-e0"
    assert labels["model.aibrix.ai/kv-events-enabled"] == "true" and labels["model.aibrix.ai/port"] == "8000"
    script = m["spec"]["containers"][0]["command"][-1]
    for local, (host, port) in ((8000, TUNNELS["http"]), (5557, TUNNELS["pub"]), (5558, TUNNELS["replay"])):
        assert f"TCP-LISTEN:{local},fork,reuseaddr TCP:{host}:{port}" in script
    assert script.endswith("exit 1") and m["spec"]["restartPolicy"] == "Always"


def rec(target, raw):
    return {"msg": "multi_strategy_decision", "target_pod": target, "prefix_cache_raw": raw}


def test_check_record_passes_only_with_the_exact_scores_route_and_hit():
    good = rec("modal-e0", {"modal-e0": 100.0, "modal-e1": 0.0})
    assert check_record(good, "modal-e0", PODS, 848, 860, 16)["ok"]          # 53 full blocks of 16
    assert not check_record(good, "modal-e0", PODS, 832, 860, 16)["ok"]      # one block short
    assert not check_record(rec("modal-e1", {"modal-e0": 100.0, "modal-e1": 0.0}), "modal-e0", PODS, 848, 860, 16)["ok"]
    assert not check_record(rec("modal-e0", {"modal-e0": 100.0, "modal-e1": 50.0}), "modal-e0", PODS, 848, 860, 16)["ok"]
    assert not check_record(None, "modal-e0", PODS, 848, 860, 16)["ok"]
