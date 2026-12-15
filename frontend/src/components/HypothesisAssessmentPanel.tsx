import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { ChallengeResponse } from "../types/project";
import type {
  AssessmentCreatePayload,
  HypothesisConclusion,
} from "../types/assessment";
import {
  CONCLUSION_BADGE,
  CONCLUSION_LABEL,
  BASIS_STATUS_LABEL,
} from "../types/assessment";
import AssessmentAIDraftPanel from "./AssessmentAIDraftPanel";
import ArchiveViewer from "./ArchiveViewer";

interface Props {
  challengeId: number;
  hypotheses: ChallengeResponse["hypotheses"];
  activeHypothesisIdx: number | null;
  refreshTick?: number;
  onRefresh?: () => void;
}

type TabMode = "manual" | "ai_draft";

const CONCLUSION_OPTIONS: HypothesisConclusion[] = [
  "supported",
  "partially_supported",
  "not_yet_supported",
  "insufficient_evidence",
];

const BASIS_OPTIONS = [
  { value: "sufficient_evidence", label: "依据充分" },
  { value: "partial_evidence", label: "依据部分" },
  { value: "evidence_gap", label: "存在缺口" },
  { value: "no_basis", label: "无明确依据" },
];

export default function HypothesisAssessmentPanel({
  challengeId,
  hypotheses,
  activeHypothesisIdx,
  refreshTick = 0,
  onRefresh,
}: Props) {
  // 当前选中的 hypothesis 对象
  const activeHypothesis =
    activeHypothesisIdx !== null ? hypotheses[activeHypothesisIdx] : null;
  const isWithdrawn = activeHypothesis?.status === "withdrawn";

  // 当前 Assessment 状态（从后端拉 /current）
  const [hasAssessment, setHasAssessment] = useState(false);
  const [isStale, setIsStale] = useState(false);
  const [assessmentConclusion, setAssessmentConclusion] =
    useState<string | null>(null);
  const [assessmentReasoning, setAssessmentReasoning] =
    useState<string>("");
  const [loadingAssessment, setLoadingAssessment] = useState(false);

  // Tab 模式
  const [tab, setTab] = useState<TabMode>("manual");

  // 手动审查表单状态
  const [manualConclusion, setManualConclusion] =
    useState<HypothesisConclusion>("insufficient_evidence");
  const [manualReasoning, setManualReasoning] = useState("");
  const [manualBasisStatus, setManualBasisStatus] = useState<string | null>(null);
  const [manualBasisDetail, setManualBasisDetail] = useState("");
  const [manualSubmitting, setManualSubmitting] = useState(false);
  const [manualError, setManualError] = useState<string | null>(null);
  const [manualSuccess, setManualSuccess] = useState(false);

  // Scope Preview（formal + background 分桶）
  const [scopePreview, setScopePreview] = useState<any>(null);

  // History
  const [historyList, setHistoryList] = useState<any[]>([]);
  const [showArchiveId, setShowArchiveId] = useState<number | null>(null);
  const [archiveContent, setArchiveContent] = useState<string | null>(null);
  const [archiveLoading, setArchiveLoading] = useState(false);
  // 探测每条 History 对应的 assessment 是否有 archive_snapshot
  const [archiveExistsMap, setArchiveExistsMap] = useState<
    Record<number, boolean | null>
  >({});
  const [archiveProbeErr, setArchiveProbeErr] = useState<
    Record<number, string>
  >({});

  // 文字修订 Modal（P7.1 / P7.7）
  const [showTextRev, setShowTextRev] = useState(false);
  const [textRevDraft, setTextRevDraft] = useState("");
  const [textRevSubmitting, setTextRevSubmitting] = useState(false);
  const [textRevErr, setTextRevErr] = useState<string | null>(null);
  const [textRevSuccess, setTextRevSuccess] = useState(false);

  // 每次切换 hypothesis 或 refreshTick 变化 → 重新拉 Assessment + Scope + History
  useEffect(() => {
    setHasAssessment(false);
    setIsStale(false);
    setAssessmentConclusion(null);
    setManualSuccess(false);
    setManualError(null);
    setScopePreview(null);
    setHistoryList([]);
    setShowArchiveId(null);
    setArchiveContent(null);
    setArchiveExistsMap({});
    setArchiveProbeErr({});
    setArchiveLoading(false);
    setShowTextRev(false);
    setTextRevErr(null);
    setTextRevSuccess(false);

    if (activeHypothesisIdx === null || !activeHypothesis || isWithdrawn) return;

    let cancelled = false;
    setLoadingAssessment(true);
    api
      .getCurrentAssessment(challengeId, activeHypothesisIdx)
      .then((data: any) => {
        if (cancelled) return;
        setHasAssessment(true);
        setIsStale(!!data?.is_stale);
        setAssessmentConclusion(data?.conclusion ?? null);
        setAssessmentReasoning(data?.conclusion_reasoning ?? "");
      })
      .catch((err: any) => {
        if (cancelled) return;
        if (err?.status === 404) {
          setHasAssessment(false);
        } else {
          console.warn("fetch current assessment failed", err);
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingAssessment(false);
      });

    // Scope Preview（只读）
    api
      .getAssessmentScope(challengeId, activeHypothesisIdx)
      .then((data: any) => {
        if (!cancelled) setScopePreview(data);
      })
      .catch(() => { /* 静默 */ });

    // History
    api
      .getAssessmentHistory(challengeId, activeHypothesisIdx)
      .then(async (data: any) => {
        const list = Array.isArray(data) ? data : [];
        if (cancelled) return;
        setHistoryList(list);

        // 并行探测每条 History 对应 assessment 是否有 archive_snapshot
        const uniqueAssessmentIds = Array.from(
          new Set(list.map((h: any) => h.assessment_id).filter(Boolean)),
        ) as number[];
        const existsMap: Record<number, boolean> = {};
        const errMap: Record<number, string> = {};
        await Promise.all(
          uniqueAssessmentIds.map(async (aid) => {
            try {
              const assessment: any = await api.getAssessmentByID(
                challengeId,
                activeHypothesisIdx,
                aid,
              );
              const snap = assessment?.archive_snapshot;
              existsMap[aid] = !!snap && typeof snap === "string";
            } catch (e: any) {
              const status = e?.status ?? 0;
              if (status === 404) {
                existsMap[aid] = false;
              } else {
                errMap[aid] = "归档探测加载失败";
              }
            }
          }),
        );
        if (cancelled) return;
        setArchiveExistsMap(existsMap);
        setArchiveProbeErr(errMap);
      })
      .catch(() => { /* 静默 */ });

    return () => {
      cancelled = true;
    };
  }, [challengeId, activeHypothesisIdx, refreshTick]);

  // ===== 手动审查提交 =====
  const handleManualSubmit = async () => {
    if (activeHypothesisIdx === null) return;
    if (!manualReasoning.trim()) {
      setManualError("结论理由不能为空");
      return;
    }

    setManualSubmitting(true);
    setManualError(null);
    setManualSuccess(false);

    const payload: AssessmentCreatePayload = {
      conclusion: manualConclusion,
      conclusion_reasoning: manualReasoning,
      basis_status: (manualBasisStatus as any) ?? null,
      basis_status_detail: manualBasisDetail || null,
      submission_mode: "manual",
      // 故意不带 draft_hash
    };

    try {
      if (hasAssessment) {
        // 走 re-judge（新版本）
        await api.reJudgedAssessment(challengeId, activeHypothesisIdx, {
          ...payload,
          reason: "[手动审查] 基于当前 Scope 重新审查",
        });
      } else {
        await api.createAssessment(challengeId, activeHypothesisIdx, payload);
      }
      setManualSuccess(true);
      onRefresh?.();
      // 重置表单
      setManualConclusion("insufficient_evidence");
      setManualReasoning("");
      setManualBasisStatus(null);
      setManualBasisDetail("");
    } catch (e: unknown) {
      const apiErr = e as { status?: number; message?: string };
      if (apiErr?.status === 403) {
        setManualError("操作被拒绝（403）。可能原因：假设已撤回或审查已过期需要完整重新审查。");
      } else {
        const msg = e instanceof Error ? e.message : "提交失败";
        setManualError(msg);
      }
    } finally {
      setManualSubmitting(false);
    }
  };

  // ===== 文字修订提交（P7.1 / P7.7）=====
  const canTextRev = hasAssessment && !isStale && !isWithdrawn;

  const openTextRev = () => {
    if (!canTextRev) return;
    setTextRevDraft(assessmentReasoning || "");
    setTextRevErr(null);
    setTextRevSuccess(false);
    setShowTextRev(true);
  };

  const handleTextRevSubmit = async () => {
    if (activeHypothesisIdx === null) return;
    const trimmed = textRevDraft.trim();
    if (!trimmed) {
      setTextRevErr("修订理由不能为空。");
      return;
    }
    if (trimmed === assessmentReasoning.trim()) {
      setTextRevErr("修订内容与当前审查理由相同，请修改后再提交。");
      return;
    }
    setTextRevSubmitting(true);
    setTextRevErr(null);
    try {
      // 只发送 conclusion_reasoning + reason；不发送 basis_status_detail（P7 规则）
      await api.textRevisionAssessment(challengeId, activeHypothesisIdx, {
        conclusion_reasoning: trimmed,
        reason: "前端「文字修订」入口提交",
      });
      setTextRevSuccess(true);
      // 刷新 current Assessment + History（已有 useEffect 监听 refreshTick / onRefresh）
      onRefresh?.();
      // 1.2 秒后关闭 Modal
      setTimeout(() => {
        setShowTextRev(false);
        setTextRevSuccess(false);
      }, 1200);
    } catch (e: unknown) {
      const apiErr = e as { status?: number; message?: string };
      if (apiErr?.status === 400) {
        setTextRevErr("修订理由与当前内容相同，请修改后再提交。");
      } else if (apiErr?.status === 403) {
        setTextRevErr(
          "提交被拒绝（403）。可能原因：假设已撤回或审查已过期（Stale）。",
        );
      } else if (apiErr?.status === 404) {
        setTextRevErr("当前没有可修订的正式审查记录。");
      } else if (apiErr?.status === 409) {
        setTextRevErr("数据已变化，请先刷新页面后重试。");
      } else {
        const msg = e instanceof Error ? e.message : "提交失败";
        setTextRevErr(msg);
      }
    } finally {
      setTextRevSubmitting(false);
    }
  };

  // ===== 未选择 Hypothesis =====
  if (activeHypothesisIdx === null) {
    return (
      <div className="rounded-xl border-2 border-dashed border-slate-200 bg-white p-8 text-center">
        <div className="text-3xl mb-2">🎯</div>
        <div className="text-sm font-semibold text-slate-700 mb-1">
          选择一个 Hypothesis 开始审查
        </div>
        <div className="text-xs text-slate-500">
          在上方"创业假设拆解"中点击任意活跃的 Hypothesis 卡片，进入 AI 辅助或纯手动审查。
        </div>
      </div>
    );
  }

  if (!activeHypothesis) {
    return (
      <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
        ⚠️ 选中的 Hypothesis #{activeHypothesisIdx} 不存在。
      </div>
    );
  }

  if (isWithdrawn) {
    return (
      <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-500">
        🚫 Hypothesis #{activeHypothesisIdx + 1} 已撤回，无法进行审查。如需恢复请先执行 reactivate。
      </div>
    );
  }

  // ===== 已选中 —— 渲染审查面板 =====
  const hypoIdx = activeHypothesisIdx;

  return (
    <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
      {/* 头部：当前 Hypothesis + Assessment 状态 */}
      <div className="px-5 py-4 border-b border-slate-200 bg-gradient-to-r from-slate-50 to-white">
        <div className="flex items-start justify-between gap-4 flex-wrap">
          <div className="min-w-0 flex-1">
            <div className="text-[11px] font-medium uppercase tracking-wide text-slate-400 mb-1">
              当前审查对象
            </div>
            <div className="text-sm font-semibold text-slate-900 leading-snug truncate">
              H{hypoIdx + 1}. {activeHypothesis.content}
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {loadingAssessment && (
              <span className="text-[11px] text-slate-400">加载状态…</span>
            )}
            {!loadingAssessment && hasAssessment && (
              <>
                {isStale ? (
                  <span className="text-[11px] px-2 py-1 rounded-full bg-amber-100 text-amber-700 font-medium">
                    ⚠️ 已过期 — 需要重新审查
                  </span>
                ) : (
                  <span
                    className={`text-[11px] px-2 py-1 rounded-full font-medium ${
                      CONCLUSION_BADGE[
                        (assessmentConclusion as HypothesisConclusion) ??
                          "insufficient_evidence"
                      ] ?? "bg-slate-100 text-slate-600"
                    }`}
                  >
                    ✅ 已有 Assessment:{" "}
                    {CONCLUSION_LABEL[
                      (assessmentConclusion as HypothesisConclusion) ??
                        "insufficient_evidence"
                    ] ?? assessmentConclusion}
                  </span>
                )}
              </>
            )}
            {!loadingAssessment && !hasAssessment && (
              <span className="text-[11px] px-2 py-1 rounded-full bg-slate-100 text-slate-600 font-medium">
                尚未审查
              </span>
            )}
          </div>
        </div>
      </div>

      {/* Tab 切换 */}
      <div className="flex border-b border-slate-200">
        <TabButton
          active={tab === "manual"}
          onClick={() => setTab("manual")}
          label="✍️ 纯手动审查"
        />
        <TabButton
          active={tab === "ai_draft"}
          onClick={() => setTab("ai_draft")}
          label="🤖 AI 辅助草案"
        />
      </div>

      {/* Tab 内容 */}
      {tab === "manual" && (
        <div className="p-5 space-y-4">
          {/* Scope 明细（formal + background 分桶展示） */}
          {scopePreview && !scopePreview.scope_is_empty && (
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-4">
              <div className="flex items-center gap-2 mb-2">
                <span className="text-xs font-semibold text-slate-700">🔍 当前自动 Scope</span>
                <span className="text-[10px] text-slate-400">后端自动计算 · 只读</span>
              </div>
              {/* 正式评价依据 */}
              {scopePreview.formal_evidences?.length > 0 && (
                <div className="mb-2">
                  <div className="text-[11px] font-semibold text-indigo-700 mb-1">
                    ✅ 正式评价依据（{scopePreview.formal_evidences.length} 条 Evidence）
                  </div>
                  {scopePreview.formal_evidences.map((fe: any) => (
                    <div key={fe.evidence_id} className="ml-2 mb-1.5">
                      <div className="text-xs text-slate-700 font-medium">
                        {fe.evidence_name}
                        {fe.evidence_type && (
                          <span className="ml-1 text-[10px] text-slate-400">
                            [{fe.evidence_type}]
                          </span>
                        )}
                      </div>
                      {fe.formal_evaluations?.map((ev: any) => (
                        <div
                          key={ev.evaluation_id}
                          className="ml-3 text-[11px] text-slate-600"
                        >
                          <span
                            className={`inline-block px-1.5 py-0.5 rounded text-[10px] font-medium mr-1 ${
                              ev.user_direction === "support"
                                ? "bg-green-100 text-green-700"
                                : ev.user_direction === "contradict"
                                ? "bg-red-100 text-red-700"
                                : "bg-slate-100 text-slate-600"
                            }`}
                          >
                            {ev.user_direction}
                          </span>
                          {ev.user_reasoning || "（无理由）"}
                        </div>
                      ))}
                    </div>
                  ))}
                </div>
              )}
              {/* 背景材料 */}
              {scopePreview.background_evidences?.length > 0 && (
                <div>
                  <div className="text-[11px] font-semibold text-slate-500 mb-1">
                    📎 背景材料（{scopePreview.background_evidences.length} 条，无正式确认评价）
                  </div>
                  {scopePreview.background_evidences.map((be: any) => (
                    <div key={be.evidence_id} className="ml-2 text-[11px] text-slate-500">
                      • {be.evidence_name}
                      {be.evidence_type && (
                        <span className="text-slate-400"> [{be.evidence_type}]</span>
                      )}
                    </div>
                  ))}
                  <div className="text-[10px] text-amber-600 mt-1">
                    ⚠️ 背景材料不作为正式审查方向依据
                  </div>
                </div>
              )}
            </div>
          )}

          {scopePreview?.scope_is_empty && (
            <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-700">
              ⚠️ 当前假设的审查依据范围为空（无有效证据）。
            </div>
          )}

          {/* Stale 保护提示 */}
          {isStale && (
            <div className="bg-amber-50 border border-amber-200 rounded-lg px-4 py-2.5 text-xs text-amber-800">
              ⚠️ 当前审查已过期。文字修订入口已锁定，提交将走完整重新审查流程生成新版本。
            </div>
          )}

          {/* 已成功提交提示 */}
          {manualSuccess && (
            <div className="bg-green-50 border border-green-200 rounded-lg px-4 py-2.5 text-xs text-green-700">
              ✅ Assessment 提交成功！{hasAssessment ? "（新版本已生效）" : "（首版已创建）"}
            </div>
          )}

          {/* 错误提示 */}
          {manualError && (
            <div className="bg-red-50 border border-red-200 rounded-lg px-4 py-2.5 text-xs text-red-700">
              ❌ {manualError}
            </div>
          )}

          {/* 结论选择 */}
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-2">
              审查结论
            </label>
            <div className="flex flex-wrap gap-2">
              {CONCLUSION_OPTIONS.map((opt) => {
                const selected = manualConclusion === opt;
                return (
                  <button
                    key={opt}
                    type="button"
                    onClick={() => setManualConclusion(opt)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-medium border transition-all ${
                      selected
                        ? `${CONCLUSION_BADGE[opt]} border-current ring-2 ring-offset-1 ring-indigo-300`
                        : "bg-white text-slate-600 border-slate-200 hover:bg-slate-50"
                    }`}
                  >
                    {CONCLUSION_LABEL[opt]}
                  </button>
                );
              })}
            </div>
          </div>

          {/* 结论理由 */}
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-2">
              结论理由 <span className="text-red-500">*</span>
            </label>
            <textarea
              value={manualReasoning}
              onChange={(e) => setManualReasoning(e.target.value)}
              rows={4}
              className="w-full text-sm border border-slate-200 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-indigo-300"
              placeholder="解释为什么得出这个结论（引用证据和证据评价）..."
            />
          </div>

          {/* 依据状态 */}
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-2">
              依据状态（独立于正式结论）
            </label>
            <select
              value={manualBasisStatus ?? ""}
              onChange={(e) =>
                setManualBasisStatus(e.target.value || null)
              }
              className="w-full text-sm border border-slate-200 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-indigo-300"
            >
              <option value="">— 不指定 —</option>
              {BASIS_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
            {manualBasisStatus && (
              <div className="mt-1 text-[11px] text-slate-500">
                选择的依据状态：
                <span className="ml-1 font-medium text-violet-700">
                  {BASIS_STATUS_LABEL[manualBasisStatus as keyof typeof BASIS_STATUS_LABEL]}
                </span>
              </div>
            )}
          </div>

          {/* 依据状态说明 */}
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-2">
              依据状态说明（可选）
            </label>
            <textarea
              value={manualBasisDetail}
              onChange={(e) => setManualBasisDetail(e.target.value)}
              rows={2}
              className="w-full text-sm border border-slate-200 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-indigo-300"
              placeholder="补充说明依据充足/部分/缺口的原因..."
            />
          </div>

          {/* 提交按钮 + submission_mode 标识 + 文字修订入口 */}
          <div className="flex items-center justify-between pt-2 gap-2 flex-wrap">
            <div className="text-[11px] text-slate-500">
              submission_mode:{" "}
              <code className="font-mono bg-slate-100 px-1 rounded">manual</code>
              <span className="ml-2 text-slate-400">
                · 不携带 draft_hash
              </span>
            </div>
            <div className="flex items-center gap-2">
              {/* 文字修订入口 —— 已有 Assessment 且非 Stale 且非 withdrawn */}
              {canTextRev && (
                <button
                  type="button"
                  onClick={openTextRev}
                  className="px-3 py-2 text-xs font-medium text-slate-600 bg-white border border-slate-300 rounded-lg hover:bg-slate-50 hover:text-slate-800 transition-colors"
                  title="只修订审查理由文字，不改变结论、依据状态或 Scope"
                >
                  ✏️ 修订审查理由（纯文字）
                </button>
              )}
              {hasAssessment && !canTextRev && (
                <button
                  type="button"
                  disabled
                  title={
                    isStale
                      ? "审查已过期（Stale），需要先完整重新审查"
                      : "假设已撤回，无法修订"
                  }
                  className="px-3 py-2 text-xs font-medium text-slate-400 bg-slate-100 border border-slate-200 rounded-lg cursor-not-allowed"
                >
                  ✏️ 修订审查理由（已锁定）
                </button>
              )}
              <button
                type="button"
                onClick={handleManualSubmit}
                disabled={manualSubmitting}
                className="px-4 py-2 text-xs font-semibold text-white bg-indigo-600 rounded-lg hover:bg-indigo-700 disabled:bg-slate-300 disabled:cursor-not-allowed"
              >
                {manualSubmitting
                  ? "提交中…"
                  : hasAssessment
                    ? "提交新版本（re-judge）"
                    : "正式提交 Assessment"}
              </button>
            </div>
          </div>
        </div>
      )}

      {tab === "ai_draft" && (
        <div className="p-5 space-y-4">
          {/* Scope 明细（共享手动 Tab 的同一份 scopePreview state）*/}
          {scopePreview && !scopePreview.scope_is_empty && (
            <div className="rounded-lg border border-indigo-200 bg-indigo-50 p-4">
              <div className="flex items-center gap-2 mb-2">
                <span className="text-xs font-semibold text-indigo-700">🔍 当前自动 Scope（与手动审查共用）</span>
                <span className="text-[10px] text-indigo-400">后端自动计算 · 只读</span>
              </div>
              {scopePreview.formal_evidences?.length > 0 && (
                <div className="mb-2">
                  <div className="text-[11px] font-semibold text-indigo-700 mb-1">
                    ✅ 正式评价依据（{scopePreview.formal_evidences.length} 条 Evidence）
                  </div>
                  {scopePreview.formal_evidences.map((fe: any) => (
                    <div key={fe.evidence_id} className="ml-2 mb-1.5">
                      <div className="text-xs text-slate-700 font-medium">
                        {fe.evidence_name}
                      </div>
                      {fe.formal_evaluations?.map((ev: any) => (
                        <div
                          key={ev.evaluation_id}
                          className="ml-3 text-[11px] text-slate-600"
                        >
                          <span
                            className={`inline-block px-1.5 py-0.5 rounded text-[10px] font-medium mr-1 ${
                              ev.user_direction === "support"
                                ? "bg-green-100 text-green-700"
                                : ev.user_direction === "contradict"
                                ? "bg-red-100 text-red-700"
                                : "bg-slate-100 text-slate-600"
                            }`}
                          >
                            {ev.user_direction}
                          </span>
                          {ev.user_reasoning || "（无理由）"}
                        </div>
                      ))}
                    </div>
                  ))}
                </div>
              )}
              {scopePreview.background_evidences?.length > 0 && (
                <div>
                  <div className="text-[11px] font-semibold text-slate-500 mb-1">
                    📎 背景材料（{scopePreview.background_evidences.length} 条，无正式确认评价）
                  </div>
                  {scopePreview.background_evidences.map((be: any) => (
                    <div key={be.evidence_id} className="ml-2 text-[11px] text-slate-500">
                      • {be.evidence_name}
                    </div>
                  ))}
                  <div className="text-[10px] text-amber-600 mt-1">
                    ⚠️ 背景材料不作为正式审查方向依据
                  </div>
                </div>
              )}
            </div>
          )}
          <AssessmentAIDraftPanel
            challengeId={challengeId}
            hypothesisIdx={hypoIdx}
            hypothesisContent={activeHypothesis.content}
            refreshTick={refreshTick}
            hasExistingAssessment={hasAssessment}
            isStale={isStale}
            onSubmitted={onRefresh}
          />
        </div>
      )}

      {/* === History 折叠面板（create / re_judged / text_revision）=== */}
      {historyList.length > 0 && (
        <div className="border-t border-slate-200 bg-slate-50/50 px-5 py-3">
          <details className="group">
            <summary className="cursor-pointer text-xs font-semibold text-slate-600 flex items-center gap-1.5 select-none">
              <span
                className="inline-block transition-transform group-open:rotate-90"
              >▶</span>
              📜 假设审查历史（{historyList.length} 条）
            </summary>
            <div className="mt-3 space-y-2">
              {historyList.map((h: any) => {
                const isTextRevision = h.action === "text_revision";
                const isReJudged = h.action === "re_judged";
                const actionBadge = isTextRevision
                  ? "bg-slate-100 text-slate-600"
                  : isReJudged
                  ? "bg-purple-100 text-purple-700"
                  : "bg-blue-100 text-blue-700";
                // 归档按钮文案和弹层标题随 action 区分
                const archiveLabel = isTextRevision
                  ? showArchiveId === h.assessment_id
                    ? "收起"
                    : "📦 查看原正式版本归档"
                  : isReJudged
                  ? showArchiveId === h.assessment_id
                    ? "收起"
                    : "📦 查看本次重新审查归档"
                  : showArchiveId === h.assessment_id
                  ? "收起"
                  : "📦 查看本次正式审查归档";
                // 只有探测确认存在 archive_snapshot 才显示按钮；加载失败时显示错误
                const hasArchiveProbeErr = !!archiveProbeErr[h.assessment_id];
                const showArchiveBtn = archiveExistsMap[h.assessment_id] === true;
                return (
                  <div
                    key={h.id}
                    className="bg-white rounded-lg border border-slate-200 px-3 py-2"
                  >
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2 text-xs">
                        <span
                          className={`px-1.5 py-0.5 rounded text-[10px] font-medium ${actionBadge}`}
                        >
                          {isTextRevision
                            ? "文字修订"
                            : isReJudged
                            ? "重新审查"
                            : "首次审查"}
                        </span>
                        <span className="text-slate-400">
                          {h.created_at?.slice(0, 19).replace("T", " ")}
                        </span>
                      </div>
                      {/* 归档入口：探测确认存在才显示；加载失败显示错误文字 */}
                      {hasArchiveProbeErr ? (
                        <span className="text-[10px] text-red-500">
                          {archiveProbeErr[h.assessment_id]}
                        </span>
                      ) : showArchiveBtn ? (
                        <button
                          type="button"
                          onClick={async () => {
                            if (showArchiveId === h.assessment_id) {
                              setShowArchiveId(null);
                              setArchiveContent(null);
                              return;
                            }
                            setShowArchiveId(h.assessment_id);
                            setArchiveLoading(true);
                            try {
                              const data: any = await api.getAssessmentByID(
                                challengeId,
                                hypoIdx,
                                h.assessment_id,
                              );
                              setArchiveContent(data?.archive_snapshot || null);
                            } catch {
                              setArchiveContent(null);
                            } finally {
                              setArchiveLoading(false);
                            }
                          }}
                          className="text-[10px] text-indigo-600 hover:text-indigo-700 font-medium"
                        >
                          {archiveLabel}
                        </button>
                      ) : null}
                    </div>
                    {/* 变更摘要 */}
                    {!isTextRevision && h.new_conclusion && (
                      <div className="text-[11px] text-slate-500 mt-1">
                        {h.previous_conclusion && (
                          <>
                            <span className="line-through text-slate-400">
                              {h.previous_conclusion}
                            </span>
                            {" → "}
                          </>
                        )}
                        <span className="font-medium text-slate-700">
                          {h.new_conclusion}
                        </span>
                        <span className="text-slate-400 ml-2">
                          · 本次提交形成新归档
                        </span>
                      </div>
                    )}
                    {isTextRevision && (
                      <div className="mt-1 space-y-1">
                        <div className="text-[10px] text-slate-500">
                          📝 仅修订结论理由；修订不生成新归档，下方查看的是修订前的原正式版本快照
                        </div>
                        {h.text_diff && (
                          <pre className="text-[10px] text-slate-600 whitespace-pre-wrap bg-slate-50 rounded p-2 border border-slate-200">
                            {h.text_diff}
                          </pre>
                        )}
                      </div>
                    )}
                    {/* Archive 弹层 —— 结构化展示 */}
                    {showArchiveId === h.assessment_id && (() => {
                      if (archiveLoading) {
                        return (
                          <div className="mt-2 rounded border border-indigo-200 bg-indigo-50 p-3">
                            <div className="text-[11px] text-slate-400 text-center py-2">
                              加载归档中…
                            </div>
                          </div>
                        );
                      }
                      if (!archiveContent) {
                        return (
                          <div className="mt-2 rounded border border-red-200 bg-red-50 p-3">
                            <div className="text-[11px] text-red-500 text-center py-2">
                              归档加载失败或不可用
                            </div>
                          </div>
                        );
                      }
                      let parsed: any = null;
                      try {
                        parsed = JSON.parse(archiveContent);
                      } catch {
                        parsed = null;
                      }
                      return (
                        <div className="mt-2">
                          <ArchiveViewer
                            snapshot={parsed}
                            actionType={h.action}
                            challengeLabel={`质询 #${challengeId}`}
                            hypothesisIndex={activeHypothesisIdx ?? undefined}
                          />
                        </div>
                      );
                    })()}
                  </div>
                );
              })}
            </div>
          </details>
        </div>
      )}

      {/* ===== 文字修订 Modal（P7.1 / P7.7）===== */}
      {showTextRev && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <div className="bg-white rounded-xl shadow-2xl w-full max-w-xl max-h-[80vh] overflow-auto">
            <div className="sticky top-0 bg-white px-5 py-3 border-b border-slate-200 flex items-center justify-between">
              <div>
                <div className="text-sm font-semibold text-slate-800">
                  ✏️ 修订审查理由（纯文字）
                </div>
                <div className="text-[11px] text-slate-500 mt-0.5">
                  本操作仅修正措辞，不更新 Scope、正式结论或依据状态。
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowTextRev(false)}
                className="text-slate-400 hover:text-slate-600 text-lg leading-none"
                aria-label="关闭"
              >
                ×
              </button>
            </div>

            <div className="px-5 py-4 space-y-3">
              {/* 锁定字段提示 */}
              <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-800">
                <div className="font-semibold mb-0.5">以下字段本次修订不修改：</div>
                <div className="flex flex-wrap gap-x-4 gap-y-0.5">
                  <span>• 正式审查结论</span>
                  <span>• 依据状态</span>
                  <span>• Scope 范围</span>
                  <span>• Evidence / Evaluation</span>
                </div>
                <div className="mt-1">
                  如需实质性改变，请使用"重新审查"入口。
                </div>
              </div>

              {/* 当前结论（只读展示） */}
              {assessmentConclusion && (
                <div>
                  <div className="text-[11px] text-slate-500 mb-1">
                    当前正式结论（锁定）
                  </div>
                  <span
                    className={`text-[11px] px-2 py-0.5 rounded border font-medium ${
                      CONCLUSION_BADGE[
                        assessmentConclusion as keyof typeof CONCLUSION_BADGE
                      ]
                    }`}
                  >
                    {CONCLUSION_LABEL[
                      assessmentConclusion as keyof typeof CONCLUSION_LABEL
                    ]}
                  </span>
                </div>
              )}

              {/* 修订理由（可编辑） */}
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                  修订后的审查理由 <span className="text-red-500">*</span>
                </label>
                <textarea
                  value={textRevDraft}
                  onChange={(e) => setTextRevDraft(e.target.value)}
                  rows={6}
                  className="w-full text-sm border border-slate-300 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-indigo-300"
                  placeholder="重新组织审查理由的措辞、修正错别字或调整表达..."
                />
              </div>

              {/* 错误 / 成功提示 */}
              {textRevErr && (
                <div className="text-[11px] text-red-600 bg-red-50 border border-red-200 rounded px-3 py-2">
                  ❌ {textRevErr}
                </div>
              )}
              {textRevSuccess && (
                <div className="text-[11px] text-green-700 bg-green-50 border border-green-200 rounded px-3 py-2">
                  ✅ 修订成功！History 已更新文字修订记录。
                </div>
              )}
            </div>

            <div className="sticky bottom-0 bg-white px-5 py-3 border-t border-slate-200 flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowTextRev(false)}
                disabled={textRevSubmitting}
                className="px-3 py-1.5 text-xs text-slate-600 rounded-lg border border-slate-300 hover:bg-slate-50 disabled:opacity-50"
              >
                取消
              </button>
              <button
                type="button"
                onClick={handleTextRevSubmit}
                disabled={textRevSubmitting}
                className="px-4 py-1.5 text-xs font-semibold text-white bg-indigo-600 rounded-lg hover:bg-indigo-700 disabled:bg-slate-300 disabled:cursor-not-allowed"
              >
                {textRevSubmitting ? "提交中…" : "提交修订"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function TabButton({
  active,
  onClick,
  label,
}: {
  active: boolean;
  onClick: () => void;
  label: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`flex-1 px-4 py-2.5 text-xs font-medium transition-colors ${
        active
          ? "text-indigo-700 bg-indigo-50/50 border-b-2 border-indigo-500"
          : "text-slate-600 hover:text-slate-900 hover:bg-slate-50"
      }`}
    >
      {label}
    </button>
  );
}
