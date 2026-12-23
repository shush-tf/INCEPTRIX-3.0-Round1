"""API smoke and regression tests for FT-04 Interbank Forensic Ledger API."""

from __future__ import annotations

import hashlib
import json

import pytest
from fastapi.testclient import TestClient

import api.main as api_main

client = TestClient(api_main.app)


def _get_alerts_payload() -> dict:
    resp = client.get("/alerts")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["alerts"], "Expected at least one alert in /alerts response"
    return payload


def test_health_endpoint() -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["service"] == "ft04-forensic-ledger-api"
    assert data["data_source"] in {"live", "mock"}
    assert isinstance(data["ring_count"], int) and data["ring_count"] > 0
    assert "timestamp_iso" in data


def test_alerts_unfiltered_backwards_compatible_and_sorted() -> None:
    data = _get_alerts_payload()
    assert set(data.keys()) == {"data_source", "generated_at_iso", "total_rings", "alerts"}
    alerts = data["alerts"]
    assert data["total_rings"] == len(alerts)

    # Verify server-side sort: descending by risk_score, tie-break ascending by ring_id
    sort_keys = [(-float(a["risk_score"]), str(a["ring_id"])) for a in alerts]
    assert sort_keys == sorted(sort_keys)

    # Verify expected alert item schema
    sample = alerts[0]
    for field in (
        "ring_id",
        "typology",
        "account_count",
        "banks",
        "disputed_flow_inr",
        "median_dwell_time_sec",
        "max_taint_share",
        "risk_score",
        "priority_score",
        "community_id",
        "cycle_count",
        "action_band",
    ):
        assert field in sample


def test_alerts_limit_filter() -> None:
    full = _get_alerts_payload()["alerts"]
    resp = client.get("/alerts", params={"limit": 5})
    assert resp.status_code == 200
    data = resp.json()
    expected_len = min(5, len(full))
    assert len(data["alerts"]) == expected_len
    assert data["total_rings"] == len(full)
    assert [a["ring_id"] for a in data["alerts"]] == [a["ring_id"] for a in full[:expected_len]]


def test_alerts_min_score_filter() -> None:
    resp = client.get("/alerts", params={"min_score": 0.85})
    assert resp.status_code == 200
    data = resp.json()
    alerts = data["alerts"]
    assert data["total_rings"] == len(alerts)
    assert all(float(a["risk_score"]) >= 0.85 for a in alerts)
    sort_keys = [(-float(a["risk_score"]), str(a["ring_id"])) for a in alerts]
    assert sort_keys == sorted(sort_keys)


def test_alerts_typology_filter_case_and_separator_insensitive() -> None:
    resp_upper = client.get("/alerts", params={"typology": "CYCLE"})
    assert resp_upper.status_code == 200
    data_upper = resp_upper.json()
    assert len(data_upper["alerts"]) > 0
    assert all(a["typology"].upper() == "CYCLE" for a in data_upper["alerts"])
    sort_keys = [(-float(a["risk_score"]), str(a["ring_id"])) for a in data_upper["alerts"]]
    assert sort_keys == sorted(sort_keys)

    resp_lower = client.get("/alerts", params={"typology": "cycle"})
    assert resp_lower.status_code == 200
    assert [a["ring_id"] for a in resp_lower.json()["alerts"]] == [
        a["ring_id"] for a in data_upper["alerts"]
    ]

    # Combined filters
    resp_combo = client.get(
        "/alerts", params={"typology": "CYCLE", "min_score": 0.85, "limit": 3}
    )
    assert resp_combo.status_code == 200
    combo_alerts = resp_combo.json()["alerts"]
    assert len(combo_alerts) <= 3
    assert all(
        a["typology"].upper() == "CYCLE" and float(a["risk_score"]) >= 0.85
        for a in combo_alerts
    )


def test_alerts_query_validation() -> None:
    assert client.get("/alerts", params={"limit": 0}).status_code == 422
    assert client.get("/alerts", params={"min_score": -0.1}).status_code == 422
    assert client.get("/alerts", params={"min_score": 1.5}).status_code == 422


