"use client";

import { useEffect, useState, useCallback } from "react";
import Link from "next/link";
import {
  FileText,
  MessageSquare,
  Layers,
  CheckCircle,
  RefreshCw,
  Activity,
  Cpu,
  ArrowRight,
} from "lucide-react";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
} from "recharts";
import { fetchHealth, fetchMetrics, fetchReadiness } from "@/lib/api";
import { formatDate } from "@/lib/utils";
import type { Metrics } from "@/types";

export default function OverviewPage() {
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [backendOk, setBackendOk] = useState<boolean | null>(null);
  const [dbReady, setDbReady] = useState<boolean | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    const [mRes, hRes, rRes] = await Promise.allSettled([
      fetchMetrics(),
      fetchHealth(),
      fetchReadiness(),
    ]);

    if (mRes.status === "fulfilled") {
      setMetrics(mRes.value);
    } else {
      setError(mRes.reason?.message || "Failed to load workspace metrics.");
    }
    setBackendOk(hRes.status === "fulfilled");
    setDbReady(rRes.status === "fulfilled");
    setLoading(false);
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const usageChartData = metrics
    ? [
        { name: "Documents", count: metrics.documents.total },
        { name: "Indexed", count: metrics.documents.indexed },
        { name: "Conversations", count: metrics.conversations.total },
        { name: "AI Replies", count: metrics.usage.ai_requests },
        { name: "Approvals", count: metrics.approvals.total },
      ]
    : [];

  return (
    <div className="space-y-6 animate-fade-in">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold text-foreground">
            Workspace Overview
          </h2>
          <p className="text-sm text-muted-foreground mt-1">
            Live knowledge base, conversation activity, and system health.
          </p>
        </div>
        <button
          onClick={loadAll}
          disabled={loading}
          className="flex items-center gap-1.5 text-xs px-3 py-1.5 bg-secondary hover:bg-border rounded-md text-foreground transition-colors disabled:opacity-50"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {error && (
        <div className="text-xs text-destructive bg-destructive/10 border border-destructive/20 rounded-lg px-4 py-3">
          {error}
        </div>
      )}

      {/* KPI cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <StatCard
          label="Total Documents"
          value={metrics ? String(metrics.documents.total) : "—"}
          hint={
            metrics
              ? `${metrics.documents.indexed} indexed · ${metrics.documents.failed} failed`
              : "Loading…"
          }
          color="text-primary"
          icon={FileText}
          href="/documents"
        />
        <StatCard
          label="Conversations"
          value={metrics ? String(metrics.conversations.total) : "—"}
          hint={
            metrics
              ? `${metrics.conversations.total_messages} total messages`
              : "Loading…"
          }
          color="text-violet-400"
          icon={MessageSquare}
          href="/chat"
        />
        <StatCard
          label="Indexed Chunks"
          value={metrics ? String(metrics.documents.total_chunks) : "—"}
          hint="Stored in Supabase pgvector"
          color="text-emerald-400"
          icon={Layers}
          href="/documents"
        />
        <StatCard
          label="Pending Approvals"
          value={metrics ? String(metrics.approvals.pending) : "—"}
          hint={
            metrics
              ? `${metrics.approvals.total} total requests`
              : "Loading…"
          }
          color="text-amber-400"
          icon={CheckCircle}
          href="/approvals"
        />
      </div>

      {/* Charts + AI Usage + System Status */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        {/* Usage Chart */}
        <div className="lg:col-span-2 bg-card border border-border rounded-xl p-5 space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-foreground flex items-center gap-2">
              <Cpu className="w-4 h-4 text-primary" />
              AI Usage Statistics
            </h3>
            {metrics && (
              <span className="text-xs text-muted-foreground">
                Tokens:{" "}
                <strong className="text-foreground">
                  {metrics.usage.total_tokens !== null
                    ? metrics.usage.total_tokens.toLocaleString()
                    : "Unavailable"}
                </strong>
              </span>
            )}
          </div>

          {metrics && usageChartData.some((d) => d.count > 0) ? (
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={usageChartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#252a38" />
                <XAxis dataKey="name" tick={{ fill: "#94a3b8", fontSize: 12 }} />
                <YAxis allowDecimals={false} tick={{ fill: "#94a3b8", fontSize: 12 }} />
                <Tooltip
                  contentStyle={{
                    background: "#141720",
                    border: "1px solid #252a38",
                    borderRadius: 8,
                    fontSize: 12,
                  }}
                />
                <Bar dataKey="count" fill="#3b82f6" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <div className="flex flex-col items-center justify-center py-12 text-center">
              <p className="text-sm text-muted-foreground">
                No AI usage activity recorded yet.
              </p>
              <Link
                href="/documents"
                className="mt-3 inline-flex items-center gap-1.5 text-xs text-primary hover:underline"
              >
                Upload your first document <ArrowRight className="w-3.5 h-3.5" />
              </Link>
            </div>
          )}
        </div>

        {/* System Status */}
        <div className="bg-card border border-border rounded-xl p-5 flex flex-col justify-between">
          <div>
            <h3 className="text-sm font-semibold text-foreground mb-4">
              System Status
            </h3>
            <div className="space-y-3">
              <StatusRow label="Next.js Frontend" ok={true} okText="Operational" />
              <StatusRow
                label="FastAPI Backend"
                ok={backendOk}
                okText="Connected"
                failText="Unreachable"
              />
              <StatusRow
                label="Supabase PostgreSQL"
                ok={dbReady}
                okText="Ready"
                failText="Unavailable"
              />
              <StatusRow
                label="Retrieval Hits"
                ok={metrics ? true : null}
                okText={
                  metrics ? `${metrics.usage.retrieval_hits} grounded` : "Checking"
                }
              />
            </div>
          </div>
          <p className="text-[11px] text-muted-foreground mt-4 pt-3 border-t border-border">
            Live probe against <code className="text-primary">/health</code> and{" "}
            <code className="text-primary">/api/health/ready</code>.
          </p>
        </div>
      </div>

      {/* Recent Activity */}
      <div className="bg-card border border-border rounded-xl p-5">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-sm font-semibold text-foreground flex items-center gap-2">
            <Activity className="w-4 h-4 text-primary" />
            Recent Activity
          </h3>
          <span className="text-xs text-muted-foreground">
            Latest audit events
          </span>
        </div>

        {metrics && metrics.recent_activity.length > 0 ? (
          <div className="divide-y divide-border">
            {metrics.recent_activity.map((ev) => (
              <div
                key={ev.id}
                className="py-3 flex items-center justify-between gap-4 text-sm"
              >
                <div className="min-w-0">
                  <span className="inline-block text-[11px] font-mono px-2 py-0.5 rounded bg-secondary text-primary mr-2">
                    {ev.event_type}
                  </span>
                  <span className="text-foreground">{ev.description}</span>
                </div>
                <span className="text-xs text-muted-foreground shrink-0">
                  {formatDate(ev.created_at)}
                </span>
              </div>
            ))}
          </div>
        ) : (
          <div className="flex flex-col items-center justify-center py-10 text-center">
            <div className="text-sm text-muted-foreground">
              No recent activity yet.
            </div>
            <div className="text-xs text-muted-foreground/70 mt-1 max-w-sm">
              Upload and index a document or submit an approval decision to see
              audit events here.
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

function StatCard({
  label,
  value,
  hint,
  color,
  icon: Icon,
  href,
}: {
  label: string;
  value: string;
  hint: string;
  color: string;
  icon: React.ComponentType<{ className?: string }>;
  href: string;
}) {
  return (
    <Link
      href={href}
      className="bg-card border border-border rounded-xl p-5 hover:border-primary/40 transition-colors block"
    >
      <div className="flex items-center justify-between">
        <div className={`text-2xl font-bold ${color}`}>{value}</div>
        <Icon className="w-4 h-4 text-muted-foreground" />
      </div>
      <div className="text-sm font-medium text-foreground mt-1.5">{label}</div>
      <div className="text-xs text-muted-foreground mt-0.5">{hint}</div>
    </Link>
  );
}

function StatusRow({
  label,
  ok,
  okText,
  failText = "Offline",
}: {
  label: string;
  ok: boolean | null;
  okText: string;
  failText?: string;
}) {
  const dotColor =
    ok === null
      ? "bg-muted-foreground"
      : ok
      ? "bg-emerald-400"
      : "bg-destructive";
  const textColor =
    ok === null
      ? "text-muted-foreground"
      : ok
      ? "text-emerald-400"
      : "text-destructive";
  const text = ok === null ? "Checking…" : ok ? okText : failText;

  return (
    <div className="flex items-center justify-between">
      <span className="text-sm text-muted-foreground">{label}</span>
      <span className={`flex items-center gap-1.5 text-xs font-medium ${textColor}`}>
        <span className={`w-1.5 h-1.5 rounded-full ${dotColor} inline-block`} />
        {text}
      </span>
    </div>
  );
}
