export interface Document {
  id: string;
  user_id: string;
  file_name: string;
  storage_path: string;
  file_type: string;
  file_size: number;
  content_hash?: string | null;
  status: "uploaded" | "processing" | "indexed" | "failed";
  error_message?: string | null;
  total_chunks: number;
  created_at?: string;
  updated_at?: string;
}

export interface SourceCitation {
  index: number;
  document_id: string;
  chunk_index?: number | null;
  page?: number | null;
  similarity: number;
  file_name: string;
  excerpt: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  sources?: SourceCitation[];
  grounded?: boolean;
  requires_approval?: boolean;
  approval_id?: string | null;
  created_at?: string;
}

export interface ChatResponse {
  conversation_id: string;
  message_id?: string | null;
  answer: string;
  sources: SourceCitation[];
  retrieved_count: number;
  grounded: boolean;
  requires_approval: boolean;
  approval_id?: string | null;
}

export interface ConversationSummary {
  conversation_id: string;
  last_message: string | null;
  message_count: number;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface Approval {
  id: string;
  user_id: string;
  conversation_id?: string | null;
  action_type: string;
  action_payload: Record<string, unknown>;
  reason: string;
  status: "pending" | "approved" | "rejected";
  reviewed_by?: string | null;
  reviewed_at?: string | null;
  created_at?: string;
}

export interface ActivityEvent {
  id: string;
  event_type: string;
  description: string;
  created_at?: string | null;
}

export interface Metrics {
  documents: {
    total: number;
    indexed: number;
    failed: number;
    total_chunks: number;
  };
  conversations: {
    total: number;
    total_messages: number;
  };
  approvals: {
    pending: number;
    total: number;
  };
  feedback: {
    thumbs_up: number;
    thumbs_down: number;
    total: number;
  };
  usage: {
    ai_requests: number;
    retrieval_hits: number;
    total_tokens: number | null;
    average_latency_ms: number | null;
    error_rate: number | null;
  };
  recent_activity: ActivityEvent[];
}