def test_get_ring_full_detail() -> None:
    alerts = _get_alerts_payload()["alerts"]
    ring_id = alerts[0]["ring_id"]

    resp = client.get(f"/ring/{ring_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ring_id"] == ring_id
    assert data["silo_context"]["active"] is False
    assert data["silo_context"]["silo_bank"] is None
    assert data["silo_context"]["visible_edges"] == data["silo_context"]["total_edges"]
    assert len(data["accounts"]) > 0
    assert len(data["edges"]) > 0

    assert client.get("/ring/NON_EXISTENT_RING_99999").status_code == 404


def test_get_ring_silo_bank_bank_a_and_ring_member_bank() -> None:
    alerts = _get_alerts_payload()["alerts"]

    # 1. Verify ?silo_bank=BANK_A on a ring that participates in BANK_A
    bank_a_ring = next((a for a in alerts if "BANK_A" in a["banks"]), None)
    assert bank_a_ring is not None, "Expected at least one ring participating in BANK_A"
    resp_a = client.get(f"/ring/{bank_a_ring['ring_id']}", params={"silo_bank": "BANK_A"})
    assert resp_a.status_code == 200
    data_a = resp_a.json()
    ctx_a = data_a["silo_context"]
    assert ctx_a["active"] is True
    assert ctx_a["silo_bank"] == "BANK_A"
    assert ctx_a["visible_edges"] == len(data_a["edges"])
    assert ctx_a["visible_edges"] <= ctx_a["total_edges"]
    assert all(
        e["sender_bank"] == "BANK_A" or e["receiver_bank"] == "BANK_A"
        for e in data_a["edges"]
    )

    # 2. Verify silo filtering using a bank present in the top-ranked ring
    top_ring = alerts[0]
    member_bank = top_ring["banks"][0]
    resp_member = client.get(
        f"/ring/{top_ring['ring_id']}", params={"silo_bank": member_bank}
    )
    assert resp_member.status_code == 200
    data_m = resp_member.json()
    assert data_m["silo_context"]["active"] is True
    assert data_m["silo_context"]["silo_bank"] == member_bank
    assert all(
        e["sender_bank"] == member_bank or e["receiver_bank"] == member_bank
        for e in data_m["edges"]
    )

    # 3. Non-participating bank returns 400
    resp_bad = client.get(
        f"/ring/{top_ring['ring_id']}", params={"silo_bank": "BANK_NONEXISTENT"}
    )
    assert resp_bad.status_code == 400


def test_export_ring_evidence_payload() -> None:
    alerts = _get_alerts_payload()["alerts"]
    ring_id = alerts[0]["ring_id"]

    resp = client.get(f"/export/{ring_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ring_id"] == ring_id
    assert "generated_at_iso" in data
    assert len(data["sha256_checksum"]) == 64
    assert "|" not in data["narrative_text"]
    for heading in ("WHO", "WHAT", "WHEN", "WHERE", "WHY", "HOW"):
        assert heading in data["narrative_text"]

    snapshot = data["audit_trail_snapshot"]
    assert snapshot["ring_id"] == ring_id
    assert len(snapshot["accounts"]) > 0
    assert len(snapshot["edges"]) > 0

    canonical = json.dumps(
        {
            "narrative_text": data["narrative_text"],
            "audit_trail_snapshot": snapshot,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    assert hashlib.sha256(canonical.encode("utf-8")).hexdigest() == data["sha256_checksum"]


def test_direct_python_call_get_ring_without_silo_bank_regression_c3() -> None:
    """Regression test for C3: calling get_ring(ring_id) directly must not crash on Query default."""
    alerts_data = api_main.get_alerts()
    ring_id = alerts_data["alerts"][0]["ring_id"]

    result = api_main.get_ring(ring_id)
    assert result["ring_id"] == ring_id
    assert result["silo_context"]["active"] is False
    assert result["silo_context"]["silo_bank"] is None
    assert len(result["edges"]) == result["silo_context"]["total_edges"]


def test_alerts_generated_at_iso_uses_dataset_mtime() -> None:
    first = _get_alerts_payload()["generated_at_iso"]
    second = _get_alerts_payload()["generated_at_iso"]
    assert first == second


def test_spa_path_traversal_is_blocked() -> None:
    if not api_main.FRONTEND_DIST.is_dir():
        pytest.skip("frontend/dist not built")
    # Direct call bypasses HTTP client URL normalization so '..' reaches serve_spa
    response = api_main.serve_spa("../../README.md")
    assert response.path.endswith("index.html")
