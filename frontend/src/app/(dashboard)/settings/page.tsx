"use client";

import { useState, useEffect } from "react";
import { LogOut, ShieldCheck } from "lucide-react";
import { useAuth } from "@/components/auth/AuthProvider";

export default function SettingsPage() {
  const { user, signOut } = useAuth();
  const [showCitationsExpanded, setShowCitationsExpanded] = useState(false);

  useEffect(() => {
    const saved = localStorage.getItem("atlas_citations_expanded");
    if (saved === "true") setShowCitationsExpanded(true);
  }, []);

  const toggleCitationsPref = () => {
    const next = !showCitationsExpanded;
    setShowCitationsExpanded(next);
    localStorage.setItem("atlas_citations_expanded", String(next));
  };

  const fullName =
    (user?.user_metadata?.full_name as string | undefined) || "Not set";

  return (
    <div className="space-y-6 animate-fade-in max-w-2xl">
      <div>
        <h2 className="text-xl font-semibold text-foreground">Settings</h2>
        <p className="text-sm text-muted-foreground mt-1">
          Account details, AI platform configuration, and preferences.
        </p>
      </div>

      {/* User Profile */}
      <Section title="User Profile & Account">
        <Field label="Full Name" value={fullName} />
        <Field label="Email" value={user?.email ?? "—"} />
        <Field label="User ID" value={user?.id ?? "—"} mono />
        <Field label="Auth Provider" value="Supabase Auth (JWT + RLS)" />
      </Section>

      {/* AI Configuration */}
      <Section title="AI Configuration">
        <Field label="LLM Provider" value="Google Gemini (Modular Provider)" />
        <Field label="Orchestration" value="LangGraph 9-Node State Machine" />
        <Field
          label="Guardrails"
          value="Input Validation, Secret Redaction & Citation Verification"
        />
      </Section>

      {/* Knowledge Base */}
      <Section title="Knowledge Base Configuration">
        <Field label="Vector Store" value="Supabase PostgreSQL + pgvector" />
        <Field label="Storage Bucket" value="atlas-documents (Private)" />
        <Field
          label="Supported Formats"
          value="PDF, DOCX, TXT, MD (up to 50 MB)"
        />
      </Section>

      {/* Preferences */}
      <Section title="Application Preferences">
        <div className="flex items-center justify-between gap-4">
          <div>
            <div className="text-sm text-foreground">
              Auto-expand source citations
            </div>
            <div className="text-xs text-muted-foreground">
              Stored locally in your browser preferences.
            </div>
          </div>
          <button
            type="button"
            onClick={toggleCitationsPref}
            className={`px-3 py-1.5 text-xs rounded-md font-medium transition-colors ${
              showCitationsExpanded
                ? "bg-primary text-primary-foreground"
                : "bg-secondary text-muted-foreground"
            }`}
          >
            {showCitationsExpanded ? "Enabled" : "Disabled"}
          </button>
        </div>
      </Section>

      <div className="flex items-center justify-between bg-card border border-border rounded-xl p-5">
        <div className="flex items-center gap-2.5 text-xs text-muted-foreground">
          <ShieldCheck className="w-4 h-4 text-primary shrink-0" />
          <span>
            Server-side credentials and service-role keys are never exposed in
            the browser.
          </span>
        </div>
        <button
          onClick={signOut}
          className="flex items-center gap-1.5 px-3.5 py-2 bg-destructive/10 hover:bg-destructive/20 text-destructive text-xs font-medium rounded-md transition-colors shrink-0 ml-4"
        >
          <LogOut className="w-3.5 h-3.5" />
          Sign out
        </button>
      </div>
    </div>
  );
}

function Section({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <div className="bg-card border border-border rounded-xl p-5 space-y-4">
      <h3 className="text-sm font-semibold text-foreground">{title}</h3>
      <div className="space-y-3">{children}</div>
    </div>
  );
}

function Field({
  label,
  value,
  mono = false,
}: {
  label: string;
  value: string;
  mono?: boolean;
}) {
  return (
    <div className="flex items-start justify-between gap-4">
      <span className="text-sm text-muted-foreground shrink-0">{label}</span>
      <span
        className={`text-sm text-foreground text-right break-all ${
          mono ? "font-mono text-xs" : ""
        }`}
      >
        {value}
      </span>
    </div>
  );
}
