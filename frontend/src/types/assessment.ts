/** S4 AI 审查草案 V1 — 前端类型定义。 */

// ---- SubmissionMode ----
export type SubmissionMode = "manual" | "ai_draft";

// ---- Conclusion ----
export type HypothesisConclusion =
  | "supported"
  | "partially_supported"
  | "not_yet_supported"
  | "insufficient_evidence";

export const CONCLUSION_LABEL: Record<HypothesisConclusion, string> = {
  supported: "支持",
  partially_supported: "部分支持",
  not_yet_supported: "暂不支持",
  insufficient_evidence: "证据不足",
};

export const CONCLUSION_BADGE: Record<HypothesisConclusion, string> = {
  supported: "bg-green-100 text-green-700 border-green-200",
  partially_supported: "bg-amber-100 text-amber-700 border-amber-200",
  not_yet_supported: "bg-red-100 text-red-700 border-red-200",
  insufficient_evidence: "bg-slate-100 text-slate-600 border-slate-200",
};

// ---- Basis Status ----
export type BasisStatus =
  | "sufficient_evidence"
  | "partial_evidence"
  | "evidence_gap"
  | "no_basis";

export const BASIS_STATUS_LABEL: Record<BasisStatus, string> = {
  sufficient_evidence: "依据充分",
  partial_evidence: "依据部分",
  evidence_gap: "存在缺口",
  no_basis: "无明确依据",
};

// ---- Evidence Reference ----
export interface EvidenceRef {
  evidence_id: number;
  note?: string | null;
}

// ---- AI Draft Output ----
export interface AssessmentDraftOutput {
  /** 后端元信息（不由 AI 生成） */
  challenge_id: number;
  hypothesis_idx: number;
  input_snapshot_hash: string;
  ai_generated_at: string;
  model_name: string;
  is_temporary_draft: true;

  /** Scope 统计（后端计算） */
  scope_is_empty: boolean;
  has_formal_evaluations: boolean;

  /** 数据一致性 */
  data_consistent: boolean;
  data_changed_since_generation: boolean;

  /** 六业务模块（AI 生成） */
  suggested_conclusion: HypothesisConclusion;
  conclusion_reasoning_draft: string;
  basis_status_suggestion?: BasisStatus | null;
  basis_status_detail_draft?: string | null;

  evidence_support_analysis: string;
  evidence_support_refs: EvidenceRef[];

  contradictions_and_weaknesses: string;
  contradiction_refs: EvidenceRef[];

  follow_up_suggestions: string;
  follow_up_refs: EvidenceRef[];

  /** 兜底来源标记 */
  conclusion_source: "ai_generated" | "backend_fallback";
  degraded_to_partial: boolean;
  degradation_reason?: string | null;
}

// ---- AssessmentCreate / AssessmentReJudged payload ----
export interface AssessmentCreatePayload {
  conclusion: HypothesisConclusion;
  conclusion_reasoning: string;
  basis_status?: BasisStatus | null;
  basis_status_detail?: string | null;
  submission_mode?: SubmissionMode;
  draft_hash?: string | null;
}

export interface AssessmentReJudgedPayload extends AssessmentCreatePayload {
  reason?: string | null;
}

/** 纯文字修订请求（P7.1 / P7.7）。
 * 只发送 conclusion_reasoning。
 * 按冻结产品规则，前端请求不得发送 basis_status_detail（即使后端 Schema 允许可选）。
 */
export interface AssessmentTextRevisionPayload {
  conclusion_reasoning: string;
  reason?: string | null;
}
