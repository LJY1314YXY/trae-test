/**轻量 API 客户端，统一错误处理。

后端返回两种错误形态：
  - FastAPI 默认： {"detail": "..."}  （阶段 1 projects CRUD 仍在用）
  - 我们自己的 JSONResponse 扁平结构：{"status":"error","code":"xxx","message":"yyy"}  （阶段 2.2 Challenge 用）

两种都要支持。
*/

import type {
  ApiError,
  ChallengeAIDiagnosisOutput,
  ChallengeEvaluationSummary,
  ChallengeListItem,
  ChallengeResponse,
  EvidenceCreate,
  EvidenceListItem,
  EvidenceResponse,
  EvidenceUpdate,
  HypothesisLifecycleHistoryItem,
  ProjectCreatePayload,
  ProjectListItem,
  ProjectResponse,
  ProjectUpdatePayload,
} from "../types/project";
import type {
  EvaluationCreate,
  EvaluationEdit,
  EvaluationHistoryItem,
  EvaluationListItem,
  EvaluationResponse,
} from "../types/evaluation";
import type {
  AssessmentCreatePayload,
  AssessmentDraftOutput,
  AssessmentReJudgedPayload,
  AssessmentTextRevisionPayload,
} from "../types/assessment";

// 供消费方使用：ApiError 在 throw 时是一个字面量对象，不是 class，
// 所以用类型判断 (e as ApiError).message 而不是 instanceof。
export type { ApiError };

const API_BASE = import.meta.env.VITE_API_BASE ?? "";

async function _request<T>(
  url: string,
  init: RequestInit,
): Promise<T> {
  const res = await fetch(API_BASE + url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init.headers ?? {}),
    },
  });
  if (!res.ok) {
    let detail: unknown = undefined;
    let code: string | undefined = undefined;
    let message: string | undefined = undefined;
    try {
      detail = await res.json();
    } catch {
      // ignore
    }

    if (detail && typeof detail === "object") {
      const d = detail as Record<string, unknown>;
      // 阶段 2.2 扁平错误结构
      if ("code" in d || "message" in d) {
        code = d.code as string | undefined;
        message =
          typeof d.message === "string" ? d.message : undefined;
      }
      // FastAPI 传统 {"detail": ...} 结构（兼容）
      if (message === undefined && "detail" in d) {
        const raw = d.detail;
        message = typeof raw === "string" ? raw : JSON.stringify(raw);
      }
    }
    const err: ApiError & { code?: string } = {
      status: res.status,
      message: message ?? `请求失败 (HTTP ${res.status})`,
      detail,
      code,
    };
    throw err;
  }
  if (res.status === 204) {
    return undefined as unknown as T;
  }
  return (await res.json()) as T;
}

