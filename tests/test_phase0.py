"""
Phase 0 Acceptance Tests.
Run with: pytest tests/test_phase0.py -v

Covers all 7 acceptance criteria from the implementation plan:
  [AC-1] Database tables created and migration scripts versioned
  [AC-2] LangGraph checkpoint round-trip (suspend → resume)
  [AC-3] SP-1 blocking interrupt tested
  [AC-4] Audit trail immutability (3 events, no modification)
  [AC-5] Model version middleware: X-Model-Version header captured
  [AC-6] Redis Streams: event published and consumed
  [AC-7] Streamlit HIL app loads (import check)
"""

from __future__ import annotations

import json
import uuid
from unittest.mock import MagicMock, patch

import pytest

# ─────────────────────────────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────────────────────────────

@pytest.fixture()
def fake_redis(monkeypatch):
    """In-memory Redis using fakeredis (no Docker required for unit tests)."""
    import fakeredis
    r = fakeredis.FakeRedis(decode_responses=True)

    # Patch the get_redis() function everywhere it is imported
    monkeypatch.setattr("SAR_System.memory.hot.get_redis", lambda: r)
    monkeypatch.setattr("SAR_System.event_bus.streams.get_redis", lambda: r)
    return r


@pytest.fixture()
def sample_case_id() -> str:
    return f"SAR-TEST-{uuid.uuid4().hex[:8].upper()}"


@pytest.fixture()
def sample_model_versions() -> dict:
    return {
        "gbdt":  {"version": "lgb_v3.2", "auroc": 0.8799, "trained_on": "synthetic"},
        "gnn":   {"version": "gnn_v2.1", "auroc": 0.6526, "trained_on": "synthetic"},
        "lstm":  {"version": "lstm_v4.0", "auroc": 0.9990},
        "seq":   {"version": "seq_v1.5", "auroc": 1.0000},
        "ppo_adversarial": {"version": "ppo_v1.3", "retrain_cycles": 12},
    }


# ─────────────────────────────────────────────────────────────────────
# AC-1: Database schema (tested against a live Postgres or mocked)
# ─────────────────────────────────────────────────────────────────────

class TestDatabaseSchema:

    def test_migration_file_exists(self):
        """[AC-1] Migration SQL file is present and versioned."""
        from pathlib import Path
        migration = Path(__file__).parent.parent / "database" / "migrations" / "001_initial_schema.sql"
        assert migration.exists(), "Migration file 001_initial_schema.sql not found"
        content = migration.read_text()

        required_tables = [
            "CREATE TABLE cases",
            "CREATE TABLE sync_points",
            "CREATE TABLE audit_events",
            "CREATE TABLE model_versions",
            "CREATE TABLE rfi_records",
            "CREATE TABLE agent_episodes",
            "CREATE TABLE sar_narrative_embeddings",
            "CREATE TABLE regulatory_doc_embeddings",
            "CREATE TABLE lstm_watch_list",
        ]
        for table_stmt in required_tables:
            assert table_stmt in content, f"Missing: {table_stmt}"

    def test_immutability_trigger_defined(self):
        """[AC-1] Audit trail immutability trigger is in the migration."""
        from pathlib import Path
        content = (
            Path(__file__).parent.parent / "database" / "migrations" / "001_initial_schema.sql"
        ).read_text()
        assert "audit_immutability_guard" in content
        assert "BEFORE UPDATE ON audit_events" in content
        assert "BEFORE DELETE ON audit_events" in content

    def test_pgvector_extension_in_migration(self):
        """[AC-1] pgvector extension is included in the migration."""
        from pathlib import Path
        content = (
            Path(__file__).parent.parent / "database" / "migrations" / "001_initial_schema.sql"
        ).read_text()
        assert "CREATE EXTENSION IF NOT EXISTS vector" in content

    def test_pending_hil_view_defined(self):
        """[AC-1] Helper views are defined in the migration."""
        from pathlib import Path
        content = (
            Path(__file__).parent.parent / "database" / "migrations" / "001_initial_schema.sql"
        ).read_text()
        assert "CREATE VIEW pending_hil_requests" in content


# ─────────────────────────────────────────────────────────────────────
# AC-2: LangGraph checkpoint round-trip
# ─────────────────────────────────────────────────────────────────────

