"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Loader2 } from "lucide-react";
import { supabase } from "@/lib/supabase";

export default function AuthCallbackPage() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const handleCallback = async () => {
      try {
        const { data, error: sessionErr } = await supabase.auth.getSession();
        if (sessionErr) throw sessionErr;
        if (data.session) {
          router.replace("/overview");
        } else {
          router.replace("/auth/login");
        }
      } catch (err: unknown) {
        setError(err instanceof Error ? err.message : "Authentication callback failed.");
      }
    };
    handleCallback();
  }, [router]);

  return (
    <div className="min-h-screen flex items-center justify-center bg-background">
      {error ? (
        <div className="bg-card border border-destructive/30 rounded-xl p-6 text-sm text-destructive max-w-sm text-center space-y-3">
          <p>{error}</p>
          <button
            onClick={() => router.replace("/auth/login")}
            className="text-xs px-3 py-1.5 bg-secondary text-foreground rounded-md"
          >
            Back to Sign In
          </button>
        </div>
      ) : (
        <div className="flex items-center gap-2.5 text-sm text-muted-foreground">
          <Loader2 className="w-4 h-4 animate-spin text-primary" />
          <span>Completing sign in…</span>
        </div>
      )}
    </div>
  );
}
