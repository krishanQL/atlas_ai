"""
ATLAS Enterprise AI — Tests: Human-in-the-Loop Approvals
Covers approval request creation, ownership isolation, 409 conflict on
re-decision, REST API endpoints, post-approval resumption, LLM self-approval
prevention, and live end-to-end approval workflow against Supabase.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db import get_supabase_service_client
from app.rate_limit import rate_limiter
from app.schemas.chat import ChatRequest
from app.services.approval_service import (
    create_approval_request,
    get_user_approval,
    list_user_approvals,
    process_approval_decision,
)
from app.services.chat_service import remove_conversation, run_chat_turn
from app.vector import _get_conn

load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env", override=True)


class TestApprovalServiceUnit:
    def test_create_approval_always_starts_pending(self):
        user_id = str(uuid.uuid4())
        conv_id = str(uuid.uuid4())
        mock_supabase = MagicMock()
        mock_supabase.table.return_value.insert.return_value.execute.side_effect = [
            SimpleNamespace(
                data=[
                    {
                        "id": str(uuid.uuid4()),
                        "user_id": user_id,
                        "conversation_id": conv_id,
                        "action_type": "delete_documents",
                        "action_payload": {"target": "all"},
                        "reason": "Bulk delete requires approval",
                        "status": "pending",
                    }
                ]
            ),
            SimpleNamespace(data=[{"id": str(uuid.uuid4())}]),
        ]

        with patch("app.services.approval_service.get_supabase_service_client", return_value=mock_supabase):
            rec = create_approval_request(
                user_id=user_id,
                conversation_id=conv_id,
                action_type="delete_documents",
                action_payload={"target": "all"},
                reason="Bulk delete requires approval",
            )

        assert rec.status == "pending"
        assert rec.reviewed_by is None

    @pytest.mark.asyncio
    async def test_cross_user_decision_returns_404(self):
        approval_id = str(uuid.uuid4())
        attacker_id = str(uuid.uuid4())
        mock_supabase = MagicMock()
        (
            mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.maybe_single.return_value.execute.return_value
        ) = SimpleNamespace(data=None)

        with patch("app.services.approval_service.get_supabase_service_client", return_value=mock_supabase):
            from fastapi import HTTPException

            with pytest.raises(HTTPException) as exc:
                await process_approval_decision(
                    approval_id=approval_id,
                    user_id=attacker_id,
                    decision="approved",
                )
        assert exc.value.status_code == 404

    @pytest.mark.asyncio
    async def test_already_decided_approval_returns_409(self):
        approval_id = str(uuid.uuid4())
        user_id = str(uuid.uuid4())
        mock_supabase = MagicMock()
        (
            mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.maybe_single.return_value.execute.return_value
        ) = SimpleNamespace(
            data={
                "id": approval_id,
                "user_id": user_id,
                "action_type": "database_mutation",
                "action_payload": {},
                "reason": "Migration",
                "status": "approved",
            }
        )

        with patch("app.services.approval_service.get_supabase_service_client", return_value=mock_supabase):
            from fastapi import HTTPException

            with pytest.raises(HTTPException) as exc:
                await process_approval_decision(
                    approval_id=approval_id,
                    user_id=user_id,
                    decision="rejected",
                )
        assert exc.value.status_code == 409

    @pytest.mark.asyncio
    async def test_rejection_records_cancelled_audit_and_no_execution(self):
        approval_id = str(uuid.uuid4())
        user_id = str(uuid.uuid4())
        conv_id = str(uuid.uuid4())
        pending_row = {
            "id": approval_id,
            "user_id": user_id,
            "conversation_id": conv_id,
            "action_type": "delete_documents",
            "action_payload": {},
            "reason": "Bulk delete",
            "status": "pending",
        }
        rejected_row = {**pending_row, "status": "rejected", "reviewed_by": user_id}

        mock_supabase = MagicMock()
        (
            mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.maybe_single.return_value.execute.return_value
        ) = SimpleNamespace(data=pending_row)
        (
            mock_supabase.table.return_value.update.return_value.eq.return_value.eq.return_value.eq.return_value.execute.return_value
        ) = SimpleNamespace(data=[rejected_row])
        (
            mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.single.return_value.execute.return_value
        ) = SimpleNamespace(data=rejected_row)

        with patch("app.services.approval_service.get_supabase_service_client", return_value=mock_supabase), \
             patch("app.services.approval_service.save_message") as mock_save:
            res = await process_approval_decision(
                approval_id=approval_id,
                user_id=user_id,
                decision="rejected",
                comment="Too risky",
            )

        assert res.status == "rejected"
        mock_save.assert_called_once()
        assert "rejected" in mock_save.call_args.kwargs["content"].lower()


class TestApprovalsAPIUnit:
    @pytest.fixture
    def api_client(self, monkeypatch):
        monkeypatch.setenv("SECRET_KEY", "test-secret-key-that-is-at-least-32-chars-long")
        monkeypatch.setenv("SUPABASE_URL", "https://test.supabase.co")
        monkeypatch.setenv("SUPABASE_ANON_KEY", "test-anon-key")
        monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "test-service-role-key")
        monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://test:test@localhost:5432/test")
        monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
        monkeypatch.setenv("RIUS_DISABLED", "true")

        get_settings.cache_clear()
        get_supabase_service_client.cache_clear()
        rate_limiter.reset()

        with patch("app.main.ensure_bucket_exists"):
            from app.main import create_app

            app = create_app()
            with TestClient(app, raise_server_exceptions=False) as client:
                yield client

        get_settings.cache_clear()
        get_supabase_service_client.cache_clear()
        rate_limiter.reset()

    def test_decision_endpoint_validates_payload_and_delegates(self, api_client):
        user_id = str(uuid.uuid4())
        approval_id = str(uuid.uuid4())
        mock_supabase = MagicMock()
        mock_supabase.auth.get_user.return_value = SimpleNamespace(
            user=SimpleNamespace(id=user_id, email="approver@atlas.ai")
        )

        with patch("app.auth.get_supabase_service_client", return_value=mock_supabase):
            # Invalid decision value should return 422
            bad = api_client.post(
                f"/api/approvals/{approval_id}/decision",
                json={"decision": "auto_approved"},
                headers={"Authorization": "Bearer token"},
            )
            assert bad.status_code == 422

        fake_record = {
            "id": approval_id,
            "user_id": user_id,
            "conversation_id": None,
            "action_type": "database_mutation",
            "action_payload": {},
            "reason": "Migration",
            "status": "approved",
            "reviewed_by": user_id,
            "reviewed_at": "2026-12-01T12:00:00Z",
            "created_at": "2026-12-01T11:55:00Z",
        }
        with patch("app.auth.get_supabase_service_client", return_value=mock_supabase), \
             patch("app.routes.approvals.process_approval_decision", AsyncMock(return_value=fake_record)):
            ok = api_client.post(
                f"/api/approvals/{approval_id}/decision",
                json={"decision": "approved", "comment": "Verified"},
                headers={"Authorization": "Bearer token"},
            )
            assert ok.status_code == 200
            assert ok.json()["status"] == "approved"


# ------------------------------------------------------------------ #
# Live End-to-End Human-in-the-Loop Approval Integration Test
# ------------------------------------------------------------------ #
@pytest.mark.live
@pytest.mark.asyncio
async def test_live_approval_workflow_and_resumption():
    """
    1. Send consequential request via run_chat_turn -> creates pending approval in Supabase.
    2. Verify another user cannot read or decide it (404 isolation).
    3. Approve as owning user -> updates status, logs audit events, appends resumption message.
    4. Verify re-deciding fails with 409 Conflict.
    """
    get_settings.cache_clear()
    get_supabase_service_client.cache_clear()

    client = get_supabase_service_client()
    conn = await _get_conn()
    conv_id = str(uuid.uuid4())
    approval_id: str | None = None
    user_a: str | None = None
    user_b = str(uuid.uuid4())

    try:
        row = await conn.fetchrow("SELECT id FROM auth.users LIMIT 1;")
        if row:
            user_a = str(row["id"])
        else:
            created = client.auth.admin.create_user(
                {
                    "email": f"appr_{uuid.uuid4().hex[:8]}@example.com",
                    "password": "TestPassword123!",
                    "email_confirm": True,
                }
            )
            user_a = created.user.id

        # 1. Trigger consequential action via chat workflow
        chat_res = await run_chat_turn(
            ChatRequest(
                question="Please delete all documents from my knowledge base",
                conversation_id=conv_id,
            ),
            user_id=user_a,
        )
        assert chat_res.requires_approval is True
        assert chat_res.approval_id is not None
        approval_id = chat_res.approval_id

        # 2. Verify persisted pending record and listing
        pending = get_user_approval(approval_id=approval_id, user_id=user_a)
        assert pending.status == "pending"
        assert pending.action_type == "delete_documents"

        listed = list_user_approvals(user_id=user_a, status_filter="pending", limit=20)
        assert any(a.id == approval_id for a in listed.approvals)

        # 3. Cross-user isolation check
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as exc_iso:
            await process_approval_decision(
                approval_id=approval_id,
                user_id=user_b,
                decision="approved",
            )
        assert exc_iso.value.status_code == 404

        # 4. Owning user approves
        decided = await process_approval_decision(
            approval_id=approval_id,
            user_id=user_a,
            decision="approved",
            comment="Confirmed by owner",
        )
        assert decided.status == "approved"
        assert decided.reviewed_by == user_a
        assert decided.reviewed_at is not None

        # 5. Double-decision rejected with 409
        with pytest.raises(HTTPException) as exc_dup:
            await process_approval_decision(
                approval_id=approval_id,
                user_id=user_a,
                decision="rejected",
            )
        assert exc_dup.value.status_code == 409

        # 6. Verify audit trail and conversation resumption message
        audits = await conn.fetch(
            "SELECT event_type FROM audit_events WHERE user_id = $1 AND metadata->>'approval_id' = $2;",
            user_a,
            approval_id,
        )
        event_types = {a["event_type"] for a in audits}
        assert {"approval_requested", "approval_decision", "approval_action_executed"}.issubset(event_types)

        msgs = await conn.fetch(
            "SELECT role, content FROM chat_messages WHERE conversation_id = $1 ORDER BY created_at;",
            conv_id,
        )
        assert len(msgs) >= 3
        assert "approved" in msgs[-1]["content"].lower() or "authorized" in msgs[-1]["content"].lower()

    finally:
        if user_a:
            remove_conversation(user_id=user_a, conversation_id=conv_id)
            if approval_id:
                await conn.execute("DELETE FROM approvals WHERE id = $1;", approval_id)
                await conn.execute(
                    "DELETE FROM audit_events WHERE user_id = $1 AND metadata->>'approval_id' = $2;",
                    user_a,
                    approval_id,
                )
        await conn.close()