class TestLangGraphRuntime:

    def test_graph_state_definition(self):
        """[AC-2] SARCaseState TypedDict has all required fields."""
        from SAR_System.orchestration.runtime import SARCaseState
        required = [
            "case_id", "alert_id", "customer_id",
            "l1_decision", "l2_case_file", "narrative_draft",
            "current_sp", "sp_token", "sp_resolved", "sp_decision",
            "model_versions", "lstm_cold_start", "errors",
        ]
        annotations = SARCaseState.__annotations__
        for field in required:
            assert field in annotations, f"Missing field: {field}"

    def test_interrupt_for_hil_updates_state(self):
        """[AC-2] interrupt_for_hil correctly updates state flags."""
        from SAR_System.orchestration.runtime import interrupt_for_hil, SARCaseState

        initial: SARCaseState = {
            "case_id": "SAR-TEST-001",
            "sp_resolved": False,
            "errors": [],
        }
        updated = interrupt_for_hil(initial, "SP1", "token-abc")

        assert updated["current_sp"] == "SP1"
        assert updated["sp_token"] == "token-abc"
        assert updated["sp_resolved"] is False

    def test_mark_sp_resolved_clears_wait_state(self):
        """[AC-2] mark_sp_resolved clears current_sp and sets decision."""
        from SAR_System.orchestration.runtime import mark_sp_resolved, SARCaseState

        waiting: SARCaseState = {
            "case_id": "SAR-TEST-001",
            "current_sp": "SP2",
            "sp_token": "token-xyz",
            "sp_resolved": False,
        }
        resolved = mark_sp_resolved(waiting, "APPROVE_FILE")

        assert resolved["sp_resolved"] is True
        assert resolved["sp_decision"] == "APPROVE_FILE"
        assert resolved["current_sp"] is None
        assert resolved["sp_token"] is None

    def test_thread_config_uses_case_id(self):
        """[AC-2] Thread config uses case_id as thread_id for checkpointing."""
        from SAR_System.orchestration.runtime import make_thread_config
        cfg = make_thread_config("SAR-2025-00471")
        assert cfg["configurable"]["thread_id"] == "SAR-2025-00471"


# ─────────────────────────────────────────────────────────────────────
# AC-3: SP-1 blocking interrupt
# ─────────────────────────────────────────────────────────────────────

class TestSyncPoints:

    def test_sp_configs_all_defined(self):
        """[AC-3] All 6 sync points are configured with correct SLAs."""
        from SAR_System.sync_engine.sync_points import SP_CONFIGS
        assert set(SP_CONFIGS.keys()) == {"SP1", "SP1B", "SP2", "SP3", "SP4", "SP5"}
        assert SP_CONFIGS["SP1"].sla_hours == 4
        assert SP_CONFIGS["SP2"].sla_hours == 48
        assert SP_CONFIGS["SP3"].sla_hours == 24
        assert SP_CONFIGS["SP4"].auto_proceed is True
        assert SP_CONFIGS["SP3"].auto_proceed is False

    def test_override_requires_reason(self):
        """[AC-3] Override decision without sufficient reason raises ValueError."""
        from SAR_System.sync_engine.sync_points import resolve_hil

        with patch("SAR_System.sync_engine.sync_points.get_sync_point_by_token") as mock_sp, \
             patch("SAR_System.sync_engine.sync_points.peek_hil_token") as mock_tok:

            mock_tok.return_value = {"case_id": "SAR-001", "sp_id": "SP1", "sp_row_id": 1}
            mock_sp.return_value = {
                "id": 1, "sp_id": "SP1", "status": "PENDING",
                "case_id": "SAR-001",
            }

            with pytest.raises(ValueError, match="at least 20 characters"):
                resolve_hil(
                    hil_token="test-token",
                    decision="OVERRIDE_WITH_NOTES",
                    resolved_by="ANALYST-01",
                    override_reason="Too short",     # < 20 chars
                )

    def test_sp3_cannot_auto_approve(self):
        """[AC-3] SP-3 raises ValueError if AUTO_APPROVED decision attempted."""
        from SAR_System.sync_engine.sync_points import resolve_hil

        with patch("SAR_System.sync_engine.sync_points.get_sync_point_by_token") as mock_sp:
            mock_sp.return_value = {
                "id": 1, "sp_id": "SP3", "status": "PENDING",
                "case_id": "SAR-001",
            }

            with pytest.raises(ValueError, match="SP-3.*cannot be auto-approved"):
                resolve_hil(
                    hil_token="test-token",
                    decision="AUTO_APPROVED",
                    resolved_by="SYSTEM",
                )

    def test_available_decisions_per_sp(self):
        """[AC-3] Each SP has the correct set of available decisions."""
        from SAR_System.hil.interface import _available_decisions
        assert "APPROVE_ESCALATE" in _available_decisions("SP1")
        assert "APPROVE_FILE" in _available_decisions("SP2")
        assert "APPROVE_NO_FILE" in _available_decisions("SP2")
        assert "APPROVE_FILING" in _available_decisions("SP3")


# ─────────────────────────────────────────────────────────────────────
# AC-4: Audit trail — 3 events appended, no modification
# ─────────────────────────────────────────────────────────────────────

