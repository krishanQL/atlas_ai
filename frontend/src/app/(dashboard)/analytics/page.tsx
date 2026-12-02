"use client";

import { useState, useCallback, useEffect } from "react";
import { RefreshCw } from "lucide-react";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  PieChart,
  Pie,
  Cell,
} from "recharts";
import { fetchMetrics } from "@/lib/api";
import type { Metrics } from "@/types";

const COLORS = ["#10b981", "#ef4444", "#3b82f6"];

export default function AnalyticsPage() {
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchMetrics();
      setMetrics(data);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to load analytics.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const docData = metrics
    ? [
        { name: "Indexed", value: metrics.documents.indexed },
        { name: "Failed", value: metrics.documents.failed },
        {
          name: "Pending",
          value: Math.max(
            0,
            metrics.documents.total -
              metrics.documents.indexed -
              metrics.documents.failed
          ),
        },
      ].filter((d) => d.value > 0)
    : [];

  const retrievalData = metrics
    ? [
        { name: "AI Requests", value: metrics.usage.ai_requests },
        { name: "Retrieval Hits", value: metrics.usage.retrieval_hits },
        { name: "Conversations", value: metrics.conversations.total },
      ]
    : [];

  const feedbackData = metrics
    ? [
        { name: "Helpful", value: metrics.feedback.thumbs_up },
        { name: "Not helpful", value: metrics.feedback.thumbs_down },
      ]
    : [];

  return (
    <div className="space-y-6 animate-fade-in">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold text-foreground">Analytics</h2>
          <p className="text-sm text-muted-foreground mt-1">
            Live workspace metrics, retrieval activity, and explicit telemetry
            availability.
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

      {error && (
        <div className="text-xs text-destructive bg-destructive/10 border border-destructive/20 rounded-lg px-4 py-3">
          {error}
        </div>
      )}

      {loading && !metrics ? (
        <div className="text-center py-20 text-muted-foreground text-sm">
          Loading analytics…
        </div>
      ) : metrics ? (
        <>
          {/* KPI cards */}
          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
            <MetricCard
              label="Total Conversations"
              value={String(metrics.conversations.total)}
              sub={`${metrics.conversations.total_messages} messages`}
              color="text-primary"
            />
            <MetricCard
              label="AI Requests"
              value={String(metrics.usage.ai_requests)}
              sub={`${metrics.usage.retrieval_hits} grounded retrievals`}
              color="text-violet-400"
            />
            <MetricCard
              label="Token Usage"
              value={
                metrics.usage.total_tokens !== null
                  ? metrics.usage.total_tokens.toLocaleString()
                  : "Unavailable"
              }
              sub={
                metrics.usage.total_tokens !== null
                  ? "Summed from Gemini metadata"
                  : "No provider token metadata recorded yet"
              }
              color="text-emerald-400"
            />
            <MetricCard
              label="Response Latency & Errors"
              value={
                metrics.usage.average_latency_ms !== null
                  ? `${metrics.usage.average_latency_ms} ms`
                  : "Unavailable"
              }
              sub={
                metrics.usage.error_rate !== null
                  ? `Error rate: ${(metrics.usage.error_rate * 100).toFixed(1)}%`
                  : "Error rate: Unavailable (no requests yet)"
              }
              color="text-amber-400"
            />
          </div>

          {/* Charts */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
            <div className="bg-card border border-border rounded-xl p-5">
              <h3 className="text-sm font-semibold text-foreground mb-4">
                Document Ingestion
              </h3>
              {docData.length > 0 ? (
                <ResponsiveContainer width="100%" height={220}>
                  <PieChart>
                    <Pie
                      data={docData}
                      dataKey="value"
                      nameKey="name"
                      cx="50%"
                      cy="50%"
                      outerRadius={72}
                      label={({ name, value }) => `${name}: ${value}`}
                    >
                      {docData.map((_, i) => (
                        <Cell key={i} fill={COLORS[i % COLORS.length]} />
                      ))}
                    </Pie>
                    <Tooltip
                      contentStyle={{
                        background: "#141720",
                        border: "1px solid #252a38",
                        borderRadius: 8,
                        fontSize: 12,
                      }}
                    />
                  </PieChart>
                </ResponsiveContainer>
              ) : (
                <div className="h-[220px] flex items-center justify-center text-xs text-muted-foreground">
                  No documents uploaded yet.
                </div>
              )}
            </div>

            <div className="bg-card border border-border rounded-xl p-5">
              <h3 className="text-sm font-semibold text-foreground mb-4">
                Retrieval Activity
              </h3>
              <ResponsiveContainer width="100%" height={220}>
                <BarChart data={retrievalData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#252a38" />
                  <XAxis dataKey="name" tick={{ fill: "#94a3b8", fontSize: 11 }} />
                  <YAxis allowDecimals={false} tick={{ fill: "#94a3b8", fontSize: 11 }} />
                  <Tooltip
                    contentStyle={{
                      background: "#141720",
                      border: "1px solid #252a38",
                      borderRadius: 8,
                      fontSize: 12,
                    }}
                  />
                  <Bar dataKey="value" fill="#8b5cf6" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>

            <div className="bg-card border border-border rounded-xl p-5">
              <h3 className="text-sm font-semibold text-foreground mb-4">
                Feedback Statistics
              </h3>
              <ResponsiveContainer width="100%" height={220}>
                <BarChart data={feedbackData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#252a38" />
                  <XAxis dataKey="name" tick={{ fill: "#94a3b8", fontSize: 11 }} />
                  <YAxis allowDecimals={false} tick={{ fill: "#94a3b8", fontSize: 11 }} />
                  <Tooltip
                    contentStyle={{
                      background: "#141720",
                      border: "1px solid #252a38",
                      borderRadius: 8,
                      fontSize: 12,
                    }}
                  />
                  <Bar dataKey="value" fill="#3b82f6" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        </>
      ) : null}
    </div>
  );
}

function MetricCard({
  label,
  value,
  sub,
  color,
}: {
  label: string;
  value: string;
  sub: string;
  color: string;
}) {
  return (
    <div className="bg-card border border-border rounded-xl p-5">
      <div className={`text-2xl font-bold ${color}`}>{value}</div>
      <div className="text-sm font-medium text-foreground mt-1">{label}</div>
      <div className="text-xs text-muted-foreground mt-0.5">{sub}</div>
    </div>
  );
}
