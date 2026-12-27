import json

import pytest

from importguard import Contract, Profile, audit_file
from importguard.audit import _reconcile
from importguard.models import ConfigurationError, EngineResult
from importguard.source import parse_source


def test_logical_records_and_physical_locations():
    content = b'\xef\xbb\xbfid,description\r\n1,"a\r\nb"\r\n\r\n2,c\r\n'
    source = parse_source(content, Contract(blank_lines="skip"), 20, False, 20)
    assert source.columns == ("id", "description")
    assert [r.cells for r in source.records] == [("1", "a\r\nb"), ("2", "c")]
    assert [(r.number, r.start_line, r.end_line) for r in source.records] == [(1, 2, 3), (3, 5, 5)]
    assert source.skipped[0].start_line == 4
    assert len(source.sha256) == 64


def test_missing_field_and_duplicates():
    src = parse_source(b"a,a\n1,2\n3\n", Contract(), 10, False, 10)
    assert src.findings.counts == {"duplicate_header": 1, "row_width": 1}


@pytest.mark.parametrize("data", [b"", b"\n1,2\n", b'a,b\n1,"bad\n', b"a\n\xff\n"])
def test_invalid_reference(data):
    with pytest.raises(ConfigurationError):
        parse_source(data, Contract(), 10, False, 10)


def test_unknown_contract_col():
    with pytest.raises(ConfigurationError, match="unknown columns"):
        parse_source(b"a\n1\n", Contract(text=("b",)), 10, False, 10)


def test_source_record_limit():
    with pytest.raises(ConfigurationError, match="record audit limit"):
        parse_source(b"a\n1\n2\n", Contract(), 10, False, 1)


def test_snapshot_same_bytes_and_no_modification(tmp_path, monkeypatch):
    path = tmp_path / "input[1].csv"
    data = b"id,amount\n001,1.50\n"
    path.write_bytes(data)
    observed = []

    def reader(path, profile):
        observed.append(path.read_bytes())
        return EngineResult(("id", "amount"), ("text", "float"), [("001", 1.5)], "fake")

    monkeypatch.setattr("importguard.audit.read_engine", reader)
    result = audit_file(
        path,
        [Profile("one", "pandas"), Profile("two", "arrow")],
        Contract(text=("id",), numeric=("amount",)),
    )
    assert result["status"] == "pass"
    assert observed == [data, data]
    assert path.read_bytes() == data
    assert json.loads(json.dumps(result))["status"] == "pass"


def test_numeric_text_and_null_contracts():
    contract = Contract(text=("id",), numeric=("amount",), null_tokens=("NA",))
    source = parse_source(
        b"id,amount,state\n0001,1.50,NA\n0002,2.50,NULL\n", contract, 10, False, 10
    )
    result = EngineResult(
        source.columns, ("int", "float", "string"), [(1, 1.5, None), ("0002", 3.0, None)], "fake"
    )
    run = _reconcile(source, result, Profile("x", "pandas"), contract, 10, False)
    assert run["findings"]["counts"] == {
        "numeric_value_changed": 1,
        "text_type_changed": 1,
        "unexpected_null": 1,
    }
    assert run["records"]["compared"] == 2


def test_loss_never_mispairs_position():
    source = parse_source(b"id,val\n1,a\n2,b\n3,c\n", Contract(), 10, False, 10)
    result = EngineResult(source.columns, ("int", "text"), [(1, "a"), (3, "c")], "fake")
    run = _reconcile(source, result, Profile("x", "pandas"), Contract(), 10, False)
    assert run["status"] == "fail"
    assert run["row_mapping"] == "none"
    assert run["records"]["unaccounted"] == 1
    assert "value_changed" not in run["findings"]["counts"]


def test_keyed_swap_loss_and_same_count_replacement():
    contract = Contract(keys=("id",), numeric=("id",))
    source = parse_source(b"id,val\n1,a\n2,b\n3,c\n", contract, 10, False, 10)
    result = EngineResult(source.columns, ("int", "text"), [(3, "c"), (1, "a"), (4, "d")], "fake")
    run = _reconcile(source, result, Profile("x", "pandas"), contract, 10, False)
    assert run["records"]["unaccounted"] == 0
    assert run["records"]["compared"] == 2
    assert run["findings"]["counts"] == {"missing_key": 1, "unexpected_key": 1}


def test_keyed_reorder_passes():
    contract = Contract(keys=("id",))
    source = parse_source(b"id,val\n1,a\n2,b\n", contract, 10, False, 10)
    result = EngineResult(source.columns, ("int", "text"), [(2, "b"), (1, "a")], "fake")
    run = _reconcile(source, result, Profile("x", "pandas"), contract, 10, False)
    assert run["status"] == "pass"


