"use client";

import { useState, useCallback, useEffect } from "react";
import { CheckCircle, XCircle, Clock, RefreshCw, ShieldAlert } from "lucide-react";
import { fetchApprovals, decideApproval } from "@/lib/api";
import { cn, formatDate } from "@/lib/utils";
import type { Approval } from "@/types";

const STATUS_CONFIG = {
  pending: { label: "Pending", icon: Clock, color: "text-amber-400" },
  approved: { label: "Approved", icon: CheckCircle, color: "text-emerald-400" },
  rejected: { label: "Rejected", icon: XCircle, color: "text-destructive" },
};

export default function ApprovalsPage() {
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<string>("pending");
  const [pendingDecision, setPendingDecision] = useState<{
    approval: Approval;
    decision: "approved" | "rejected";
  } | null>(null);
  const [comment, setComment] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchApprovals(filter || undefined);
      setApprovals(res.approvals || []);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to load approvals.");
    } finally {
      setLoading(false);
    }
  }, [filter]);

  useEffect(() => {
    load();
  }, [load]);

  const confirmDecision = async () => {
    if (!pendingDecision) return;
    setSubmitting(true);
    setError(null);
    try {
      const updated = await decideApproval(
        pendingDecision.approval.id,
        pendingDecision.decision,
        comment.trim() || undefined
      );
      setApprovals((prev) =>
        prev.map((a) => (a.id === updated.id ? updated : a))
      );
      setPendingDecision(null);
      setComment("");
      if (filter === "pending") {
        setApprovals((prev) => prev.filter((a) => a.id !== updated.id));
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to submit decision.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-6 animate-fade-in">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold text-foreground">
            Human Approvals
          </h2>
          <p className="text-sm text-muted-foreground mt-1">
            Review and authorize consequential AI workflow requests.
          </p>
        </div>
        <button
          onClick={load}
          disabled={loading}
          className="flex items-center gap-1.5 text-xs px-3 py-1.5 bg-secondary hover:bg-border rounded-md text-foreground transition-colors"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {/* Filter tabs */}
      <div className="flex gap-2">
        {[
          { key: "pending", label: "Pending" },
          { key: "approved", label: "Approved" },
          { key: "rejected", label: "Rejected" },
          { key: "", label: "History (All)" },
        ].map(({ key, label }) => (
          <button
            key={key || "all"}
            onClick={() => setFilter(key)}
            className={cn(
              "px-3 py-1.5 text-xs rounded-md transition-colors",
              filter === key
                ? "bg-primary text-primary-foreground"
                : "bg-secondary text-muted-foreground hover:text-foreground"
            )}
          >
            {label}
          </button>
        ))}
      </div>

      {error && (
        <div className="text-xs text-destructive bg-destructive/10 border border-destructive/20 rounded-lg px-4 py-3">
          {error}
        </div>
      )}

      {loading ? (
        <div className="text-center py-16 text-muted-foreground text-sm">
          Loading approval requests…
        </div>
      ) : approvals.length === 0 ? (
        <div className="text-center py-16 bg-card border border-border rounded-xl">
          <CheckCircle className="w-10 h-10 text-muted-foreground/40 mx-auto mb-3" />
          <p className="text-sm text-muted-foreground">
            No {filter || ""} approval requests found.
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {approvals.map((a) => (
            <ApprovalCard
              key={a.id}
              approval={a}
              onRequestDecision={(decision) =>
                setPendingDecision({ approval: a, decision })
              }
            />
          ))}
        </div>
      )}

      {/* Confirmation dialog */}
      {pendingDecision && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="bg-card border border-border rounded-xl max-w-md w-full p-5 space-y-4">
            <div className="flex items-center gap-2 text-sm font-semibold text-foreground">
              <ShieldAlert className="w-4 h-4 text-amber-400" />
              <span>
                Confirm{" "}
                {pendingDecision.decision === "approved"
                  ? "Approval"
                  : "Rejection"}
              </span>
            </div>
            <p className="text-xs text-muted-foreground">
              You are about to{" "}
              <strong className="text-foreground">
                {pendingDecision.decision === "approved" ? "approve" : "reject"}
              </strong>{" "}
              action{" "}
              <code className="text-primary">
                {pendingDecision.approval.action_type}
              </code>
              . This decision is permanent and recorded in the audit log.
            </p>
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground">
                Reviewer Comment (optional)
              </label>
              <textarea
                value={comment}
                onChange={(e) => setComment(e.target.value)}
                rows={2}
                placeholder="Add context for the audit log…"
                className="w-full bg-background border border-border rounded-lg px-3 py-2 text-xs text-foreground placeholder:text-muted-foreground outline-none focus:border-primary resize-none"
              />
            </div>
            <div className="flex justify-end gap-2">
              <button
                onClick={() => {
                  setPendingDecision(null);
                  setComment("");
                }}
                disabled={submitting}
                className="px-3 py-1.5 bg-secondary text-foreground text-xs rounded-md"
              >
                Cancel
              </button>
              <button
                onClick={confirmDecision}
                disabled={submitting}
                className={cn(
                  "px-3.5 py-1.5 text-xs font-medium rounded-md transition-colors disabled:opacity-50",
                  pendingDecision.decision === "approved"
                    ? "bg-emerald-600 hover:bg-emerald-500 text-white"
                    : "bg-destructive hover:bg-destructive/90 text-destructive-foreground"
                )}
              >
                {submitting
                  ? "Submitting…"
                  : pendingDecision.decision === "approved"
                  ? "Confirm Approve"
                  : "Confirm Reject"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function ApprovalCard({
  approval,
  onRequestDecision,
}: {
  approval: Approval;
  onRequestDecision: (decision: "approved" | "rejected") => void;
}) {
  const cfg = STATUS_CONFIG[approval.status];
  const Icon = cfg.icon;

  return (
    <div className="bg-card border border-border rounded-xl p-5 space-y-3">
      <div className="flex items-start justify-between gap-4">
        <div className="flex-1 min-w-0 space-y-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={cn(
                "flex items-center gap-1 text-xs font-medium",
                cfg.color
              )}
            >
              <Icon className="w-3.5 h-3.5" />
              {cfg.label}
            </span>
            <span className="text-xs text-muted-foreground">·</span>
            <span className="text-xs text-primary font-mono bg-primary/10 px-2 py-0.5 rounded">
              {approval.action_type}
            </span>
            <span className="text-[11px] text-muted-foreground font-mono">
              #{approval.id.slice(0, 8)}
            </span>
          </div>

          <p className="text-sm text-foreground font-medium">
            {approval.reason}
          </p>

          {approval.action_payload &&
            Object.keys(approval.action_payload).length > 0 && (
              <pre className="bg-background border border-border rounded-lg p-2.5 text-[11px] font-mono text-muted-foreground overflow-x-auto">
                {JSON.stringify(approval.action_payload, null, 2)}
              </pre>
            )}

          <div className="flex flex-wrap gap-4 text-xs text-muted-foreground pt-1">
            <span>Created: {formatDate(approval.created_at)}</span>
            {approval.reviewed_at && (
              <span>Reviewed: {formatDate(approval.reviewed_at)}</span>
            )}
          </div>
        </div>
      </div>

      {approval.status === "pending" && (
        <div className="flex gap-2 pt-2 border-t border-border/60">
          <button
            onClick={() => onRequestDecision("approved")}
            className="flex items-center gap-1.5 px-3 py-1.5 bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-400 text-xs rounded-md transition-colors font-medium"
          >
            <CheckCircle className="w-3.5 h-3.5" />
            Approve
          </button>
          <button
            onClick={() => onRequestDecision("rejected")}
            className="flex items-center gap-1.5 px-3 py-1.5 bg-destructive/10 hover:bg-destructive/20 text-destructive text-xs rounded-md transition-colors font-medium"
          >
            <XCircle className="w-3.5 h-3.5" />
            Reject
          </button>
        </div>
      )}
    </div>
  );
}
