"use client";

import { useState, useRef, useCallback, useEffect } from "react";
import Link from "next/link";
import {
  Send,
  Plus,
  ThumbsUp,
  ThumbsDown,
  Copy,
  Check,
  RotateCcw,
  FileText,
  Paperclip,
  Trash2,
  MessageSquare,
  ShieldAlert,
  ChevronDown,
  ChevronUp,
  Loader2,
} from "lucide-react";
import ReactMarkdown from "react-markdown";
import {
  deleteConversation,
  fetchChatHistory,
  fetchConversations,
  fetchDocuments,
  sendChatMessage,
  submitFeedback,
  uploadDocument,
} from "@/lib/api";
import { cn, formatDate, truncate } from "@/lib/utils";
import type {
  ChatMessage,
  ConversationSummary,
  Document,
  SourceCitation,
} from "@/types";

export default function ChatPage() {
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [documents, setDocuments] = useState<Document[]>([]);
  const [selectedDocIds, setSelectedDocIds] = useState<string[]>([]);
  const [docPickerOpen, setDocPickerOpen] = useState(false);

  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [uploadingAttachment, setUploadingAttachment] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const messagesEndRef = useRef<HTMLDivElement>(null);

  const refreshSidebarData = useCallback(async () => {
    try {
      const [convList, docList] = await Promise.all([
        fetchConversations(),
        fetchDocuments(),
      ]);
      setConversations(convList);
      setDocuments(docList.documents.filter((d) => d.status === "indexed"));
    } catch {
      // Non-fatal sidebar load failure
    }
  }, []);

  useEffect(() => {
    refreshSidebarData();
  }, [refreshSidebarData]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  const startNew = useCallback(() => {
    setConversationId(null);
    setMessages([]);
    setInput("");
    setError(null);
  }, []);

  const loadConversation = useCallback(async (cid: string) => {
    setError(null);
    setConversationId(cid);
    try {
      const history = await fetchChatHistory(cid);
      setMessages(history);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load conversation.");
    }
  }, []);

  const handleDeleteConversation = async (cid: string, e: React.MouseEvent) => {
    e.stopPropagation();
    if (!confirm("Delete this conversation permanently?")) return;
    try {
      await deleteConversation(cid);
      setConversations((prev) => prev.filter((c) => c.conversation_id !== cid));
      if (conversationId === cid) startNew();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to delete conversation.");
    }
  };

  const executeQuery = useCallback(
    async (questionText: string) => {
      const q = questionText.trim();
      if (!q || loading) return;
      setError(null);

      const userMsg: ChatMessage = {
        id: crypto.randomUUID(),
        role: "user",
        content: q,
        created_at: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, userMsg]);
      setLoading(true);

      try {
        const res = await sendChatMessage({
          question: q,
          conversation_id: conversationId ?? undefined,
          document_ids: selectedDocIds.length > 0 ? selectedDocIds : undefined,
        });
        if (!conversationId) setConversationId(res.conversation_id);

        const assistantMsg: ChatMessage = {
          id: res.message_id ?? crypto.randomUUID(),
          role: "assistant",
          content: res.answer,
          sources: res.sources,
          grounded: res.grounded,
          requires_approval: res.requires_approval,
          approval_id: res.approval_id,
          created_at: new Date().toISOString(),
        };
        setMessages((prev) => [...prev, assistantMsg]);
        refreshSidebarData();
      } catch (err: unknown) {
        setError(err instanceof Error ? err.message : "Something went wrong.");
      } finally {
        setLoading(false);
      }
    },
    [loading, conversationId, selectedDocIds, refreshSidebarData]
  );

  const handleSend = useCallback(() => {
    const q = input.trim();
    if (!q || loading) return;
    setInput("");
    executeQuery(q);
  }, [input, loading, executeQuery]);

  const handleRegenerate = useCallback(() => {
    const lastUser = [...messages].reverse().find((m) => m.role === "user");
    if (lastUser) executeQuery(lastUser.content);
  }, [messages, executeQuery]);

  const handleAttachment = async (file: File) => {
    setUploadingAttachment(true);
    setError(null);
    try {
      const uploaded = await uploadDocument(file);
      // Poll until background indexing completes so queries work immediately
      for (let attempt = 0; attempt < 20; attempt++) {
        const docList = await fetchDocuments();
        const indexed = docList.documents.filter((d) => d.status === "indexed");
        setDocuments(indexed);
        const match = docList.documents.find((d) => d.id === uploaded.document_id);
        if (match?.status === "indexed") {
          setSelectedDocIds((prev) =>
            prev.includes(uploaded.document_id) ? prev : [...prev, uploaded.document_id]
          );
          return;
        }
        if (match?.status === "failed") {
          throw new Error(match.error_message || "Document indexing failed.");
        }
        await new Promise((r) => setTimeout(r, 1500));
      }
      await refreshSidebarData();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Attachment upload failed.");
    } finally {
      setUploadingAttachment(false);
    }
  };

  const toggleDocSelection = (docId: string) => {
    setSelectedDocIds((prev) =>
      prev.includes(docId) ? prev.filter((id) => id !== docId) : [...prev, docId]
    );
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  return (
    <div className="flex h-full max-h-[calc(100vh-7rem)] gap-4 animate-fade-in">
      {/* Conversation History Panel */}
      <aside className="hidden md:flex flex-col w-64 bg-card border border-border rounded-xl overflow-hidden shrink-0">
        <div className="p-3 border-b border-border flex items-center justify-between">
          <span className="text-xs font-semibold text-foreground">
            Conversations
          </span>
          <button
            onClick={startNew}
            className="flex items-center gap-1 text-[11px] px-2 py-1 bg-primary text-primary-foreground rounded hover:bg-primary/90 transition-colors"
          >
            <Plus className="w-3 h-3" />
            New
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-2 space-y-1">
          {conversations.length === 0 ? (
            <div className="text-center py-8 px-3 text-xs text-muted-foreground">
              No saved conversations yet.
            </div>
          ) : (
            conversations.map((conv) => (
              <div
                key={conv.conversation_id}
                onClick={() => loadConversation(conv.conversation_id)}
                className={cn(
                  "group flex items-start justify-between gap-2 px-2.5 py-2 rounded-lg cursor-pointer transition-colors text-xs",
                  conversationId === conv.conversation_id
                    ? "bg-primary/10 text-primary border border-primary/20"
                    : "text-muted-foreground hover:bg-secondary hover:text-foreground"
                )}
              >
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1.5">
                    <MessageSquare className="w-3 h-3 shrink-0" />
                    <span className="truncate font-medium">
                      {truncate(conv.last_message || "Conversation", 28)}
                    </span>
                  </div>
                  <div className="text-[10px] opacity-70 mt-0.5">
                    {conv.message_count} msgs · {formatDate(conv.updated_at)}
                  </div>
                </div>
                <button
                  onClick={(e) => handleDeleteConversation(conv.conversation_id, e)}
                  title="Delete conversation"
                  className="opacity-0 group-hover:opacity-100 p-1 rounded hover:bg-destructive/15 hover:text-destructive transition-opacity"
                >
                  <Trash2 className="w-3 h-3" />
                </button>
              </div>
            ))
          )}
        </div>
      </aside>

      {/* Main Chat Area */}
      <div className="flex flex-col flex-1 min-w-0">
        {/* Top bar */}
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <div>
            <h2 className="text-lg font-semibold text-foreground">AI Chat</h2>
            <p className="text-xs text-muted-foreground">
              {conversationId
                ? `Conversation: ${conversationId.slice(0, 8)}…`
                : "New conversation"}
              {selectedDocIds.length > 0 &&
                ` · Scoped to ${selectedDocIds.length} document(s)`}
            </p>
          </div>

          <div className="flex items-center gap-2 relative">
            <button
              onClick={() => {
                setDocPickerOpen((o) => {
                  if (!o) refreshSidebarData();
                  return !o;
                });
              }}
              className={cn(
                "flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-md border transition-colors",
                selectedDocIds.length > 0
                  ? "bg-primary/10 border-primary/30 text-primary"
                  : "bg-secondary border-border text-muted-foreground hover:text-foreground"
              )}
            >
              <FileText className="w-3.5 h-3.5" />
              {selectedDocIds.length > 0
                ? `${selectedDocIds.length} Docs Selected`
                : "All Indexed Docs"}
            </button>

            {docPickerOpen && (
              <div className="absolute right-0 top-9 z-20 w-72 bg-card border border-border rounded-xl shadow-xl p-3 space-y-2">
                <div className="flex items-center justify-between text-xs font-medium text-foreground">
                  <span>Filter Document Context</span>
                  {selectedDocIds.length > 0 && (
                    <button
                      onClick={() => setSelectedDocIds([])}
                      className="text-[11px] text-primary hover:underline"
                    >
                      Clear
                    </button>
                  )}
                </div>
                {documents.length === 0 ? (
                  <p className="text-xs text-muted-foreground py-2">
                    No indexed documents available yet.
                  </p>
                ) : (
                  <div className="max-h-48 overflow-y-auto space-y-1">
                    {documents.map((doc) => (
                      <label
                        key={doc.id}
                        className="flex items-center gap-2 text-xs text-foreground py-1 px-1.5 rounded hover:bg-secondary cursor-pointer"
                      >
                        <input
                          type="checkbox"
                          checked={selectedDocIds.includes(doc.id)}
                          onChange={() => toggleDocSelection(doc.id)}
                          className="accent-primary"
                        />
                        <span className="truncate">{doc.file_name}</span>
                      </label>
                    ))}
                  </div>
                )}
              </div>
            )}

            <button
              onClick={startNew}
              className="md:hidden flex items-center gap-1 text-xs px-2.5 py-1.5 bg-secondary rounded-md text-foreground"
            >
              <Plus className="w-3.5 h-3.5" />
              New
            </button>
          </div>
        </div>

        {/* Messages */}
        <div className="flex-1 overflow-y-auto space-y-4 pr-1">
          {messages.length === 0 && !loading && (
            <div className="flex flex-col items-center justify-center h-full text-center py-12">
              <div className="w-12 h-12 rounded-full bg-primary/10 flex items-center justify-center mb-3">
                <Send className="w-5 h-5 text-primary" />
              </div>
              <p className="text-sm font-medium text-foreground">
                Ask grounded questions across your enterprise documents
              </p>
              <p className="text-xs text-muted-foreground mt-1 max-w-sm">
                Responses cite matching source chunks and pages. Consequential
                actions are routed for human approval.
              </p>
            </div>
          )}

          {messages.map((msg, idx) => (
            <MessageBubble
              key={msg.id}
              message={msg}
              isLatestAssistant={
                msg.role === "assistant" && idx === messages.length - 1
              }
              onRegenerate={handleRegenerate}
            />
          ))}

          {loading && (
            <div className="flex gap-3">
              <div className="w-7 h-7 rounded-full bg-primary/20 flex items-center justify-center text-primary text-xs font-bold shrink-0">
                A
              </div>
              <div className="bg-card border border-border rounded-xl px-4 py-3 flex items-center gap-2 text-xs text-muted-foreground">
                <Loader2 className="w-3.5 h-3.5 animate-spin text-primary" />
                <span>Retrieving context & generating grounded response…</span>
              </div>
            </div>
          )}

          {error && (
            <div className="text-xs text-destructive bg-destructive/10 border border-destructive/20 rounded-lg px-4 py-3">
              {error}
            </div>
          )}
          <div ref={messagesEndRef} />
        </div>

        {/* Input */}
        <div className="mt-3 bg-card border border-border rounded-xl p-3">
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Ask a question about your documents… (Enter to send, Shift+Enter for newline)"
            rows={2}
            className="w-full bg-transparent text-sm text-foreground placeholder:text-muted-foreground resize-none outline-none leading-relaxed"
          />
          <div className="flex items-center justify-between mt-2 pt-2 border-t border-border/60">
            <label className="flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground cursor-pointer transition-colors">
              {uploadingAttachment ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin text-primary" />
              ) : (
                <Paperclip className="w-3.5 h-3.5" />
              )}
              <span>
                {uploadingAttachment ? "Uploading…" : "Attach document"}
              </span>
              <input
                type="file"
                accept=".pdf,.docx,.txt,.md"
                className="hidden"
                disabled={uploadingAttachment}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) handleAttachment(f);
                  e.target.value = "";
                }}
              />
            </label>

            <button
              onClick={handleSend}
              disabled={!input.trim() || loading}
              className="flex items-center gap-1.5 px-3.5 py-1.5 bg-primary text-primary-foreground text-xs font-medium rounded-md hover:bg-primary/90 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
            >
              <Send className="w-3.5 h-3.5" />
              Send
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

