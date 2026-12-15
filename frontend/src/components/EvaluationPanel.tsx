import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api/client";
import type { ApiError, ChallengeHypothesis } from "../types/project";
import type {
  EvaluationCreate,
  EvaluationDirection,
  EvaluationHistoryItem,
  EvaluationListItem,
  EvaluationResponse,
  EvaluationStatus,
} from "../types/evaluation";

// ── 辅助：状态徽章颜色 ────────────────────────────
function statusBadge(status: EvaluationStatus): { label: string; cls: string } {
  switch (status) {
    case "linked":
      return { label: "待评价", cls: "bg-slate-100 text-slate-600" };
    case "ai_suggested":
      return { label: "AI 已分析", cls: "bg-violet-100 text-violet-700" };
    case "user_confirmed":
      return { label: "已确认", cls: "bg-emerald-100 text-emerald-700" };
    case "withdrawn":
      return { label: "已撤回", cls: "bg-zinc-100 text-zinc-500" };
  }
}

function directionBadge(d: EvaluationDirection | null): string {
  if (!d) return "text-slate-400";
  const map: Record<EvaluationDirection, string> = {
    support: "bg-emerald-100 text-emerald-700",
    contradict: "bg-rose-100 text-rose-700",
    neutral: "bg-slate-100 text-slate-600",
    uncertain: "bg-amber-100 text-amber-700",
  };
  return map[d];
}

function directionLabel(d: EvaluationDirection): string {
  return { support: "支持", contradict: "反驳", neutral: "中性", uncertain: "不确定" }[d];
}

const DIR_OPTIONS: EvaluationDirection[] = ["support", "contradict", "neutral", "uncertain"];

// ── Props ────────────────────────────────────────

interface EvaluationPanelProps {
  /**当前 Evidence 的 id + 名称摘要。*/
  evidence: { id: number; name: string; summary?: string | null };
  /**当前 Evidence 所属 Challenge 的假设列表。*/
  hypotheses: ChallengeHypothesis[];
  onClose: () => void;
}

// ── 组件 ──────────────────────────────────────────

