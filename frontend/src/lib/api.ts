import type {
  Approval,
  ChatMessage,
  ChatResponse,
  ConversationSummary,
  Document,
  Metrics,
} from "@/types";

const API_BASE = (
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"
).replace(/\/+$/, "");

async function getAuthToken(): Promise<string | null> {
  const { supabase } = await import("@/lib/supabase");
  const { data } = await supabase.auth.getSession();
  return data.session?.access_token ?? null;
}

async function apiFetch<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const token = await getAuthToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string>),
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }

  const res = await fetch(`${API_BASE}${path}`, { ...options, headers });
  if (!res.ok) {
    const error = await res.json().catch(() => ({ error: res.statusText }));
    throw new Error(error.error || error.detail || `API error ${res.status}`);
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return res.json();
}

// ---- Health ----
export async function fetchHealth(): Promise<{ status: string; app: string; version: string }> {
  const res = await fetch(`${API_BASE}/health`);
  if (!res.ok) throw new Error(`Backend unreachable (${res.status})`);
  return res.json();
}

export async function fetchReadiness(): Promise<{ status: string; database: string }> {
  const res = await fetch(`${API_BASE}/api/health/ready`);
  if (!res.ok) throw new Error(`Database not ready (${res.status})`);
  return res.json();
}

// ---- Chat ----
export async function sendChatMessage(payload: {
  question: string;
  conversation_id?: string;
  document_ids?: string[];
}): Promise<ChatResponse> {
  return apiFetch<ChatResponse>("/api/chat", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function fetchConversations(): Promise<ConversationSummary[]> {
  return apiFetch<ConversationSummary[]>("/api/chat/conversations");
}

export async function fetchChatHistory(conversationId: string): Promise<ChatMessage[]> {
  return apiFetch<ChatMessage[]>(`/api/chat/history?conversation_id=${conversationId}`);
}

export async function deleteConversation(conversationId: string): Promise<void> {
  return apiFetch<void>(`/api/chat/conversations/${conversationId}`, {
    method: "DELETE",
  });
}

// ---- Documents ----
export async function fetchDocuments(): Promise<{ documents: Document[]; total: number }> {
  return apiFetch<{ documents: Document[]; total: number }>("/api/documents");
}

export async function uploadDocument(
  file: File,
  onProgress?: (percent: number) => void
): Promise<{ document_id: string; file_name: string; status: string }> {
  const token = await getAuthToken();
  const formData = new FormData();
  formData.append("file", file);

  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}/api/documents/upload`);
    if (token) {
      xhr.setRequestHeader("Authorization", `Bearer ${token}`);
    }

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onProgress) {
        onProgress(Math.round((event.loaded / event.total) * 100));
      }
    };

    xhr.onload = () => {
      try {
        const body = xhr.responseText ? JSON.parse(xhr.responseText) : {};
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve(body);
        } else {
          reject(new Error(body.error || body.detail || `Upload failed (${xhr.status})`));
        }
      } catch {
        reject(new Error(`Upload failed (${xhr.status})`));
      }
    };

    xhr.onerror = () => reject(new Error("Network error while uploading file."));
    xhr.send(formData);
  });
}

export async function deleteDocument(documentId: string): Promise<void> {
  return apiFetch<void>(`/api/documents/${documentId}`, { method: "DELETE" });
}

export async function retryIngest(documentId: string, force = false): Promise<{ message: string; document_id: string }> {
  const qs = force ? "?force=true" : "";
  return apiFetch(`/api/documents/${documentId}/ingest${qs}`, { method: "POST" });
}

// ---- Approvals ----
export async function fetchApprovals(status?: string): Promise<{ approvals: Approval[]; total: number }> {
  const qs = status ? `?status=${status}` : "";
  return apiFetch<{ approvals: Approval[]; total: number }>(`/api/approvals${qs}`);
}

export async function decideApproval(
  approvalId: string,
  decision: "approved" | "rejected",
  comment?: string
): Promise<Approval> {
  return apiFetch<Approval>(`/api/approvals/${approvalId}/decision`, {
    method: "POST",
    body: JSON.stringify({ decision, comment }),
  });
}

// ---- Feedback ----
export async function submitFeedback(payload: {
  message_id: string;
  rating: "up" | "down";
  comment?: string;
}) {
  return apiFetch("/api/feedback", { method: "POST", body: JSON.stringify(payload) });
}

// ---- Metrics ----
export async function fetchMetrics(): Promise<Metrics> {
  return apiFetch<Metrics>("/api/metrics");
}