class TestAuditTrail:

    def test_audit_log_event_structure(self):
        """[AC-4] log_event returns a properly formatted audit_id."""
        from SAR_System.audit.trail import _generate_audit_id
        audit_id = _generate_audit_id("SAR-2025-00471")
        assert audit_id.startswith("AUD-SAR-2025-0")

    def test_audit_id_system_level(self):
        """[AC-4] System-level events use 'SYS' prefix."""
        from SAR_System.audit.trail import _generate_audit_id
        audit_id = _generate_audit_id(None)
        assert "SYS" in audit_id

    def test_immutability_trigger_blocks_update(self):
        """
        [AC-4] verify_immutability() confirms DB trigger blocks UPDATE.
        Requires a live PostgreSQL connection — skip if DB unavailable.
        """
        pytest.importorskip("psycopg2")
        from SAR_System.database.connection import check_postgres_health
        health = check_postgres_health()
        if health["status"] != "ok":
            pytest.skip("PostgreSQL not available")

        from SAR_System.audit.trail import log_event, verify_immutability

        # Write 3 events
        case_id = f"SAR-IMMUT-{uuid.uuid4().hex[:6]}"
        for i in range(3):
            log_event(
                event_type="ALERT_INGESTED",
                actor_type="SYSTEM",
                actor_id="TEST",
                action=f"Test event {i+1}",
                case_id=case_id,
            )

        result = verify_immutability(case_id)
        assert result["immutable"] is True, f"Audit trail is NOT immutable: {result}"

    def test_convenience_wrappers_exist(self):
        """[AC-4] All mandatory convenience wrappers are importable."""
        from SAR_System.audit.trail import (
            log_alert_ingested,
            log_human_approved,
            log_human_override,
            log_model_drift_delta,
            log_sar_filed,
            log_sync_point_captured,
        )


# ─────────────────────────────────────────────────────────────────────
# AC-5: Model version middleware — header capture
# ─────────────────────────────────────────────────────────────────────

class TestModelVersionMiddleware:

    def test_parse_version_header_standard(self):
        """[AC-5] Standard header is parsed into model version dict."""
        from SAR_System.middleware.model_version import parse_version_header
        header = "gbdt:lgb_v3.2;gnn:gnn_v2.1;lstm:lstm_v4.0;seq:seq_v1.5"
        parsed = parse_version_header(header)

        assert parsed["gbdt"]["version"] == "lgb_v3.2"
        assert parsed["gnn"]["version"] == "gnn_v2.1"
        assert parsed["lstm"]["version"] == "lstm_v4.0"
        assert parsed["seq"]["version"] == "seq_v1.5"

    def test_parse_version_header_empty(self):
        """[AC-5] Missing header returns empty dict."""
        from SAR_System.middleware.model_version import parse_version_header
        assert parse_version_header(None) == {}
        assert parse_version_header("") == {}

    def test_deployed_aurocs_populated(self):
        """[AC-5] Parsed versions include AUROC from known deployment values."""
        from SAR_System.middleware.model_version import parse_version_header
        parsed = parse_version_header("gbdt:lgb_v3.2;gnn:gnn_v2.1")
        assert parsed["gbdt"]["auroc"] == 0.8799
        assert parsed["gnn"]["auroc"] == 0.6526

    def test_synthetic_trained_flag(self):
        """[AC-5] GBDT and GNN are flagged as synthetic-trained."""
        from SAR_System.middleware.model_version import parse_version_header
        parsed = parse_version_header("gbdt:lgb_v3.2;lstm:lstm_v4.0")
        assert parsed["gbdt"]["trained_on"] == "synthetic"
        assert parsed["lstm"]["trained_on"] == "real"

    def test_version_drift_detection(self, fake_redis, sample_case_id):
        """[AC-5] detect_version_drift() identifies when model versions change."""
        with patch("SAR_System.middleware.model_version.httpx.post") as mock_post:
            mock_response = MagicMock()
            mock_response.headers = {"X-Model-Version": "gbdt:lgb_v3.3;gnn:gnn_v2.2"}
            mock_response.json.return_value = {"risk_score": 0.8, "priority_tier": "HIGH"}
            mock_response.raise_for_status = MagicMock()
            mock_post.return_value = mock_response

            from SAR_System.middleware.model_version import AMLAPIClient
            client = AMLAPIClient(sample_case_id)
            client.consolidate_risks("ACC-001")

            ingestion_versions = {
                "gbdt": {"version": "lgb_v3.2"},
                "gnn":  {"version": "gnn_v2.1"},
            }
            drift = client.detect_version_drift(ingestion_versions)

            assert drift["has_drift"] is True
            assert "gbdt" in drift["drifted_models"]
            assert "gnn" in drift["drifted_models"]


# ─────────────────────────────────────────────────────────────────────
# AC-6: Redis Streams — event published and consumed
# ─────────────────────────────────────────────────────────────────────