export default function EvaluationPanel({
  evidence,
  hypotheses,
  onClose,
}: EvaluationPanelProps) {
  // 1) 初始加载：列表
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState<string | null>(null);
  const [list, setList] = useState<EvaluationListItem[]>([]);

  // 2) 用户选择的 hypothesis_idx
  const [selectedHIdx, setSelectedHIdx] = useState<number | null>(null);

  // 3) 当前 Evaluation 详情
  const [currentEval, setCurrentEval] = useState<EvaluationResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  // 4) History
  const [history, setHistory] = useState<EvaluationHistoryItem[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);

  // 5) 操作状态（按钮 disabled）
  const [busy, setBusy] = useState<string | null>(null);
  const [opError, setOpError] = useState<string | null>(null);

  // 6) 手动编辑表单
  const [editDir, setEditDir] = useState<EvaluationDirection>("support");
  const [editReasoning, setEditReasoning] = useState("");
  const [editOpen, setEditOpen] = useState(false);

  // ── Step 1: 初始加载列表 ──────────────────────

  const loadList = useCallback(async () => {
    setListLoading(true);
    setListError(null);
    try {
      const data = await api.listEvaluationsByEvidence(evidence.id);
      setList(data);
    } catch (e) {
      setListError(
        (e as ApiError)?.message ?? "加载评价列表失败",
      );
    } finally {
      setListLoading(false);
    }
  }, [evidence.id]);

  useEffect(() => {
    loadList();
  }, [loadList]);

  // ── Step 2: 选中假设 → 加载详情 ─────────────────

  const activeByHIdx = useMemo(() => {
    // 过滤出非 withdrawn 的 active Evaluation
    const m = new Map<number, EvaluationListItem>();
    for (const ev of list) {
      if (ev.status === "withdrawn") continue;
      // 同一 hypothesis_idx 若多条 active，取最新 updated_at（partial unique index 保证只有一条，但前端防御）
      const prev = m.get(ev.hypothesis_idx);
      if (!prev || ev.updated_at > prev.updated_at) m.set(ev.hypothesis_idx, ev);
    }
    return m;
  }, [list]);

  const withdrawnByHIdx = useMemo(() => {
    const m = new Map<number, EvaluationListItem[]>();
    for (const ev of list) {
      if (ev.status !== "withdrawn") continue;
      const arr = m.get(ev.hypothesis_idx) ?? [];
      arr.push(ev);
      m.set(ev.hypothesis_idx, arr);
    }
    return m;
  }, [list]);

  const loadDetail = useCallback(
    async (evalId: number) => {
      setDetailLoading(true);
      setDetailError(null);
      try {
        const resp = await api.getEvaluation(evalId);
        setCurrentEval(resp);
        // 预填编辑表单
        setEditDir(resp.user_direction ?? resp.current_ai_direction ?? "support");
        setEditReasoning(resp.user_reasoning ?? "");
        // 同时拉 history（要求 1）
        await loadHistory(evalId);
      } catch (e) {
        setDetailError(
          (e as ApiError)?.message ?? "加载评价详情失败",
        );
      } finally {
        setDetailLoading(false);
      }
    },
    [],
  );

  const loadHistory = useCallback(async (evalId: number) => {
    setHistoryLoading(true);
    setHistoryError(null);
    try {
      const h = await api.getEvaluationHistory(evalId);
      setHistory(h);
      setHistoryOpen(true);
    } catch (e) {
      // 要求 1：History 失败单独处理，不影响已成功操作
      setHistoryError(
        (e as ApiError)?.message ?? "加载历史失败",
      );
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  const selectHypothesis = useCallback(
    (idx: number) => {
      setSelectedHIdx(idx);
      const existing = activeByHIdx.get(idx);
      if (existing) {
        void loadDetail(existing.id);
      } else {
        setCurrentEval(null);
        setHistory([]);
        setHistoryOpen(false);
      }
    },
    [activeByHIdx, loadDetail],
  );

  // ── 操作封装：成功后统一更新详情 + history ────────

  const applySuccess = useCallback(
    async (resp: EvaluationResponse) => {
      setCurrentEval(resp);
      setEditDir(resp.user_direction ?? resp.current_ai_direction ?? "support");
      setEditReasoning(resp.user_reasoning ?? "");
      // 要求 1：History 单独请求
      await loadHistory(resp.id);
    },
    [loadHistory],
  );

  const run = useCallback(
    async (label: string, fn: () => Promise<EvaluationResponse>) => {
      setBusy(label);
      setOpError(null);
      try {
        const resp = await fn();
        await applySuccess(resp);
        await loadList(); // 列表也刷新一下（状态徽章）
      } catch (e) {
        setOpError((e as ApiError)?.message ?? `${label} 失败`);
      } finally {
        setBusy(null);
      }
    },
    [applySuccess, loadList],
  );

  // ── 创建（手动 / AI） ─────────────────────────

  const buildCreatePayload = useCallback((): EvaluationCreate | null => {
    if (selectedHIdx === null) return null;
    const h = hypotheses[selectedHIdx];
    if (h.status === "withdrawn") return null; // S2：withdrawn 假设禁止新建评价（P3）
    return {
      evidence_id: evidence.id,
      hypothesis_idx: selectedHIdx,
      hypothesis_id: h.hypothesis_id ?? null,
    };
  }, [selectedHIdx, hypotheses, evidence.id]);

  const handleAiTrigger = useCallback(async () => {
    const payload = buildCreatePayload();
    if (!payload) return;
    await run("AI 分析中", () => api.triggerAiEvaluation(payload));
  }, [buildCreatePayload, run]);

  const handleCreate = useCallback(async () => {
    const payload = buildCreatePayload();
    if (!payload) return;
    await run("创建中", () => api.createEvaluation(payload));
  }, [buildCreatePayload, run]);

  // ── 状态操作 ─────────────────────────────────

  // S2 P3：withdrawn Hypothesis 冻结所有评价修改操作
  const _isHypothesisWithdrawn =
    selectedHIdx !== null &&
    hypotheses[selectedHIdx]?.status === "withdrawn";

  const canConfirm = currentEval?.status !== "withdrawn" &&
    !!currentEval?.current_ai_direction &&
    !_isHypothesisWithdrawn;
  const canReject = currentEval?.status === "ai_suggested" &&
    !_isHypothesisWithdrawn;
  const canWithdraw = currentEval?.status !== "withdrawn" &&
    !_isHypothesisWithdrawn;
  const canReactivate = currentEval?.status === "withdrawn" &&
    !_isHypothesisWithdrawn;
  // Bugfix: 空评价（linked 状态，无 AI 方向/理由）在假设未撤回时允许触发 AI 分析
  const canRunAi = currentEval !== null &&
    !currentEval.current_ai_direction &&
    !currentEval.current_ai_reasoning &&
    currentEval.status !== "user_confirmed" &&
    currentEval.status !== "withdrawn" &&
    !_isHypothesisWithdrawn;

  const handleConfirm = useCallback(async () => {
    if (!currentEval) return;
    await run("确认中", () => api.confirmEvaluation(currentEval.id));
  }, [currentEval, run]);

  const handleReject = useCallback(async () => {
    if (!currentEval) return;
    await run("拒绝中", () => api.rejectAiEvaluation(currentEval.id));
  }, [currentEval, run]);

  const handleWithdraw = useCallback(async () => {
    if (!currentEval) return;
    await run("撤回中", () => api.withdrawEvaluation(currentEval.id));
  }, [currentEval, run]);

  const handleReactivate = useCallback(async () => {
    if (!currentEval) return;
    await run("重新激活中", () => api.reactivateEvaluation(currentEval.id));
  }, [currentEval, run]);

  const handleSaveEdit = useCallback(async () => {
    if (!currentEval) return;
    await run("保存中", () =>
      api.editEvaluation(currentEval.id, {
        direction: editDir,
        reasoning: editReasoning.trim(),
      }),
    );
    setEditOpen(false);
  }, [currentEval, editDir, editReasoning, run]);

  // ── 渲染 ──────────────────────────────────────

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40">
      <div className="max-h-[90vh] w-[min(1000px,92vw)] overflow-y-auto rounded-xl bg-white shadow-2xl">
        {/* Header */}
        <div className="sticky top-0 flex items-start justify-between border-b border-slate-200 bg-white/95 px-6 py-4 backdrop-blur">
          <div>
            <div className="text-sm font-semibold text-slate-800">
              证据评价
            </div>
            <div className="mt-0.5 text-xs text-slate-500">
              证据 #{evidence.id} · {evidence.name}
            </div>
          </div>
          <button
            onClick={onClose}
            className="rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
            aria-label="关闭"
          >
            ✕
          </button>
        </div>

        {/* Body：两栏 */}
        <div className="grid grid-cols-12 gap-0">
          {/* 左侧：假设选择 */}
          <aside className="col-span-4 border-r border-slate-200 bg-slate-50/70 p-4">
            <div className="mb-2 text-xs font-semibold text-slate-500">
              选择待验证假设（{hypotheses.length} 条）
            </div>
            {listLoading && (
              <div className="text-xs text-slate-400">加载评价…</div>
            )}
            {listError && (
              <div className="rounded bg-rose-50 px-2 py-1 text-xs text-rose-600">
                {listError}
              </div>
            )}
            <ul className="space-y-1">
              {hypotheses.map((h, idx) => {
                const isWithdrawn = h.status === "withdrawn"; // S2
                const act = activeByHIdx.get(idx);
                const withdrawnList = withdrawnByHIdx.get(idx) ?? [];
                const badge = act
                  ? statusBadge(act.status)
                  : withdrawnList.length > 0
                    ? { label: `曾撤回 ×${withdrawnList.length}`, cls: "bg-zinc-100 text-zinc-400" }
                    : null;
                const isSel = selectedHIdx === idx;
                return (
                  <li key={idx}>
                    <button
                      onClick={() => selectHypothesis(idx)}
                      // 允许点击 withdrawn 假设（P3：可查看历史 Evaluation）
                      // 但 disabled 按钮 hover tooltip 仍提示"已撤回的假设不能新建评价"
                      title={isWithdrawn ? "已撤回的假设不能新建评价，但可以查看历史评价" : undefined}
                      className={
                        "w-full rounded-md border px-2 py-1.5 text-left text-xs transition " +
                        (isSel
                          ? "border-sky-400 bg-sky-50 ring-1 ring-sky-200"
                          : "border-transparent hover:border-slate-200 hover:bg-white") +
                        (isWithdrawn ? " opacity-50 grayscale" : "") // S2：灰化 withdrawn
                      }
                    >
                      <div className="mb-0.5 line-clamp-2 text-slate-700">
                        {idx + 1}. {h.content}
                        {isWithdrawn && (
                          <span className="ml-1 inline-block rounded bg-amber-100 px-1 py-0.5 text-[10px] font-medium text-amber-700">
                            🚫 已撤回
                          </span>
                        )}
                      </div>
                      <div className="flex items-center gap-1">
                        {badge ? (
                          <span className={"rounded px-1.5 py-0.5 text-[10px] " + badge.cls}>
                            {badge.label}
                          </span>
                        ) : (
                          <span className="text-[10px] text-slate-400">
                            — 无评价记录
                          </span>
                        )}
                        {act && act.current_ai_direction && (
                          <span
                            className={
                              "ml-auto rounded px-1.5 py-0.5 text-[10px] " +
                              directionBadge(act.current_ai_direction)
                            }
                          >
                            AI: {directionLabel(act.current_ai_direction)}
                          </span>
                        )}
                        {act && act.user_direction && (
                          <span
                            className={
                              "rounded px-1.5 py-0.5 text-[10px] " +
                              directionBadge(act.user_direction)
                            }
                          >
                            用户: {directionLabel(act.user_direction)}
                          </span>
                        )}
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>
          </aside>

          {/* 右侧：详情 / 创建入口 */}
          <main className="col-span-8 p-5">
            {selectedHIdx === null && (
              <div className="py-10 text-center text-sm text-slate-400">
                请从左侧选择一条假设
              </div>
            )}

            {/* withdrawn 假设 + 无历史评价 → 显示提示，不渲染创建入口（S2 P3 防御性 UI）*/}
            {selectedHIdx !== null &&
              !currentEval &&
              hypotheses[selectedHIdx].status === "withdrawn" && (
                <div className="rounded-md border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-700">
                  <div className="mb-1 font-medium">此假设已撤回</div>
                  不能新建评价。重新激活后方可进行新的评价操作。
                </div>
              )}

            {/* active 假设 + 无历史评价 → 正常显示创建入口 */}
            {selectedHIdx !== null &&
              !currentEval &&
              hypotheses[selectedHIdx].status !== "withdrawn" && (
                <CreateEntry
                  hypothesis={hypotheses[selectedHIdx]}
                  busy={busy}
                  onAi={handleAiTrigger}
                  onCreate={handleCreate}
                />
              )}

            {selectedHIdx !== null && currentEval && (
              <>
                {detailLoading && !currentEval && (
                  <div className="py-10 text-center text-sm text-slate-400">
                    加载详情…
                  </div>
                )}
                {detailError && (
                  <div className="mb-3 rounded bg-rose-50 px-3 py-2 text-xs text-rose-600">
                    {detailError}
                  </div>
                )}
                {currentEval && (
                  <DetailView
                    ev={currentEval}
                    busy={busy}
                    editOpen={editOpen}
                    editDir={editDir}
                    editReasoning={editReasoning}
                    setEditDir={setEditDir}
                    setEditReasoning={setEditReasoning}
                    setEditOpen={setEditOpen}
                    onConfirm={handleConfirm}
                    canConfirm={canConfirm}
                    onReject={handleReject}
                    canReject={canReject}
                    onSaveEdit={handleSaveEdit}
                    onWithdraw={handleWithdraw}
                    canWithdraw={canWithdraw}
                    onReactivate={handleReactivate}
                    canReactivate={canReactivate}
                    onRunAi={handleAiTrigger}
                    canRunAi={canRunAi}
                    isHypothesisWithdrawn={_isHypothesisWithdrawn}
                  />
                )}
              </>
            )}

            {/* 操作级错误（AI 失败等） */}
            {opError && (
              <div className="mt-3 rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
                {opError}
              </div>
            )}

            {/* History 折叠区 */}
            {currentEval && (
              <HistoryBlock
                open={historyOpen}
                setOpen={setHistoryOpen}
                loading={historyLoading}
                error={historyError}
                items={history}
              />
            )}
          </main>
        </div>
      </div>
    </div>
  );
}

// ── 创建入口视图 ──────────────────────────────────

function CreateEntry({
  hypothesis,
  busy,
  onAi,
  onCreate,
}: {
  hypothesis: ChallengeHypothesis;
  busy: string | null;
  onAi: () => void;
  onCreate: () => void;
}) {
  return (
    <div>
      <div className="mb-2 text-xs font-semibold text-slate-500">
        目标假设
      </div>
      <div className="mb-5 rounded border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700">
        {hypothesis.content}
      </div>

      <div className="mb-2 text-xs font-semibold text-slate-500">
        开始评价
      </div>
      <div className="flex flex-col gap-2">
        <button
          onClick={onAi}
          disabled={busy !== null}
          className="rounded-md bg-violet-600 px-4 py-2 text-sm font-medium text-white shadow-sm hover:bg-violet-700 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {busy === "AI 分析中" ? "AI 分析中…" : "🤖 AI 分析（推荐）"}
        </button>
        <button
          onClick={onCreate}
          disabled={busy !== null}
          className="rounded-md border border-slate-300 bg-white px-4 py-2 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-50"
        >
          手动创建空评价
        </button>
      </div>
    </div>
  );
}

// ── 详情视图 ──────────────────────────────────────

function DetailView({
  ev,
  busy,
  editOpen,
  editDir,
  editReasoning,
  setEditDir,
  setEditReasoning,
  setEditOpen,
  onConfirm,
  canConfirm,
  onReject,
  canReject,
  onSaveEdit,
  onWithdraw,
  canWithdraw,
  onReactivate,
  canReactivate,
  onRunAi,
  canRunAi,
  isHypothesisWithdrawn,
}: {
  ev: EvaluationResponse;
  busy: string | null;
  editOpen: boolean;
  editDir: EvaluationDirection;
  editReasoning: string;
  setEditDir: (d: EvaluationDirection) => void;
  setEditReasoning: (s: string) => void;
  setEditOpen: (b: boolean) => void;
  onConfirm: () => void;
  canConfirm: boolean;
  onReject: () => void;
  canReject: boolean;
  onSaveEdit: () => void;
  onWithdraw: () => void;
  canWithdraw: boolean;
  onReactivate: () => void;
  canReactivate: boolean;
  onRunAi: () => void;
  canRunAi: boolean;
  isHypothesisWithdrawn: boolean;
}) {
  const badge = statusBadge(ev.status);
  return (
    <div>
      {/* 当前状态条 */}
      <div className="mb-3 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span
            className={
              "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium " +
              badge.cls
            }
          >
            ● {badge.label}
          </span>
          {ev.status !== "withdrawn" && (
            <span className="text-[11px] text-slate-400">
              更新于 {new Date(ev.updated_at).toLocaleString()}
            </span>
          )}
        </div>
      </div>

      {/* S2 P3：withdrawn Hypothesis → 只读提示 */}
      {isHypothesisWithdrawn && (
        <div className="mb-3 rounded-md border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-700">
          <div className="mb-1 font-medium">
            该假设已撤回，关联评价处于只读状态
          </div>
          可以查看历史评价和 History，但不能编辑/确认/拒绝/撤回/重新激活。
          重新激活假设后方可修改。
        </div>
      )}

      {/* AI 建议区 */}
      <section className="mb-3 rounded-lg border border-violet-200 bg-violet-50/60 p-4">
        <div className="mb-2 flex items-center gap-2">
          <span className="inline-flex items-center gap-1 rounded-full bg-violet-200/80 px-2 py-0.5 text-xs font-medium text-violet-800">
            🤖 AI 建议（仅供参考）
          </span>
          {ev.current_ai_direction && (
            <span
              className={
                "rounded px-2 py-0.5 text-xs " +
                directionBadge(ev.current_ai_direction)
              }
            >
              方向：{directionLabel(ev.current_ai_direction)}
            </span>
          )}
          {ev.current_ai_confidence !== null &&
            ev.current_ai_confidence !== undefined && (
              <span className="text-[11px] text-violet-600">
                置信度 {(ev.current_ai_confidence * 100).toFixed(0)}%
              </span>
            )}
        </div>

        {ev.current_ai_reasoning ? (
          <p className="mb-2 whitespace-pre-wrap text-sm leading-relaxed text-violet-900">
            {ev.current_ai_reasoning}
          </p>
        ) : canRunAi ? (
          <div className="mb-2">
            <p className="mb-2 text-sm text-slate-400">
              还没有 AI 分析结果，可以点击下方按钮触发 AI 分析。
            </p>
            <button
              onClick={onRunAi}
              disabled={busy !== null}
              className="rounded-md bg-violet-600 px-4 py-2 text-sm font-medium text-white shadow-sm hover:bg-violet-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {busy === "AI 分析中" ? "AI 分析中…" : "🤖 AI 分析（推荐）"}
            </button>
          </div>
        ) : (
          <p className="mb-2 text-sm text-slate-400">
            还没有 AI 分析结果。
          </p>
        )}

        {ev.current_ai_key_points &&
          ev.current_ai_key_points.length > 0 && (
            <div className="mb-1">
              <div className="text-[11px] font-medium text-violet-700">
                关键依据
              </div>
              <ul className="list-disc space-y-0.5 pl-5 text-xs text-violet-800">
                {ev.current_ai_key_points.map((kp, i) => (
                  <li key={i}>{kp}</li>
                ))}
              </ul>
            </div>
          )}
      </section>

      {/* 正式评价区 */}
      <section className="mb-3 rounded-lg border border-slate-300 bg-white p-4">
        <div className="mb-3 flex items-center gap-2">
          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-xs font-medium text-emerald-800">
            👤 正式评价（由您确认）
          </span>
        </div>

        {ev.status === "withdrawn" ? (
          <div className="rounded bg-zinc-50 px-3 py-2 text-xs text-zinc-500">
            此评价已撤回，不参与当前汇总。
          </div>
        ) : ev.status === "user_confirmed" && ev.user_direction ? (
          <div className="space-y-2">
            <div className="flex items-center gap-2">
              <span className="text-xs text-slate-500">当前方向：</span>
              <span
                className={
                  "rounded px-2 py-0.5 text-sm font-medium " +
                  directionBadge(ev.user_direction)
                }
              >
                {directionLabel(ev.user_direction)}
              </span>
            </div>
            {ev.user_reasoning && (
              <div className="rounded bg-slate-50 px-3 py-2 text-sm text-slate-700">
                {ev.user_reasoning}
              </div>
            )}
            {ev.user_confirmed_at && (
              <div className="text-[11px] text-slate-400">
                确认于 {new Date(ev.user_confirmed_at).toLocaleString()}
              </div>
            )}
          </div>
        ) : (
          <div className="rounded bg-slate-50 px-3 py-2 text-xs text-slate-500">
            还没有正式评价。可一键确认 AI 建议，或手动编辑。
          </div>
        )}

        {/* 一键确认 — withdrawn Hypothesis 隐藏全部修改入口（S2 P3）*/}
        {!editOpen &&
          ev.status !== "withdrawn" &&
          !isHypothesisWithdrawn && (
            <div className="mt-3 flex flex-wrap gap-2">
              <button
                onClick={onConfirm}
                disabled={!canConfirm || busy !== null}
                className="rounded-md bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-50"
                title={canConfirm ? "将 AI 建议采纳为正式评价" : "当前没有可确认的 AI 建议"}
              >
                ✓ 一键确认 AI 建议
              </button>
              <button
                onClick={() => {
                  setEditOpen(true);
                  setEditDir(
                    ev.user_direction ?? ev.current_ai_direction ?? "support",
                  );
                  setEditReasoning(ev.user_reasoning ?? "");
                }}
                disabled={busy !== null}
                className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                ✎ 手动编辑正式评价
              </button>
            </div>
          )}

        {/* 手动编辑表单 — withdrawn Hypothesis 强制关闭 */}
        {editOpen && !isHypothesisWithdrawn && (
          <div className="mt-3 space-y-3 rounded border border-slate-200 bg-slate-50 p-3">
            <div>
              <div className="mb-1 text-xs font-medium text-slate-600">
                评价方向
              </div>
              <div className="flex gap-1">
                {DIR_OPTIONS.map((d) => (
                  <button
                    key={d}
                    onClick={() => setEditDir(d)}
                    className={
                      "rounded px-3 py-1 text-xs transition " +
                      (editDir === d
                        ? "bg-slate-800 text-white"
                        : "bg-white text-slate-600 hover:bg-slate-100")
                    }
                  >
                    {directionLabel(d)}
                  </button>
                ))}
              </div>
            </div>
            <div>
              <div className="mb-1 text-xs font-medium text-slate-600">
                评价理由
              </div>
              <textarea
                value={editReasoning}
                onChange={(e) => setEditReasoning(e.target.value)}
                rows={4}
                className="w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-sm focus:border-sky-400 focus:outline-none"
                placeholder="说明此证据为何支持/反驳该假设…"
              />
            </div>
            <div className="flex gap-2">
              <button
                onClick={onSaveEdit}
                disabled={busy !== null}
                className="rounded-md bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
              >
                {busy === "保存中" ? "保存中…" : "保存评价"}
              </button>
              <button
                onClick={() => setEditOpen(false)}
                disabled={busy !== null}
                className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-50 disabled:opacity-50"
              >
                取消
              </button>
            </div>
          </div>
        )}
      </section>

      {/* 危险操作区 */}
      <section className="mb-3 rounded-lg border border-slate-200 bg-slate-50 p-3">
        <div className="mb-2 text-xs font-semibold text-slate-500">
          其他操作
        </div>
        <div className="flex flex-wrap gap-2">
          {canReject && (
            <button
              onClick={onReject}
              disabled={busy !== null}
              className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 disabled:opacity-50"
              title="拒绝 AI 建议不删除 AI 原始记录，仅清空正式评价"
            >
              ✗ 拒绝 AI 建议
            </button>
          )}
          {canWithdraw && (
            <button
              onClick={onWithdraw}
              disabled={busy !== null}
              className="rounded-md border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs text-amber-700 hover:bg-amber-100 disabled:opacity-50"
            >
              ⛔ 撤回此评价（不删除历史）
            </button>
          )}
          {canReactivate && (
            <button
              onClick={onReactivate}
              disabled={busy !== null}
              className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-xs text-emerald-700 hover:bg-emerald-100 disabled:opacity-50"
              title="同三元组若已有其他 active 评价会返回 409"
            >
              ↺ 重新激活
            </button>
          )}
        </div>
      </section>
    </div>
  );
}

// ── History 折叠区 ──────────────────────────────────

const ACTION_LABELS: Record<string, string> = {
  linked: "创建（空）",
  ai_analyzed: "AI 分析",
  ai_reactivated: "AI 重新分析",
  user_confirmed: "用户确认 AI 建议",
  user_modified: "用户手动编辑",
  user_withdrawn: "用户撤回",
  user_rejected: "用户拒绝 AI 建议",
  evidence_deleted: "Evidence 被软删",
};

function HistoryBlock({
  open,
  setOpen,
  loading,
  error,
  items,
}: {
  open: boolean;
  setOpen: (b: boolean) => void;
  loading: boolean;
  error: string | null;
  items: EvaluationHistoryItem[];
}) {
  return (
    <section className="mt-4 rounded-lg border border-slate-200 bg-white">
      <button
        onClick={() => setOpen(!open)}
        className="flex w-full items-center justify-between px-4 py-2.5 text-xs font-semibold text-slate-500 hover:bg-slate-50"
      >
        <span>📜 历史操作（{items.length} 条）</span>
        <span className="text-slate-400">{open ? "收起 ▲" : "展开 ▼"}</span>
      </button>
      {open && (
        <div className="border-t border-slate-200 px-4 py-3">
          {loading && (
            <div className="text-xs text-slate-400">加载中…</div>
          )}
          {error && (
            <div className="rounded bg-rose-50 px-2 py-1 text-xs text-rose-600">
              {error}
            </div>
          )}
          {!loading && !error && items.length === 0 && (
            <div className="text-xs text-slate-400">暂无历史记录</div>
          )}
          {!loading && !error && items.length > 0 && (
            <ul className="space-y-2">
              {items.map((h) => (
                <li
                  key={h.id}
                  className="rounded border border-slate-100 bg-slate-50 px-3 py-2"
                >
                  <div className="mb-1 flex items-center gap-2">
                    <span className="inline-flex rounded bg-slate-200 px-1.5 py-0.5 text-[10px] font-medium text-slate-700">
                      {ACTION_LABELS[h.action] ?? h.action}
                    </span>
                    <span className="text-[11px] text-slate-400">
                      {new Date(h.created_at).toLocaleString()}
                    </span>
                  </div>
                  {h.previous_status !== h.new_status && (
                    <div className="text-[11px] text-slate-600">
                      状态: <s className="text-slate-400">{h.previous_status ?? "—"}</s>
                      <span className="mx-1">→</span>
                      <span className="font-medium">{h.new_status ?? "—"}</span>
                    </div>
                  )}
                  {h.previous_ai_direction !== h.new_ai_direction && (
                    <div className="text-[11px] text-slate-600">
                      AI 方向: {h.previous_ai_direction ?? "—"} → {h.new_ai_direction ?? "—"}
                    </div>
                  )}
                  {h.previous_user_direction !== h.new_user_direction && (
                    <div className="text-[11px] text-slate-600">
                      用户方向: {h.previous_user_direction ?? "—"} → {h.new_user_direction ?? "—"}
                    </div>
                  )}
                  {h.previous_ai_confidence !== null &&
                    h.previous_ai_confidence !== undefined &&
                    h.new_ai_confidence !== null &&
                    h.new_ai_confidence !== undefined &&
                    h.previous_ai_confidence !== h.new_ai_confidence && (
                      <div className="text-[11px] text-slate-600">
                        置信度: {(h.previous_ai_confidence * 100).toFixed(0)}% → {(h.new_ai_confidence * 100).toFixed(0)}%
                      </div>
                    )}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
