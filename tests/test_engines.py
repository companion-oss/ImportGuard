"""Integration tests query installed engines, never mock their parsing."""

import json

import pytest

from importguard import Contract, Profile, audit_file
from importguard.cli import main


def write(tmp_path, data):
    path = tmp_path / "input.csv"
    path.write_bytes(data)
    return path


@pytest.mark.parametrize(
    "engine,package,safe_options",
    [
        (
            "pandas",
            "pandas",
            {"dtype": {"id": "string", "state": "string"}, "keep_default_na": False},
        ),
        (
            "arrow",
            "pyarrow",
            {
                "convert_options": {
                    "column_types": {"id": "string", "state": "string"},
                    "strings_can_be_null": False,
                }
            },
        ),
        ("polars", "polars", {"schema_overrides": {"id": "String", "state": "String"}}),
        ("duckdb", "duckdb", {"all_varchar": True, "force_not_null": ["id", "state"]}),
    ],
)
def test_safe_profiles(engine, package, safe_options, tmp_path):
    pytest.importorskip(package)
    path = write(tmp_path, b'id,state\n0007,NA\n0012,NULL\n0020,""\n')
    contract = Contract(text=("id", "state"))
    result = audit_file(path, [Profile("safe", engine, safe_options)], contract)
    assert result["status"] == "pass", result
    assert result["profiles"][0]["records"]["compared"] == 3


def test_default_pandas_and_typo(tmp_path):
    pd = pytest.importorskip("pandas")
    path = write(tmp_path, b"id,state\n0007,NA\n0012,NULL\n")
    contract = Contract(text=("id", "state"))
    report = audit_file(
        path,
        [Profile("default", "pandas"), Profile("typo", "pandas", {"dtype": {"idd": "string"}})],
        contract,
    )
    assert report["status"] == "fail"
    assert report["profiles"][0]["engine_version"] == pd.__version__
    assert report["profiles"][0]["findings"]["counts"].get("text_type_changed") == 2
    assert report["profiles"][0]["findings"]["counts"].get("unexpected_null") == 2
    # If a future release rejects unknown dtype keys, that also fails the audit.
    assert report["profiles"][1]["status"] != "pass"


def test_arrow_null_row_roundtrip(tmp_path):
    pa = pytest.importorskip("pyarrow")
    ac = pytest.importorskip("pyarrow.csv")
    path = tmp_path / "roundtrip.csv"
    ac.write_csv(pa.table({"n": [1, None, 3, None, 5]}), path)
    report = audit_file(
        path,
        [
            Profile("default", "arrow"),
            Profile("preserve", "arrow", {"parse_options": {"ignore_empty_lines": False}}),
        ],
        Contract(null_tokens=("",), numeric=("n",)),
    )
    assert report["profiles"][1]["status"] == "pass", report
    if pa.__version__ == "25.0.1":
        assert report["profiles"][0]["records"]["unaccounted"] == 2


def test_duckdb_late_decimal(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    path = write(tmp_path, b"a\n" + b"1\n" * 20479 + b"1.5\n")
    report = audit_file(
        path,
        [Profile("default", "duckdb"), Profile("full-sample", "duckdb", {"sample_size": -1})],
        Contract(numeric=("a",)),
    )
    assert report["profiles"][1]["status"] == "pass", report
    if duckdb.__version__ == "2.0.1":
        assert report["profiles"][0]["findings"]["counts"]["numeric_value_changed"] == 1


def test_duckdb_reject_accounting(tmp_path):
    pytest.importorskip("duckdb")
    path = write(tmp_path, b"id,value\n1,a\n2,b,extra\n3,c\n")
    options = {
        "delim": ",",
        "header": True,
        "auto_detect": False,
        "columns": {"id": "BIGINT", "value": "VARCHAR"},
        "store_rejects": True,
    }
    report = audit_file(
        path,
        [Profile("rejects", "duckdb", options)],
        Contract(allow_rejected=True, keys=("id",), numeric=("id",)),
    )
    run = report["profiles"][0]
    assert run["records"]["observed_rejected"] == 1, report
    assert run["records"]["accepted"] == 2
    assert run["records"]["unaccounted"] == 0
    assert report["status"] == "pass"


def test_duckdb_issue_27906(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    path = tmp_path / "payees.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write("id,amount,code,remarks\n")
        for i in range(10_000):
            extra = "," + "x" * 1500 if i % 2 == 0 else ""
            handle.write(f"{i},{i % 997}.50,C{i}," + "x" * 1500 + extra + "\n")
    options = {
        "delim": ",",
        "header": True,
        "auto_detect": False,
        "columns": {"id": "BIGINT", "amount": "DOUBLE", "code": "VARCHAR", "remarks": "VARCHAR"},
        "store_rejects": True,
    }
    report = audit_file(
        path,
        [Profile("rejects", "duckdb", options)],
        Contract(allow_rejected=True, keys=("id",), numeric=("id", "amount")),
        max_findings=2,
    )
    run = report["profiles"][0]
    counts = run["records"]
    assert counts["source"] == 10000
    if duckdb.__version__ == "2.0.1":
        assert (counts["accepted"], counts["observed_rejected"], counts["unaccounted"]) == (
            3526,
            3526,
            2948,
        )
        assert run["findings"]["counts"]["missing_key"] == 2948
        assert report["status"] == "fail"
    else:
        # Versions can fix the upstream issue. Either result must conserve
        # records or correctly report the deficit, never assert a broken version.
        assert counts["unaccounted"] == max(
            0, 10000 - counts["accepted"] - counts["observed_rejected"]
        )
        if counts["unaccounted"]:
            assert report["status"] == "fail"


def test_polars_blank_record_difference(tmp_path):
    pytest.importorskip("polars")
    path = write(tmp_path, b"id,value\n1,a\n\n2,b\n")
    report = audit_file(path, [Profile("polars", "polars")], Contract(blank_lines="skip"))
    run = report["profiles"][0]
    if run["engine_version"] == "2.2.0":
        assert run["records"]["excess"] == 1
        assert report["status"] == "fail"


def test_cli_json_and_exit_codes(tmp_path, capsys):
    pytest.importorskip("pandas")
    path = write(tmp_path, b"id\n0007\n")
    assert main(["audit", str(path), "--engine", "pandas", "--text", "id", "--format", "json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["status"] == "fail"
    profile = tmp_path / "p.json"
    profile.write_text(
        json.dumps({"name": "safe", "engine": "pandas", "options": {"dtype": {"id": "string"}}})
    )
    assert main(["audit", str(path), "--profile", str(profile), "--text", "id"]) == 0
    assert "PASS" in capsys.readouterr().out
    assert (
        main(["audit", str(path), "--engine", "pandas", "--text", "unknown", "--format", "json"])
        == 2
    )
    assert json.loads(capsys.readouterr().out)["status"] == "error"
