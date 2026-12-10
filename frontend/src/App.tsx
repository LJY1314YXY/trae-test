import { useCallback, useEffect, useState } from "react";
import ProjectForm from "./components/ProjectForm";
import ProjectList from "./components/ProjectList";
import ProjectDetail from "./components/ProjectDetail";
import { api } from "./api/client";
import type {
  ApiError,
  ProjectCreatePayload,
  ProjectListItem,
  ProjectResponse,
  ProjectUpdatePayload,
} from "./types/project";

type View =
  | { kind: "list" }
  | { kind: "form"; editing: ProjectResponse | null }
  | { kind: "detail"; id: number };

type AITest =
  | { status: "idle" }
  | { status: "loading" }
  | {
      status: "ok";
      message: string;
      model: string;
      latency_ms: number | null;
      total_tokens: number | null;
    }
  | { status: "error"; message: string; code?: string };

function isApiError(err: unknown): err is ApiError {
  return !!err && typeof err === "object" && "message" in err && "status" in err;
}

export default function App() {
  const [view, setView] = useState<View>({ kind: "list" });
  const [items, setItems] = useState<ProjectListItem[]>([]);
  const [listLoading, setListLoading] = useState(false);
  const [listError, setListError] = useState<string | null>(null);

  const [detail, setDetail] = useState<ProjectResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  const [toast, setToast] = useState<{ kind: "ok" | "err"; msg: string } | null>(null);
  const [backendOk, setBackendOk] = useState<boolean | null>(null);

  // 阶段 2.1：AI 连接测试状态
  const [aiTest, setAiTest] = useState<AITest>({ status: "idle" });

  // ---- 后端健康检查（保留阶段 0 功能） ----
  useEffect(() => {
    const ctrl = new AbortController();
    fetch("/health", { signal: ctrl.signal })
      .then((r) => r.ok)
      .then(setBackendOk)
      .catch(() => setBackendOk(false));
    return () => ctrl.abort();
  }, []);

  // ---- Toast 自动消失 ----
  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 3000);
    return () => clearTimeout(t);
  }, [toast]);

  // ---- 列表加载 ----
  const loadList = useCallback(async () => {
    setListLoading(true);
    setListError(null);
    try {
      const data = await api.list();
      setItems(data);
    } catch (err) {
      setListError(isApiError(err) ? err.message : "加载失败");
    } finally {
      setListLoading(false);
    }
  }, []);

  // ---- 详情加载 ----
  const loadDetail = useCallback(async (id: number) => {
    setDetailLoading(true);
    setDetailError(null);
    try {
      const data = await api.get(id);
      setDetail(data);
    } catch (err) {
      setDetailError(isApiError(err) ? err.message : "加载详情失败");
    } finally {
      setDetailLoading(false);
    }
  }, []);

  // 进入 list 或 detail 时触发加载
  useEffect(() => {
    if (view.kind === "list") loadList();
    else if (view.kind === "detail") loadDetail(view.id);
  }, [view, loadList, loadDetail]);

  // ---- CRUD 操作 ----
  async function handleCreate(payload: ProjectCreatePayload) {
    await api.create(payload);
    setToast({ kind: "ok", msg: "方案已创建" });
    setView({ kind: "list" });
  }

  async function handleUpdate(payload: ProjectUpdatePayload) {
    if (!detail) return;
    const updated = await api.update(detail.id, payload);
    setDetail(updated);
    setToast({ kind: "ok", msg: "修改已保存" });
    setView({ kind: "detail", id: updated.id });
  }

  async function handleDelete() {
    if (!detail) return;
    await api.remove(detail.id);
    setDetail(null);
    setToast({ kind: "ok", msg: "方案已删除" });
    setView({ kind: "list" });
  }

  // ---- AI 连接测试 ----
  async function runAITest() {
    setAiTest({ status: "loading" });
    try {
      const resp = await fetch("/api/ai/connection-test", { method: "POST" });
      const body = await resp.json().catch(() => ({ message: "无法解析响应" }));
      if (resp.ok && body.status === "ok") {
        setAiTest({
          status: "ok",
          message: body.message ?? "连接成功",
          model: body.model ?? "—",
          latency_ms: typeof body.latency_ms === "number" ? body.latency_ms : null,
          total_tokens:
            typeof body.total_tokens === "number" ? body.total_tokens : null,
        });
      } else {
        setAiTest({
          status: "error",
          message: body.message ?? `连接失败（HTTP ${resp.status}）`,
          code: body.code,
        });
      }
    } catch (err) {
      setAiTest({
        status: "error",
        message: isApiError(err) ? err.message : "请求失败",
      });
    }
  }

  // ---- 渲染 ----
  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      {/* Header */}
      <header className="bg-white border-b border-slate-200">
        <div className="max-w-4xl mx-auto px-6 py-4 flex items-center justify-between">
          <button
            onClick={() => setView({ kind: "list" })}
            className="group flex items-center gap-2"
          >
            <div className="h-8 w-8 rounded-lg bg-gradient-to-br from-indigo-500 to-indigo-700 flex items-center justify-center text-white font-bold text-sm shadow-sm">
              IV
            </div>
            <div className="text-left">
              <div className="font-semibold leading-tight group-hover:text-brand transition-colors">
                INNO-VERIFY
              </div>
              <div className="text-[11px] text-slate-500 leading-tight">
                创新创业方案反向验证与科学决策平台
              </div>
            </div>
          </button>
          <div className="flex items-center gap-4 text-xs">
            <span
              className={`inline-flex items-center gap-1.5 font-medium ${
                backendOk === null
                  ? "text-slate-400"
                  : backendOk
                    ? "text-emerald-600"
                    : "text-amber-600"
              }`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  backendOk === null
                    ? "bg-slate-300"
                    : backendOk
                      ? "bg-emerald-500"
                      : "bg-amber-500"
                }`}
              />
              {backendOk === null
                ? "检测中"
                : backendOk
                  ? "后端在线"
                  : "后端离线"}
            </span>
            {backendOk && (
              <a
                href="/docs"
                target="_blank"
                rel="noreferrer"
                className="text-slate-500 hover:text-brand"
              >
                API 文档
              </a>
            )}
            <button
              onClick={runAITest}
              disabled={!backendOk || aiTest.status === "loading"}
              title="DeepSeek API 连接测试（阶段 2.1）"
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md border border-slate-300 text-slate-600 hover:bg-slate-50 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {aiTest.status === "loading"
                ? "测试中…"
                : aiTest.status === "ok"
                  ? "AI ✓"
                  : aiTest.status === "error"
                    ? "AI 连接测试"
                    : "AI 连接测试"}
            </button>
          </div>
        </div>
      </header>

      {/* 阶段 2.1：AI 测试结果横幅 */}
      {aiTest.status === "ok" && (
        <div className="bg-emerald-50 border-b border-emerald-200 text-xs text-emerald-800">
          <div className="max-w-4xl mx-auto px-6 py-2 flex items-center justify-between gap-4">
            <span className="truncate">
              <b>AI 服务在线</b> · {aiTest.message} · 模型{" "}
              <code className="bg-emerald-100 px-1 rounded">{aiTest.model}</code>
              {aiTest.latency_ms !== null &&
                ` · ${aiTest.latency_ms.toFixed(0)} ms`}
            </span>
            {aiTest.total_tokens !== null && (
              <span className="text-emerald-600 shrink-0">
                用量 {aiTest.total_tokens} tokens
              </span>
            )}
          </div>
        </div>
      )}
      {aiTest.status === "error" && (
        <div
          className={`border-b text-xs ${
            aiTest.code === "not_configured"
              ? "bg-amber-50 border-amber-200 text-amber-800"
              : "bg-red-50 border-red-200 text-red-800"
          }`}
        >
          <div className="max-w-4xl mx-auto px-6 py-2">
            {aiTest.code === "not_configured" ? (
              <>
                <b>AI 服务未配置</b> — 请复制 <code>backend/.env.example</code> 为{" "}
                <code>backend/.env</code>，填入 DeepSeek API Key 后重新点按钮测试。
              </>
            ) : (
              <>
                <b>AI 服务暂时不可用</b> — {aiTest.message}
              </>
            )}
          </div>
        </div>
      )}

      {/* Main */}
      <main className="max-w-4xl mx-auto px-6 py-8">
        {view.kind === "list" && (
          <ProjectList
            items={items}
            loading={listLoading}
            error={listError}
            onOpen={(id) => setView({ kind: "detail", id })}
            onCreate={() => setView({ kind: "form", editing: null })}
            onRefresh={loadList}
          />
        )}

        {view.kind === "form" && (
          <div className="max-w-2xl mx-auto rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
            <ProjectForm
              editing={view.editing}
              onSubmit={
                view.editing
                  ? (p) => handleUpdate(p as ProjectUpdatePayload)
                  : (p) => handleCreate(p as ProjectCreatePayload)
              }
              onCancel={() =>
                view.editing
                  ? setView({ kind: "detail", id: view.editing.id })
                  : setView({ kind: "list" })
              }
            />
          </div>
        )}

        {view.kind === "detail" && (
          <ProjectDetail
            project={
              detail ?? {
                id: view.id,
                project_name: "",
                background: "",
                target_users: "",
                problem: "",
                solution: "",
                alternatives: "",
                business_model: "",
                existing_evidence: "",
                created_at: "",
                updated_at: "",
              }
            }
            loading={detailLoading}
            error={detailError}
            onEdit={() =>
              detail && setView({ kind: "form", editing: detail })
            }
            onDelete={handleDelete}
            onBack={() => setView({ kind: "list" })}
          />
        )}
      </main>

      {/* Toast */}
      {toast && (
        <div
          className={`fixed bottom-6 left-1/2 -translate-x-1/2 z-50 px-4 py-2.5 rounded-lg shadow-lg text-sm font-medium border ${
            toast.kind === "ok"
              ? "bg-emerald-50 border-emerald-200 text-emerald-700"
              : "bg-red-50 border-red-200 text-red-700"
          }`}
        >
          {toast.msg}
        </div>
      )}
    </div>
  );
}