export const api = {
  // ---- 阶段 1 Project CRUD ----
  list(): Promise<ProjectListItem[]> {
    return _request<ProjectListItem[]>("/api/projects", { method: "GET" });
  },
  get(id: number): Promise<ProjectResponse> {
    return _request<ProjectResponse>(`/api/projects/${id}`, { method: "GET" });
  },
  create(payload: ProjectCreatePayload): Promise<ProjectResponse> {
    return _request<ProjectResponse>("/api/projects", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  update(id: number, payload: ProjectUpdatePayload): Promise<ProjectResponse> {
    return _request<ProjectResponse>(`/api/projects/${id}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },
  remove(id: number): Promise<void> {
    return _request<void>(`/api/projects/${id}`, { method: "DELETE" });
  },

  // ---- 阶段 2.2 Challenge ----
  startChallenge(projectId: number): Promise<ChallengeResponse> {
    return _request<ChallengeResponse>(
      `/api/projects/${projectId}/challenges`,
      { method: "POST" },
    );
  },
  listChallenges(projectId: number): Promise<ChallengeListItem[]> {
    return _request<ChallengeListItem[]>(
      `/api/projects/${projectId}/challenges`,
      { method: "GET" },
    );
  },
  getChallenge(id: number): Promise<ChallengeResponse> {
    return _request<ChallengeResponse>(`/api/challenges/${id}`, {
      method: "GET",
    });
  },

  // ---- S3 Phase A：Challenge 级正式 Evaluation 汇总 ----
  getChallengeEvaluationSummary(
    challengeId: number,
  ): Promise<ChallengeEvaluationSummary> {
    return _request<ChallengeEvaluationSummary>(
      `/api/challenges/${challengeId}/evaluation-summary`,
      { method: "GET" },
    );
  },

  // ---- S3 Phase B：Challenge 级 AI 辅助诊断 ----
  getChallengeAIDiagnosis(
    challengeId: number,
  ): Promise<ChallengeAIDiagnosisOutput> {
    return _request<ChallengeAIDiagnosisOutput>(
      `/api/challenges/${challengeId}/ai-diagnosis`,
      { method: "GET" },
    );
  },

  // ---- 阶段 3.0 Evidence ----
  createEvidence(data: EvidenceCreate): Promise<EvidenceResponse> {
    return _request<EvidenceResponse>("/api/evidences", {
      method: "POST",
      body: JSON.stringify(data),
    });
  },
  getProjectEvidences(projectId: number): Promise<EvidenceListItem[]> {
    return _request<EvidenceListItem[]>(
      `/api/projects/${projectId}/evidences`,
      { method: "GET" },
    );
  },
  getEvidence(evidenceId: number): Promise<EvidenceResponse> {
    return _request<EvidenceResponse>(`/api/evidences/${evidenceId}`, {
      method: "GET",
    });
  },
  updateEvidence(evidenceId: number, data: EvidenceUpdate): Promise<EvidenceResponse> {
    return _request<EvidenceResponse>(`/api/evidences/${evidenceId}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    });
  },
  deleteEvidence(evidenceId: number): Promise<{ status: string; message: string }> {
    return _request(`/api/evidences/${evidenceId}`, { method: "DELETE" });
  },

  // ---- EvidenceEvaluation（S1 新增） ----

  createEvaluation(data: EvaluationCreate): Promise<EvaluationResponse> {
    return _request<EvaluationResponse>("/api/evaluations", {
      method: "POST",
      body: JSON.stringify(data),
    });
  },

  triggerAiEvaluation(data: EvaluationCreate): Promise<EvaluationResponse> {
    return _request<EvaluationResponse>("/api/evaluations/ai-trigger", {
      method: "POST",
      body: JSON.stringify(data),
    });
  },

  listEvaluationsByEvidence(evidenceId: number): Promise<EvaluationListItem[]> {
    return _request<EvaluationListItem[]>(
      `/api/evaluations?evidence_id=${evidenceId}`,
      { method: "GET" },
    );
  },

  getEvaluation(id: number): Promise<EvaluationResponse> {
    return _request<EvaluationResponse>(`/api/evaluations/${id}`, {
      method: "GET",
    });
  },

  getEvaluationHistory(id: number): Promise<EvaluationHistoryItem[]> {
    return _request<EvaluationHistoryItem[]>(
      `/api/evaluations/${id}/history`,
      { method: "GET" },
    );
  },

  confirmEvaluation(id: number): Promise<EvaluationResponse> {
    return _request<EvaluationResponse>(
      `/api/evaluations/${id}/user-confirm`,
      { method: "POST" },
    );
  },

  editEvaluation(
    id: number,
    data: EvaluationEdit,
  ): Promise<EvaluationResponse> {
    return _request<EvaluationResponse>(`/api/evaluations/${id}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    });
  },

  withdrawEvaluation(id: number): Promise<EvaluationResponse> {
    return _request<EvaluationResponse>(
      `/api/evaluations/${id}/withdraw`,
      { method: "POST" },
    );
  },

  reactivateEvaluation(id: number): Promise<EvaluationResponse> {
    return _request<EvaluationResponse>(
      `/api/evaluations/${id}/reactivate`,
      { method: "POST" },
    );
  },

  rejectAiEvaluation(id: number): Promise<EvaluationResponse> {
    return _request<EvaluationResponse>(
      `/api/evaluations/${id}/reject-ai`,
      { method: "POST" },
    );
  },

  // --- S2：Hypothesis 生命周期 ---

  withdrawHypothesis(
    challengeId: number,
    hypothesisIdx: number,
    reason?: string | null,
  ): Promise<ChallengeResponse> {
    return _request<ChallengeResponse>(
      `/api/challenges/${challengeId}/hypotheses/${hypothesisIdx}/withdraw`,
      {
        method: "POST",
        body: reason !== undefined && reason !== null
          ? JSON.stringify({ withdrawn_reason: reason })
          : undefined,
      },
    );
  },

  reactivateHypothesis(
    challengeId: number,
    hypothesisIdx: number,
  ): Promise<ChallengeResponse> {
    return _request<ChallengeResponse>(
      `/api/challenges/${challengeId}/hypotheses/${hypothesisIdx}/reactivate`,
      { method: "POST" },
    );
  },

  getHypothesisLifecycleHistory(
    challengeId: number,
    hypothesisIdx?: number,
  ): Promise<HypothesisLifecycleHistoryItem[]> {
    const qs = hypothesisIdx !== undefined
      ? `?hypothesis_idx=${hypothesisIdx}`
      : "";
    return _request<HypothesisLifecycleHistoryItem[]>(
      `/api/challenges/${challengeId}/hypothesis-lifecycle-history${qs}`,
      { method: "GET" },
    );
  },

  // ---- S4 AI 审查草案 V1 ----

  /** 生成某个 Hypothesis 的 AI 审查草案（不持久化） */
  getAssessmentAIDraft(
    challengeId: number,
    hypothesisIdx: number,
  ): Promise<AssessmentDraftOutput> {
    return _request<AssessmentDraftOutput>(
      `/api/challenges/${challengeId}/hypotheses/${hypothesisIdx}/assessments/draft`,
      { method: "POST" },
    );
  },

  /** 首次提交 Assessment（支持 manual 和 ai_draft 两种 submission_mode） */
  createAssessment(
    challengeId: number,
    hypothesisIdx: number,
    payload: AssessmentCreatePayload,
  ): Promise<unknown> {
    return _request(
      `/api/challenges/${challengeId}/hypotheses/${hypothesisIdx}/assessments`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
  },

  /** 重新审查（re-judge，形成新版本） */
  reJudgedAssessment(
    challengeId: number,
    hypothesisIdx: number,
    payload: AssessmentReJudgedPayload,
  ): Promise<unknown> {
    return _request(
      `/api/challenges/${challengeId}/hypotheses/${hypothesisIdx}/assessments/re-judge`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
  },

  /** 纯文字修订（P7.1 / P7.7）。
   * 只改 conclusion_reasoning；basis_status_detail 不发送（即使后端允许可选）。
   * Stale → 403；withdrawn → 403；无 Assessment → 404；内容相同 → 400。
   */
  textRevisionAssessment(
    challengeId: number,
    hypothesisIdx: number,
    payload: AssessmentTextRevisionPayload,
  ): Promise<unknown> {
    return _request(
      `/api/challenges/${challengeId}/hypotheses/${hypothesisIdx}/assessments/text-revision`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
  },

  /** 获取当前 Hypothesis 的正式 Assessment（如果存在） */
  getCurrentAssessment(
    challengeId: number,
    hypothesisIdx: number,
  ): Promise<unknown> {
    return _request(
      `/api/challenges/${challengeId}/hypotheses/${hypothesisIdx}/assessments/current`,
      { method: "GET" },
    );
  },

  /** 读取当前 Scope 明细（只读展示 —— formal_evidences + background_evidences） */
  getAssessmentScope(
    challengeId: number,
    hypothesisIdx: number,
  ): Promise<unknown> {
    return _request(
      `/api/challenges/${challengeId}/hypotheses/${hypothesisIdx}/assessments/scope`,
      { method: "GET" },
    );
  },

  /** 读取当前 Hypothesis 的审查历史（create / re_judged / text_revision） */
  getAssessmentHistory(
    challengeId: number,
    hypothesisIdx: number,
  ): Promise<unknown[]> {
    return _request(
      `/api/challenges/${challengeId}/hypotheses/${hypothesisIdx}/assessments/history`,
      { method: "GET" },
    );
  },

  /** 按 assessment_id 精确读取历史版本（含 archive_snapshot） */
  getAssessmentByID(
    challengeId: number,
    hypothesisIdx: number,
    assessmentId: number,
  ): Promise<unknown> {
    return _request(
      `/api/challenges/${challengeId}/hypotheses/${hypothesisIdx}/assessments/${assessmentId}`,
      { method: "GET" },
    );
  },
};
