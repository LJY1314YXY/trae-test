/**与后端 snake_case 契约一致。后端字段即前端字段，不做 camelCase 映射。 */

export interface ProjectListItem {
  id: number;
  project_name: string;
  updated_at: string; // ISO 字符串
}

export interface ProjectResponse {
  id: number;
  project_name: string;
  background: string;
  target_users: string;
  problem: string;
  solution: string;
  alternatives: string;
  business_model: string;
  existing_evidence: string;
  created_at: string;
  updated_at: string;
}

export interface ProjectCreatePayload {
  project_name: string;
  background: string;
  target_users: string;
  problem: string;
  solution: string;
  alternatives?: string;
  business_model?: string;
  existing_evidence?: string;
}

export interface ProjectUpdatePayload {
  project_name?: string;
  background?: string;
  target_users?: string;
  problem?: string;
  solution?: string;
  alternatives?: string;
  business_model?: string;
  existing_evidence?: string;
}

/** 后端返回的结构化错误（FastAPI validation_error 或我们自己的 JSONResponse） */
export interface ApiError {
  status: number;
  message: string;
  detail?: unknown;
}

// ---------- 阶段 2.2 Challenge ----------

export type HypothesisType =
  | "demand"
  | "user"
  | "market"
  | "technology"
  | "cost"
  | "operation";

export type EvidenceLevel = "sufficient" | "partial" | "missing";

export type QuestionRole = "user" | "market" | "technology" | "operation";

export interface ChallengeHypothesis {
  content: string;
  hypothesis_type: HypothesisType;
  why_needed: string;
  current_evidence: string;
  evidence_level: EvidenceLevel;
  suggestion: string;
}

export interface ChallengeQuestion {
  role: QuestionRole;
  question: string;
  reason: string;
  risk: string;
  evidence_needed: string;
  verification_method: string;
}

export type ChallengeStatus = "succeeded" | "failed";

export interface ChallengeListItem {
  id: number;
  status: ChallengeStatus;
  model_name: string;
  created_at: string;
  error_message: string | null;
  hypotheses_count: number;
  questions_count: number;
}

export interface ChallengeResponse {
  id: number;
  project_id: number;
  project_name: string | null;
  status: ChallengeStatus;
  hypotheses: ChallengeHypothesis[];
  questions: ChallengeQuestion[];
  model_name: string;
  created_at: string;
  error_message: string | null;
}

/** 后端新错误结构（扁平）：{status, code, message, provider?} */
export interface ChallengeApiErrorBody {
  status?: string;
  code?: string;
  message?: string;
  provider?: string | null;
}

// ---------- 阶段 3.0 Evidence ----------

export type EvidenceType =
  | "survey"
  | "interview"
  | "competitor"
  | "doc"
  | "data"
  | "other";

export type EvidenceStatus =
  | "pending"
  | "in_progress"
  | "verified"
  | "not_passed";

export interface EvidenceListItem {
  id: number;
  challenge_id: number;
  hypothesis_idx: number | null;
  name: string;
  evidence_type: string; // 后端存 String 列，前端自行用 EvidenceType 枚举
  status: string; // 后端存 String 列，前端自行用 EvidenceStatus 枚举
  created_at: string;
}

export interface EvidenceResponse {
  id: number;
  challenge_id: number;
  project_id: number;
  hypothesis_idx: number | null;
  name: string;
  evidence_type: string;
  source: string | null;
  summary: string | null;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface EvidenceCreate {
  challenge_id: number;
  hypothesis_idx?: number | null; // 不传表示整体证据
  name: string;
  evidence_type: EvidenceType;
  source?: string | null;
  summary?: string | null;
}

export interface EvidenceUpdate {
  name?: string;
  evidence_type?: EvidenceType;
  source?: string | null; // 显式 null 允许清空
  summary?: string | null; // 显式 null 允许清空
  hypothesis_idx?: number | null; // 显式 null 允许解除假设关联
  status?: EvidenceStatus;
}
