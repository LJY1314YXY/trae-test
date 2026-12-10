/**轻量 API 客户端，统一错误处理。

后端返回两种错误形态：
  - FastAPI 默认： {"detail": "..."}  （阶段 1 projects CRUD 仍在用）
  - 我们自己的 JSONResponse 扁平结构：{"status":"error","code":"xxx","message":"yyy"}  （阶段 2.2 Challenge 用）

两种都要支持。
*/

import type {
  ApiError,
  ChallengeListItem,
  ChallengeResponse,
  EvidenceCreate,
  EvidenceListItem,
  EvidenceResponse,
  EvidenceUpdate,
  ProjectCreatePayload,
  ProjectListItem,
  ProjectResponse,
  ProjectUpdatePayload,
} from "../types/project";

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
};
