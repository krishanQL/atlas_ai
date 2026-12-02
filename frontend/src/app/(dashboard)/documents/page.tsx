"use client";

import { useState, useCallback, useEffect } from "react";
import {
  Upload,
  FileText,
  Trash2,
  RefreshCw,
  Search,
  AlertCircle,
  CheckCircle,
  Clock,
  Loader2,
  Info,
} from "lucide-react";
import {
  fetchDocuments,
  uploadDocument,
  deleteDocument,
  retryIngest,
} from "@/lib/api";
import { cn, formatFileSize, formatDate } from "@/lib/utils";
import type { Document } from "@/types";

const MAX_BYTES = 50 * 1024 * 1024;
const ALLOWED_EXTS = [".pdf", ".docx", ".txt", ".md"];

const STATUS_CONFIG = {
  uploaded: { label: "Uploaded", icon: Clock, color: "text-blue-400" },
  processing: { label: "Processing", icon: Loader2, color: "text-amber-400" },
  indexed: { label: "Indexed", icon: CheckCircle, color: "text-emerald-400" },
  failed: { label: "Failed", icon: AlertCircle, color: "text-destructive" },
};

export default function DocumentsPage() {
  const [documents, setDocuments] = useState<Document[]>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<number>(0);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [error, setError] = useState<string | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [selectedDoc, setSelectedDoc] = useState<Document | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Document | null>(null);

  const loadDocuments = useCallback(async () => {
    setError(null);
    try {
      const res = await fetchDocuments();
      setDocuments(res.documents || []);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to load documents.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadDocuments();
  }, [loadDocuments]);

  // Auto-poll while any document is uploaded or processing
  useEffect(() => {
    const hasActive = documents.some(
      (d) => d.status === "uploaded" || d.status === "processing"
    );
    if (!hasActive) return;
    const timer = setInterval(() => {
      loadDocuments();
    }, 3000);
    return () => clearInterval(timer);
  }, [documents, loadDocuments]);

  const handleUpload = useCallback(
    async (file: File) => {
      const lower = file.name.toLowerCase();
      if (!ALLOWED_EXTS.some((ext) => lower.endsWith(ext))) {
        setError(`Unsupported file type. Allowed: ${ALLOWED_EXTS.join(", ")}`);
        return;
      }
      if (file.size === 0) {
        setError("Selected file is empty.");
        return;
      }
      if (file.size > MAX_BYTES) {
        setError("File exceeds the maximum 50 MB size limit.");
        return;
      }

      setUploading(true);
      setUploadProgress(0);
      setError(null);
      try {
        await uploadDocument(file, (pct) => setUploadProgress(pct));
        await loadDocuments();
      } catch (e: unknown) {
        setError(e instanceof Error ? e.message : "Upload failed.");
      } finally {
        setUploading(false);
        setUploadProgress(0);
      }
    },
    [loadDocuments]
  );

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(false);
    const file = e.dataTransfer.files[0];
    if (file) handleUpload(file);
  };

  const confirmDelete = async () => {
    if (!deleteTarget) return;
    const targetId = deleteTarget.id;
    setDeleteTarget(null);
    try {
      await deleteDocument(targetId);
      setDocuments((prev) => prev.filter((d) => d.id !== targetId));
      if (selectedDoc?.id === targetId) setSelectedDoc(null);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Delete failed.");
    }
  };

  const handleRetry = async (id: string) => {
    try {
      await retryIngest(id);
      await loadDocuments();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Retry failed.");
    }
  };

  const filtered = documents.filter((d) => {
    const matchesSearch = d.file_name
      .toLowerCase()
      .includes(search.toLowerCase());
    const matchesStatus =
      statusFilter === "all" || d.status === statusFilter;
    return matchesSearch && matchesStatus;
  });

  return (
    <div className="space-y-6 animate-fade-in">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold text-foreground">Documents</h2>
          <p className="text-sm text-muted-foreground mt-1">
            Upload, index, and manage your enterprise knowledge base.
          </p>
        </div>
        <button
          onClick={loadDocuments}
          className="flex items-center gap-1.5 text-xs px-3 py-1.5 bg-secondary hover:bg-border rounded-md text-foreground transition-colors"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Refresh
        </button>
      </div>

      {/* Upload zone */}
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={handleDrop}
        className={cn(
          "border-2 border-dashed rounded-xl p-8 text-center transition-colors",
          dragOver
            ? "border-primary bg-primary/5"
            : "border-border hover:border-primary/50"
        )}
      >
        <Upload className="w-8 h-8 text-muted-foreground mx-auto mb-3" />
        <p className="text-sm text-foreground font-medium">
          Drag & drop documents here
        </p>
        <p className="text-xs text-muted-foreground mt-1">
          PDF, DOCX, TXT, MD — up to 50 MB
        </p>
        <label className="mt-4 inline-flex items-center gap-2 px-4 py-2 bg-secondary hover:bg-border rounded-md text-sm text-foreground transition-colors cursor-pointer">
          {uploading ? (
            <Loader2 className="w-4 h-4 animate-spin text-primary" />
          ) : (
            <Upload className="w-4 h-4" />
          )}
          {uploading ? `Uploading ${uploadProgress}%…` : "Choose File"}
          <input
            type="file"
            accept=".pdf,.docx,.txt,.md"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) handleUpload(f);
              e.target.value = "";
            }}
            disabled={uploading}
          />
        </label>

        {uploading && (
          <div className="max-w-xs mx-auto mt-3 h-1.5 bg-secondary rounded-full overflow-hidden">
            <div
              className="h-full bg-primary transition-all duration-150"
              style={{ width: `${uploadProgress}%` }}
            />
          </div>
        )}
      </div>

      {error && (
        <div className="text-xs text-destructive bg-destructive/10 border border-destructive/20 rounded-lg px-4 py-3">
          {error}
        </div>
      )}

      {/* Search + Status Filter */}
      <div className="flex flex-col sm:flex-row gap-3">
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search documents by file name…"
            className="w-full bg-card border border-border rounded-lg pl-9 pr-3 py-2 text-sm text-foreground placeholder:text-muted-foreground outline-none focus:border-primary transition-colors"
          />
        </div>
        <div className="flex gap-1.5">
          {["all", "indexed", "processing", "failed"].map((st) => (
            <button
              key={st}
              onClick={() => setStatusFilter(st)}
              className={cn(
                "px-3 py-1.5 text-xs rounded-md capitalize transition-colors",
                statusFilter === st
                  ? "bg-primary text-primary-foreground"
                  : "bg-secondary text-muted-foreground hover:text-foreground"
              )}
            >
              {st}
            </button>
          ))}
        </div>
      </div>

      {/* Document list */}
      {loading ? (
        <div className="text-center py-16 text-muted-foreground text-sm">
          Loading documents…
        </div>
      ) : filtered.length === 0 ? (
        <div className="text-center py-16 bg-card border border-border rounded-xl">
          <FileText className="w-10 h-10 text-muted-foreground/40 mx-auto mb-3" />
          <p className="text-sm text-muted-foreground">
            {search || statusFilter !== "all"
              ? "No documents match your filters."
              : "No documents uploaded yet. Upload your first document above."}
          </p>
        </div>
      ) : (
        <div className="space-y-2">
          {filtered.map((doc) => {
            const cfg = STATUS_CONFIG[doc.status];
            const Icon = cfg.icon;
            return (
              <div
                key={doc.id}
                className="flex flex-col sm:flex-row sm:items-center gap-3 bg-card border border-border rounded-xl px-5 py-4 hover:border-primary/30 transition-colors"
              >
                <div className="flex items-start gap-3 flex-1 min-w-0">
                  <FileText className="w-5 h-5 text-muted-foreground shrink-0 mt-0.5" />
                  <div className="flex-1 min-w-0">
                    <div className="text-sm font-medium text-foreground truncate">
                      {doc.file_name}
                    </div>
                    <div className="text-xs text-muted-foreground mt-0.5 flex flex-wrap gap-x-3 gap-y-0.5">
                      <span>{formatFileSize(doc.file_size)}</span>
                      <span>{formatDate(doc.created_at)}</span>
                      <span>{doc.total_chunks} chunks</span>
                    </div>
                    {doc.error_message && (
                      <div className="text-xs text-destructive mt-1">
                        {doc.error_message}
                      </div>
                    )}
                  </div>
                </div>

                <div className="flex items-center justify-between sm:justify-end gap-3">
                  <div
                    className={cn(
                      "flex items-center gap-1.5 text-xs font-medium",
                      cfg.color
                    )}
                  >
                    <Icon
                      className={cn(
                        "w-3.5 h-3.5",
                        doc.status === "processing" && "animate-spin"
                      )}
                    />
                    {cfg.label}
                  </div>
                  <div className="flex gap-1">
                    <button
                      onClick={() => setSelectedDoc(doc)}
                      title="Processing details"
                      className="w-7 h-7 flex items-center justify-center rounded hover:bg-secondary text-muted-foreground hover:text-foreground transition-colors"
                    >
                      <Info className="w-3.5 h-3.5" />
                    </button>
                    {doc.status === "failed" && (
                      <button
                        onClick={() => handleRetry(doc.id)}
                        title="Retry ingestion"
                        className="w-7 h-7 flex items-center justify-center rounded hover:bg-secondary text-muted-foreground hover:text-foreground transition-colors"
                      >
                        <RefreshCw className="w-3.5 h-3.5" />
                      </button>
                    )}
                    <button
                      onClick={() => setDeleteTarget(doc)}
                      title="Delete document"
                      className="w-7 h-7 flex items-center justify-center rounded hover:bg-destructive/10 text-muted-foreground hover:text-destructive transition-colors"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Details modal */}
      {selectedDoc && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="bg-card border border-border rounded-xl max-w-md w-full p-5 space-y-4">
            <h3 className="text-sm font-semibold text-foreground">
              Document Processing Details
            </h3>
            <div className="space-y-2 text-xs">
              <DetailRow label="File Name" value={selectedDoc.file_name} />
              <DetailRow label="Document ID" value={selectedDoc.id} mono />
              <DetailRow label="Status" value={selectedDoc.status} />
              <DetailRow label="MIME Type" value={selectedDoc.file_type} />
              <DetailRow
                label="Size"
                value={formatFileSize(selectedDoc.file_size)}
              />
              <DetailRow
                label="Indexed Chunks"
                value={String(selectedDoc.total_chunks)}
              />
              {selectedDoc.content_hash && (
                <DetailRow
                  label="SHA-256"
                  value={selectedDoc.content_hash.slice(0, 20) + "…"}
                  mono
                />
              )}
              <DetailRow
                label="Uploaded"
                value={formatDate(selectedDoc.created_at)}
              />
              <DetailRow
                label="Updated"
                value={formatDate(selectedDoc.updated_at)}
              />
            </div>
            <div className="flex justify-end">
              <button
                onClick={() => setSelectedDoc(null)}
                className="px-3 py-1.5 bg-secondary text-foreground text-xs rounded-md"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Delete confirmation modal */}
      {deleteTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="bg-card border border-border rounded-xl max-w-sm w-full p-5 space-y-4">
            <h3 className="text-sm font-semibold text-foreground">
              Delete Document?
            </h3>
            <p className="text-xs text-muted-foreground">
              This will permanently remove{" "}
              <strong className="text-foreground">
                {deleteTarget.file_name}
              </strong>{" "}
              and all {deleteTarget.total_chunks} indexed vector chunks.
            </p>
            <div className="flex justify-end gap-2">
              <button
                onClick={() => setDeleteTarget(null)}
                className="px-3 py-1.5 bg-secondary text-foreground text-xs rounded-md"
              >
                Cancel
              </button>
              <button
                onClick={confirmDelete}
                className="px-3 py-1.5 bg-destructive text-destructive-foreground text-xs font-medium rounded-md"
              >
                Delete Permanently
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function DetailRow({
  label,
  value,
  mono = false,
}: {
  label: string;
  value: string;
  mono?: boolean;
}) {
  return (
    <div className="flex justify-between gap-4 py-1 border-b border-border/50">
      <span className="text-muted-foreground">{label}</span>
      <span
        className={cn(
          "text-foreground text-right break-all",
          mono && "font-mono text-[11px]"
        )}
      >
        {value}
      </span>
    </div>
  );
}
