import gzip

from harness import pprofscrub as ps


def field(num: int, wire: int, payload: bytes) -> bytes:
    return ps._put_varint(num << 3 | wire) + payload


def string_field(num: int, text: str) -> bytes:
    b = text.encode()
    return field(num, 2, ps._put_varint(len(b)) + b)


def test_rewrites_only_matching_string_table_entries():
    msg = (field(1, 2, ps._put_varint(3) + b"\x08\x96\x01")  # a nested message, copied as is
           + string_field(6, "")
           + string_field(6, "/private/var/folders/x/T/tmp.a/algorithms.test")
           + string_field(6, "main.main")
           + string_field(7, "/private/var/folders/x/keep")  # not the string table
           + field(9, 0, ps._put_varint(300))
           + field(10, 1, b"\x00" * 8))
    new, changed = ps.rewrite_strings(msg, "/private/var/folders/x/T/tmp.a", "<tmp>")
    assert changed == 1
    assert new == msg.replace(
        string_field(6, "/private/var/folders/x/T/tmp.a/algorithms.test"),
        string_field(6, "<tmp>/algorithms.test"))


def test_scrub_round_trips_gzip(tmp_path):
    path = tmp_path / "p.pprof"
    path.write_bytes(gzip.compress(string_field(6, "/tmp/a/x.test")))
    assert ps.scrub(path, "/tmp/a", "<tmp>") == 1
    assert gzip.decompress(path.read_bytes()) == string_field(6, "<tmp>/x.test")
    assert ps.scrub(path, "/tmp/a", "<tmp>") == 0