function MessageBubble({
  message,
  isLatestAssistant,
  onRegenerate,
}: {
  message: ChatMessage;
  isLatestAssistant: boolean;
  onRegenerate: () => void;
}) {
  const isUser = message.role === "user";
  const [copied, setCopied] = useState(false);
  const [rating, setRating] = useState<"up" | "down" | null>(null);

  const copyToClipboard = () => {
    navigator.clipboard.writeText(message.content);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  const handleFeedback = async (value: "up" | "down") => {
    setRating(value);
    try {
      await submitFeedback({ message_id: message.id, rating: value });
    } catch {
      // ignore non-critical feedback network failure
    }
  };

  return (
    <div className={cn("flex gap-3", isUser && "flex-row-reverse")}>
      <div
        className={cn(
          "w-7 h-7 rounded-full flex items-center justify-center text-xs font-bold shrink-0",
          isUser
            ? "bg-secondary text-muted-foreground"
            : "bg-primary/20 text-primary"
        )}
      >
        {isUser ? "U" : "A"}
      </div>

      <div
        className={cn(
          "max-w-[85%] space-y-2",
          isUser && "items-end flex flex-col"
        )}
      >
        <div
          className={cn(
            "rounded-xl px-4 py-3 text-sm",
            isUser
              ? "bg-primary/10 text-foreground border border-primary/20"
              : "bg-card border border-border text-foreground"
          )}
        >
          {isUser ? (
            <p className="whitespace-pre-wrap">{message.content}</p>
          ) : (
            <div className="prose prose-invert prose-sm max-w-none">
              <ReactMarkdown>{message.content}</ReactMarkdown>
            </div>
          )}
        </div>

        {/* Approval required notice */}
        {!isUser && message.requires_approval && (
          <div className="flex items-center justify-between gap-3 bg-amber-500/10 border border-amber-500/30 rounded-lg px-3 py-2 text-xs text-amber-300">
            <span className="flex items-center gap-1.5">
              <ShieldAlert className="w-3.5 h-3.5 shrink-0" />
              Human approval required before execution.
            </span>
            <Link
              href="/approvals"
              className="font-medium underline hover:text-amber-200 shrink-0"
            >
              Review in Approvals
            </Link>
          </div>
        )}

        {/* Sources */}
        {message.sources && message.sources.length > 0 && (
          <div className="space-y-1.5">
            {message.sources.map((src) => (
              <SourceTag key={`${src.document_id}-${src.index}`} source={src} />
            ))}
          </div>
        )}

        {/* Actions (assistant only) */}
        {!isUser && (
          <div className="flex items-center gap-1">
            <ActionBtn onClick={copyToClipboard} title="Copy response">
              {copied ? (
                <Check className="w-3 h-3 text-emerald-400" />
              ) : (
                <Copy className="w-3 h-3" />
              )}
            </ActionBtn>
            {isLatestAssistant && (
              <ActionBtn onClick={onRegenerate} title="Regenerate response">
                <RotateCcw className="w-3 h-3" />
              </ActionBtn>
            )}
            <ActionBtn
              onClick={() => handleFeedback("up")}
              title="Helpful"
              active={rating === "up"}
            >
              <ThumbsUp className="w-3 h-3" />
            </ActionBtn>
            <ActionBtn
              onClick={() => handleFeedback("down")}
              title="Not helpful"
              active={rating === "down"}
            >
              <ThumbsDown className="w-3 h-3" />
            </ActionBtn>
          </div>
        )}
      </div>
    </div>
  );
}

function SourceTag({ source }: { source: SourceCitation }) {
  const [expanded, setExpanded] = useState(false);

  return (
    <div className="bg-secondary/50 border border-border rounded-md px-2.5 py-1.5 text-xs text-muted-foreground">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="w-full flex items-center justify-between gap-2 text-left"
      >
        <div className="flex items-center gap-1.5 min-w-0">
          <FileText className="w-3 h-3 shrink-0 text-primary/70" />
          <span className="font-medium text-foreground/90">
            [Source {source.index}]
          </span>
          <span className="truncate">{source.file_name}</span>
          {source.page != null && <span>· p.{source.page}</span>}
          {source.chunk_index != null && <span>· chunk {source.chunk_index}</span>}
          <span className="text-primary/80 shrink-0">
            · {Math.round(source.similarity * 100)}%
          </span>
        </div>
        {expanded ? (
          <ChevronUp className="w-3 h-3 shrink-0" />
        ) : (
          <ChevronDown className="w-3 h-3 shrink-0" />
        )}
      </button>
      {expanded && source.excerpt && (
        <p className="mt-1.5 pt-1.5 border-t border-border/60 text-[11px] text-muted-foreground leading-relaxed">
          “{source.excerpt}…”
        </p>
      )}
    </div>
  );
}

function ActionBtn({
  onClick,
  title,
  active = false,
  children,
}: {
  onClick: () => void;
  title: string;
  active?: boolean;
  children: React.ReactNode;
}) {
  return (
    <button
      onClick={onClick}
      title={title}
      className={cn(
        "w-6 h-6 flex items-center justify-center rounded transition-colors",
        active
          ? "bg-primary/15 text-primary"
          : "hover:bg-secondary text-muted-foreground hover:text-foreground"
      )}
    >
      {children}
    </button>
  );
}