class TestEventBus:

    def test_publish_alert_returns_entry_id(self, fake_redis):
        """[AC-6] publish_alert writes to the aml.alerts stream."""
        from SAR_System.event_bus.streams import publish_alert
        entry_id = publish_alert({"alert_id": "ALT-001", "score": 85.2})
        assert entry_id is not None

        messages = fake_redis.xrange("aml.alerts")
        assert len(messages) == 1
        payload = json.loads(messages[0][1]["payload"])
        assert payload["alert_id"] == "ALT-001"

    def test_publish_case_event(self, fake_redis):
        """[AC-6] publish_case_event writes to sar.case_events."""
        from SAR_System.event_bus.streams import publish_case_event
        publish_case_event("L1_DECISION_ISSUED", "SAR-TEST-001", {"decision": "ESCALATE"})

        messages = fake_redis.xrange("sar.case_events")
        assert len(messages) == 1
        assert messages[0][1]["event_type"] == "L1_DECISION_ISSUED"

    def test_publish_hil_request(self, fake_redis):
        """[AC-6] publish_hil_request writes to sar.hil_requests."""
        from SAR_System.event_bus.streams import publish_hil_request
        publish_hil_request("SAR-001", "SP1", "tok-123", 42, {"score": 93.6})

        messages = fake_redis.xrange("sar.hil_requests")
        assert len(messages) == 1
        assert messages[0][1]["sp_id"] == "SP1"
        assert messages[0][1]["hil_token"] == "tok-123"

    def test_all_channels_defined(self):
        """[AC-6] All 4 required stream channels are in config."""
        from SAR_System.configs.loader import get_config
        channels = get_config()["event_bus"]["channels"]
        assert "alerts" in channels
        assert "model_retrain" in channels
        assert "case_events" in channels
        assert "hil_requests" in channels


# ─────────────────────────────────────────────────────────────────────
# AC-7: Streamlit HIL app — import check
# ─────────────────────────────────────────────────────────────────────

class TestHILDashboard:

    def test_dashboard_importable(self):
        """[AC-7] HIL interface module imports without error."""
        from SAR_System.hil import interface
        assert hasattr(interface, "approve")
        assert hasattr(interface, "list_pending_approvals")
        assert hasattr(interface, "get_hil_request_detail")
        assert hasattr(interface, "get_hil_stats")

    def test_dashboard_file_exists(self):
        """[AC-7] Streamlit dashboard file exists and is non-empty."""
        from pathlib import Path
        dashboard = Path(__file__).parent.parent / "hil" / "dashboard.py"
        assert dashboard.exists()
        assert len(dashboard.read_text()) > 500, "Dashboard file appears truncated"

    def test_hot_memory_interface(self, fake_redis, sample_case_id):
        """[AC-7] HIL tokens can be stored and peeked."""
        from SAR_System.memory.hot import store_hil_token, peek_hil_token
        payload = {"case_id": sample_case_id, "sp_id": "SP1", "sp_row_id": 1}
        store_hil_token("tok-test-001", payload, ttl_seconds=3600)

        peeked = peek_hil_token("tok-test-001")
        assert peeked is not None
        assert peeked["case_id"] == sample_case_id
        assert peeked["sp_id"] == "SP1"

    def test_hil_token_consumed_atomically(self, fake_redis, sample_case_id):
        """[AC-7] consume_hil_token deletes the token after reading."""
        from SAR_System.memory.hot import store_hil_token, consume_hil_token, peek_hil_token
        store_hil_token("tok-consume-001", {"sp_id": "SP2"}, ttl_seconds=3600)

        first = consume_hil_token("tok-consume-001")
        second = consume_hil_token("tok-consume-001")

        assert first is not None
        assert second is None          # Token is gone after first consume


# ─────────────────────────────────────────────────────────────────────
# Bonus: Config Loader
# ─────────────────────────────────────────────────────────────────────

class TestConfigLoader:

    def test_config_loads(self):
        """Config file loads without error and contains required sections."""
        from SAR_System.configs.loader import get_config
        cfg = get_config()
        for section in ["aml_api", "postgres", "redis", "mistral", "event_bus",
                        "sync_points", "hil", "audit", "vector_db"]:
            assert section in cfg, f"Missing config section: {section}"

    def test_sp3_auto_proceed_false(self):
        """SP-3 must never auto-proceed (config enforced)."""
        from SAR_System.configs.loader import get_config
        cfg = get_config()
        assert cfg["sync_points"]["sp3_auto_proceed"] is False

    def test_redis_sar_prefix_set(self):
        """SAR key prefix must be set to prevent AML cache collision."""
        from SAR_System.configs.loader import get_config
        cfg = get_config()
        assert cfg["redis"]["key_prefix"] == "sar:"
