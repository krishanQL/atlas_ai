"use client";

import { useState, useEffect } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Bell, Search, Menu, ChevronRight } from "lucide-react";
import { useAuth } from "@/components/auth/AuthProvider";
import { fetchApprovals } from "@/lib/api";

const PAGE_TITLES: Record<string, string> = {
  "/overview": "Overview",
  "/chat": "AI Chat",
  "/documents": "Documents",
  "/approvals": "Approvals",
  "/analytics": "Analytics",
  "/settings": "Settings",
};

export function TopNav({ onOpenMenu }: { onOpenMenu?: () => void }) {
  const pathname = usePathname();
  const router = useRouter();
  const { user, session } = useAuth();
  const [searchOpen, setSearchOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [pendingCount, setPendingCount] = useState<number>(0);

  const title = PAGE_TITLES[pathname] ?? "ATLAS";
  const initial = (user?.email ?? "U").charAt(0).toUpperCase();

  useEffect(() => {
    if (!session) return;
    fetchApprovals("pending")
      .then((res) => setPendingCount(res.total || 0))
      .catch(() => {});
  }, [session, pathname]);

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    const q = query.trim().toLowerCase();
    if (!q) return;
    if (q.includes("doc")) router.push("/documents");
    else if (q.includes("appr")) router.push("/approvals");
    else if (q.includes("ana") || q.includes("metric")) router.push("/analytics");
    else if (q.includes("set")) router.push("/settings");
    else router.push("/chat");
    setSearchOpen(false);
    setQuery("");
  };

  return (
    <header className="flex items-center justify-between px-4 lg:px-6 py-3 border-b border-border bg-card shrink-0">
      <div className="flex items-center gap-3">
        {onOpenMenu && (
          <button
            onClick={onOpenMenu}
            className="lg:hidden p-1.5 rounded-md hover:bg-secondary text-muted-foreground hover:text-foreground"
            aria-label="Open navigation"
          >
            <Menu className="w-4 h-4" />
          </button>
        )}
        <div>
          <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
            <span>ATLAS Enterprise AI</span>
            <ChevronRight className="w-3 h-3" />
            <span className="text-foreground/80">{title}</span>
          </div>
          <h1 className="text-base font-semibold text-foreground leading-tight mt-0.5">
            {title}
          </h1>
        </div>
      </div>

      <div className="flex items-center gap-2">
        {searchOpen ? (
          <form onSubmit={handleSearch} className="hidden sm:block">
            <input
              autoFocus
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onBlur={() => setSearchOpen(false)}
              placeholder="Jump to Documents, Chat, Approvals…"
              className="w-56 bg-background border border-border rounded-md px-2.5 py-1 text-xs text-foreground placeholder:text-muted-foreground outline-none focus:border-primary"
            />
          </form>
        ) : (
          <button
            onClick={() => setSearchOpen(true)}
            title="Quick navigation search"
            className="w-8 h-8 flex items-center justify-center rounded-md hover:bg-secondary transition-colors text-muted-foreground hover:text-foreground"
          >
            <Search className="w-4 h-4" />
          </button>
        )}

        <Link
          href="/approvals"
          title={
            pendingCount > 0
              ? `${pendingCount} pending approval(s)`
              : "No pending approvals"
          }
          className="w-8 h-8 flex items-center justify-center rounded-md hover:bg-secondary transition-colors text-muted-foreground hover:text-foreground relative"
        >
          <Bell className="w-4 h-4" />
          {pendingCount > 0 && (
            <span className="absolute -top-0.5 -right-0.5 min-w-[16px] h-4 px-1 rounded-full bg-amber-500 text-[10px] font-bold text-black flex items-center justify-center">
              {pendingCount}
            </span>
          )}
        </Link>

        <Link
          href="/settings"
          title={user?.email ?? "Settings"}
          className="w-7 h-7 rounded-full bg-primary/20 flex items-center justify-center text-primary text-xs font-semibold ml-1"
        >
          {initial}
        </Link>
      </div>
    </header>
  );
}