def test_duplicate_and_blank_keys_never_certified():
    contract = Contract(keys=("id",))
    source = parse_source(b"id,v\n1,a\n1,b\n,x\n", contract, 10, False, 10)
    result = EngineResult(
        source.columns, ("int", "text"), [(1, "a"), (1, "b"), (None, "x")], "fake"
    )
    run = _reconcile(source, result, Profile("x", "pandas"), contract, 10, False)
    assert run["status"] == "fail"
    assert run["records"]["compared"] == 0
    assert set(run["findings"]["counts"]) == {
        "duplicate_source_key",
        "duplicate_imported_key",
        "invalid_source_key",
        "invalid_imported_key",
        "key_comparison_unavailable",
    }


def test_reject_mapping_uses_logical_records_not_newline_count():
    contract = Contract(allow_rejected=True)
    source = parse_source(b'id,v\n1,"a\nb",extra\n2,yes\n', contract, 10, False, 10)
    # Multiple reject events on physical lines in one logical record are deduplicated.
    result = EngineResult(
        source.columns, ("int", "text"), [(2, "yes")], "fake", (2, 3), "available"
    )
    run = _reconcile(source, result, Profile("x", "duckdb"), contract, 10, False)
    assert run["status"] == "pass"
    assert run["records"]["observed_rejected"] == 1
    assert run["records"]["unaccounted"] == 0
    assert run["records"]["compared"] == 1


def test_rejected_records_default_fail():
    contract = Contract()
    source = parse_source(b"a\n1\n2\n", contract, 10, False, 10)
    result = EngineResult(("a",), ("int",), [(2,)], "fake", (2,), "available")
    run = _reconcile(source, result, Profile("x", "duckdb"), contract, 10, False)
    assert run["status"] == "fail"
    assert run["records"]["unaccounted"] == 0


def test_unmapped_reject_and_unavailable_log():
    contract = Contract(allow_rejected=True)
    source = parse_source(b"a\n1\n", contract, 10, False, 10)
    result = EngineResult(("a",), ("int",), [(1,)], "fake", (999,), "unavailable")
    run = _reconcile(
        source, result, Profile("x", "duckdb", {"store_rejects": True}), contract, 10, False
    )
    assert run["findings"]["counts"] == {"reject_log_unavailable": 1, "unmapped_reject": 1}


def test_redaction_and_bounded_counts():
    contract = Contract()
    source = parse_source(b"id\nsecret-1\nsecret-2\nsecret-3\n", contract, 1, True, 10)
    result = EngineResult(("id",), ("int",), [(1,), (2,), (3,)], "fake")
    run = _reconcile(source, result, Profile("x", "pandas"), contract, 1, True)
    assert run["findings"]["counts"] == {"value_changed": 3}
    assert run["findings"]["omitted_examples"] == 2
    assert "secret-" not in json.dumps(run)
    assert run["findings"]["examples"][0]["source_value"] == "[redacted]"


def test_config_validation(tmp_path):
    with pytest.raises(ConfigurationError):
        Contract(text=("a",), numeric=("a",))
    with pytest.raises(ConfigurationError):
        Profile("x", "pandas", {"dtype": float("nan")})
    path = tmp_path / "a.csv"
    path.write_text("id\n1\n")
    with pytest.raises(ConfigurationError):
        audit_file(path, [Profile("x", "pandas", {"chunksize": 2})])
    with pytest.raises(ConfigurationError):
        audit_file(path, [Profile("a", "pandas"), Profile("a", "arrow")])
    with pytest.raises(ConfigurationError):
        audit_file(path, [Profile("a", "pandas")], max_bytes=2)


def test_ignored_profile_column_fails_even_if_values_match():
    contract = Contract()
    source = parse_source(b"id\n1\n", contract, 10, False, 10)
    result = EngineResult(("id",), ("int",), [(1,)], "fake")
    run = _reconcile(
        source, result, Profile("typo", "pandas", {"dtype": {"ids": "string"}}), contract, 10, False
    )
    assert run["status"] == "fail"
    assert run["findings"]["counts"] == {"unknown_profile_column": 1}


def test_missing_engine_does_not_report_success(tmp_path, monkeypatch):
    from importguard.models import EngineUnavailable

    path = tmp_path / "sample.csv"
    path.write_text("a\n1\n")

    def unavailable(*args):
        raise EngineUnavailable("not installed")

    monkeypatch.setattr("importguard.audit.read_engine", unavailable)
    report = audit_file(path, [Profile("missing", "pandas")], max_findings=0)
    assert report["status"] == "error"
    assert report["profiles"][0]["findings"]["counts"] == {"engine_unavailable": 1}
    assert report["profiles"][0]["findings"]["examples"] == []


def test_composite_key_and_nonstandard_dialect():
    contract = Contract(delimiter=";", keys=("id", "period"), text=("id",), numeric=("period",))
    source = parse_source(b"id;period;value\n01;1;hello\n01;2;bye\n", contract, 10, False, 10)
    engine = EngineResult(
        source.columns, ("str", "int", "str"), [("01", 2, "bye"), ("01", 1, "hello")], "fake"
    )
    run = _reconcile(source, engine, Profile("x", "pandas"), contract, 10, False)
    assert run["status"] == "pass"
    assert run["records"]["compared"] == 2
