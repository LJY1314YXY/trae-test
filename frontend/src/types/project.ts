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
  hypothesis_id?: string | null;

  // --- S2 生命周期字段（后端自动带，历史数据 status="active" 默认）---
  status?: "active" | "withdrawn";
  withdrawn_reason?: string | null;
  withdrawn_at?: string | null;
  withdrawn_by?: "user" | null;
}

/** S2：Hypothesis 生命周期 History 条目 */
export interface HypothesisLifecycleHistoryItem {
  id: number;
  challenge_id: number;
  hypothesis_idx: number;
  hypothesis_id: string | null;
  action: "withdrawn" | "reactivated" | string;
  previous_status: string | null;
  new_status: string | null;
  by: string | null;
  reason: string | null;
  created_at: string;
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

// ---------- S3 Phase A：Challenge 级正式 Evaluation 汇总 ----------

export type EvaluationDirection = "support" | "contradict" | "neutral" | "uncertain";

export interface EvaluationDirectionCounts {
  support: number;
  contradict: number;
  neutral: number;
  uncertain: number;
}

export interface EvaluationSummaryDetail {
  evaluation_id: number;
  evidence_id: number;
  evidence_title: string | null;
  user_direction: EvaluationDirection;
  user_reasoning: string | null;
  user_confirmed_at: string | null;
}

export interface HypothesisEvaluationSummary {
  hypothesis_idx: number;
  hypothesis_id: string | null;
  hypothesis_content: string;
  hypothesis_status: "active" | "withdrawn" | string;
  counts: EvaluationDirectionCounts;
  has_formal_evaluations: boolean;
  evaluations: EvaluationSummaryDetail[];
}

export interface ChallengeEvaluationSummary {
  challenge_id: number;
  total_hypotheses: number;
  active_hypotheses: number;
  overall_counts: EvaluationDirectionCounts;
  hypotheses: HypothesisEvaluationSummary[];
}

// =====================================================================
// S3 Phase B：AI 辅助诊断
// =====================================================================

export interface EvidenceGapItem {
  gap_type:
    | "no_evidence"
    | "evidence_not_started"
    | "evidence_in_progress"
    | "evidence_not_passed"
    | "evidence_unverified"
    | "no_formal_evaluation"
    | "ai_suggested_only"
    | "pending_evaluation"
    | "single_evidence"
    | "quality_insufficient";
  hypothesis_idx: number;
  hypothesis_content: string;
  severity: "high" | "medium" | "low";
  reason: string;
  related_evidence_ids: number[];
  related_evaluation_ids: number[];
}

export interface EvidenceContradictionItem {
  contradiction_type: "direction_conflict" | "reasoning_conflict" | "source_conflict";
  hypothesis_idx: number;
  hypothesis_content: string;
  evidence_a_id: number;
  evidence_a_title: string | null;
  evidence_a_direction: "support" | "contradict" | "neutral" | "uncertain" | null;
  evidence_a_reasoning: string | null;
  evidence_b_id: number;
  evidence_b_title: string | null;
  evidence_b_direction: "support" | "contradict" | "neutral" | "uncertain" | null;
  evidence_b_reasoning: string | null;
  ai_judgment: string;
}

export interface ActionSuggestionItem {
  priority: "high" | "medium" | "low";
  suggestion_type:
    | "add_evidence"
    | "cross_validate"
    | "confirm_ai_suggestion"
    | "check_evidence_quality"
    | "address_gap"
    | "address_contradiction"
    | "other";
  target_hypothesis_idx: number;
  target_hypothesis_content: string;
  related_gap_idx: number | null;
  related_contradiction_idx: number | null;
  related_evidence_ids: number[];
  related_evaluation_ids: number[];
  description: string;
}

export interface ChallengeAIDiagnosisOutput {
  challenge_id: number;
  active_hypotheses_count: number;
  input_snapshot_hash: string;
  ai_generated_at: string;
  model_name: string;
  // —— 逐假设诊断 ——
  gaps: EvidenceGapItem[];
  contradictions: EvidenceContradictionItem[];
  suggestions: ActionSuggestionItem[];
  // —— Challenge 整体证据（P2 决策：独立顶层字段）——
  overall_evidence_count: number;
  overall_gaps: EvidenceGapItem[];
  overall_evidence_summary: string | null;
  degraded_to_quick: boolean;
  degradation_reason: string | null;
}
