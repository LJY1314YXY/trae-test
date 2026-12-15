/**EvidenceEvaluation 类型定义。
 *
 * 与后端 backend/app/schemas.py 严格对齐。
 * snake_case 字段直传，不做 camelCase 映射。
 */

// ── 枚举 ──────────────────────────────────────────

export type EvaluationDirection =
  | "support"
  | "contradict"
  | "neutral"
  | "uncertain";

export type EvaluationStatus =
  | "linked"
  | "ai_suggested"
  | "user_confirmed"
  | "withdrawn";

/**后端 History CRUD 实际写入的 action 值（crud.py _append_history 所有调用）。
 * 不含 AuditLog 的 soft_deleted/restored（那是另一套）。
 * 保留 string 兼容未来后端加新 action 时前端不报错。
 */
export type EvaluationAction =
  | "linked"
  | "ai_analyzed"
  | "ai_reactivated"
  | "user_confirmed"
  | "user_modified"
  | "user_withdrawn"
  | "user_rejected"
  | "evidence_deleted"
  | string;

// ── 请求体 ────────────────────────────────────────

export interface EvaluationCreate {
  evidence_id: number;
  hypothesis_idx?: number | null;
  hypothesis_id?: string | null;
}

export interface EvaluationEdit {
  direction: EvaluationDirection;
  reasoning: string;
}

// ── 列表项（GET /api/evaluations?evidence_id=X）───
// 对照 crud._serialize_eval_list_item（L1034-1049）

export interface EvaluationListItem {
  id: number;
  evidence_id: number;
  challenge_id: number;
  hypothesis_idx: number;
  hypothesis_id: string | null;
  status: EvaluationStatus;
  current_ai_direction: EvaluationDirection | null;
  current_ai_confidence: number | null;
  user_direction: EvaluationDirection | null;
  created_at: string;
  updated_at: string;
}

// ── 详情（GET /api/evaluations/{id}）─────────────
// 对照 crud._serialize_eval_response（L995-1031）

export interface EvaluationResponse {
  id: number;
  evidence_id: number;
  challenge_id: number;
  hypothesis_idx: number;
  hypothesis_id: string | null;
  status: EvaluationStatus;

  current_ai_direction: EvaluationDirection | null;
  current_ai_confidence: number | null;
  current_ai_reasoning: string | null;
  current_ai_key_points: string[] | null;
  current_ai_model: string | null;
  current_ai_prompt_hash: string | null;
  current_ai_generated_at: string | null;

  user_direction: EvaluationDirection | null;
  user_reasoning: string | null;
  user_confirmed_at: string | null;

  hypothesis_content_snapshot: string;
  evidence_summary_snapshot: string | null;

  created_at: string;
  updated_at: string;
}

// ── History（GET /api/evaluations/{id}/history）───
// 对照 backend/app/schemas.py EvidenceEvaluationHistoryItem

export interface EvaluationHistoryItem {
  id: number;
  evaluation_id: number;
  action: EvaluationAction;
  previous_status: EvaluationStatus | null;
  new_status: EvaluationStatus | null;
  previous_ai_direction: EvaluationDirection | null;
  new_ai_direction: EvaluationDirection | null;
  previous_ai_confidence: number | null;
  new_ai_confidence: number | null;
  previous_user_direction: EvaluationDirection | null;
  new_user_direction: EvaluationDirection | null;
  created_at: string;
}
