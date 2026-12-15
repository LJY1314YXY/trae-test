import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type {
  AssessmentCreatePayload,
  AssessmentDraftOutput,
  HypothesisConclusion,
  EvidenceRef,
} from "../types/assessment";
import {
  CONCLUSION_BADGE,
  CONCLUSION_LABEL,
  BASIS_STATUS_LABEL,
} from "../types/assessment";

interface Props {
  challengeId: number;
  hypothesisIdx: number;
  hypothesisContent?: string;
  /** 外部驱动的刷新标记（撤回/恢复/确认后 +1） */
  refreshTick?: number;
  /** 当前是否已有正式 Assessment 存在 */
  hasExistingAssessment?: boolean;
  /** 是否 Stale（Stale 时禁止 text_revision，必须完整重新审查） */
  isStale?: boolean;
  /** 提交成功回调（通知父组件刷新 Assessment 显示） */
  onSubmitted?: () => void;
}

/** 六模块前端可编辑表单状态。 */
interface DraftFormState {
  suggested_conclusion: HypothesisConclusion;
  conclusion_reasoning_draft: string;
  basis_status_suggestion?: string | null;
  basis_status_detail_draft?: string | null;
  evidence_support_analysis: string;
  contradictions_and_weaknesses: string;
  follow_up_suggestions: string;
}

const CONCLUSION_OPTIONS: HypothesisConclusion[] = [
  "supported",
  "partially_supported",
  "not_yet_supported",
  "insufficient_evidence",
];

export default function AssessmentAIDraftPanel({
  challengeId,
  hypothesisIdx,
  hypothesisContent: _hypothesisContent,
  refreshTick = 0,
  hasExistingAssessment = false,
  isStale = false,
  onSubmitted,
}: Props) {
  const [draft, setDraft] = useState<AssessmentDraftOutput | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  /** 后端返回的 Hash（用于正式提交校验） */
  const [draftHash, setDraftHash] = useState<string | null>(null);

  /** 前端手动编辑后的表单状态 */
  const [formState, setFormState] = useState<DraftFormState | null>(null);

  /** 提交中状态 */
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitSuccess, setSubmitSuccess] = useState(false);

  /** 数据是否已变化（前端标记） */
  const [dataChanged, setDataChanged] = useState(false);

  /** 竞态保护 */
  const loadingRef = useRef(false);
  const requestIdRef = useRef(0);
  const activeRequestIdRef = useRef(0);

  // ===== 竞态保护核心：Challenge/Hypothesis 切换时彻底重置 =====
  useEffect(() => {
    activeRequestIdRef.current = 0;
    loadingRef.current = false;
    setDraft(null);
    setDraftHash(null);
    setFormState(null);
    setError(null);
    setSubmitError(null);
    setSubmitSuccess(false);
    setDataChanged(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [challengeId, hypothesisIdx]);

  // ===== refreshTick 变化 → 标记 stale（不自动调 AI） =====
  useEffect(() => {
    if (draft) setDataChanged(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshTick]);

  // ===== 手动生成 AI 草案 =====
  const handleGenerate = async () => {
    if (loadingRef.current) return;
    loadingRef.current = true;
    const reqId = ++requestIdRef.current;
    activeRequestIdRef.current = reqId;
    setLoading(true);
    setError(null);
    setSubmitError(null);
    setSubmitSuccess(false);
    setDataChanged(false);

    try {
      const result = await api.getAssessmentAIDraft(challengeId, hypothesisIdx);
      if (activeRequestIdRef.current !== reqId) return;
      setDraft(result);
      setDraftHash(result.input_snapshot_hash);
      // 同步表单状态（前端可编辑）
      setFormState({
        suggested_conclusion: result.suggested_conclusion,
        conclusion_reasoning_draft: result.conclusion_reasoning_draft,
        basis_status_suggestion: result.basis_status_suggestion ?? null,
        basis_status_detail_draft: result.basis_status_detail_draft ?? null,
        evidence_support_analysis: result.evidence_support_analysis,
        contradictions_and_weaknesses: result.contradictions_and_weaknesses,
        follow_up_suggestions: result.follow_up_suggestions,
      });
    } catch (e: unknown) {
      if (activeRequestIdRef.current !== reqId) return;
      const apiErr = e as { status?: number; message?: string };
      if (apiErr?.status === 504) {
        setError("AI 响应超时（504），请稍后重试。");
      } else if (apiErr?.status === 502) {
        setError(`AI 服务异常（502）：${apiErr.message ?? "请稍后重试"}`);
      } else {
        const msg = e instanceof Error ? e.message : "生成草案失败";
        setError(msg);
      }
    } finally {
      if (activeRequestIdRef.current === reqId) {
        setLoading(false);
        loadingRef.current = false;
      }
    }
  };

  // ===== 手动编辑同步 =====
  const updateForm = <K extends keyof DraftFormState>(
    key: K,
    value: DraftFormState[K],
  ) => {
    setFormState((prev) => (prev ? { ...prev, [key]: value } : prev));
  };

  // ===== 提交（ai_draft 模式）=====
  const handleSubmit = async () => {
    if (!draft || !formState || !draftHash) return;
    if (dataChanged || draft.data_changed_since_generation) {
      setSubmitError("数据已变化，请先重新生成 AI 草案。");
      return;
    }

    setSubmitting(true);
    setSubmitError(null);
    setSubmitSuccess(false);

    const isReJudge = hasExistingAssessment;
    const payload: AssessmentCreatePayload = {
      conclusion: formState.suggested_conclusion,
      conclusion_reasoning: formState.conclusion_reasoning_draft,
      basis_status: (formState.basis_status_suggestion as any) ?? null,
      basis_status_detail: formState.basis_status_detail_draft ?? null,
      submission_mode: "ai_draft",
      draft_hash: draftHash,
    };

    try {
      if (isReJudge) {
        await api.reJudgedAssessment(challengeId, hypothesisIdx, {
          ...payload,
          reason: "[AI 草案 V1 自动触发] 基于最新 Scope 重新审查",
        });
      } else {
        await api.createAssessment(challengeId, hypothesisIdx, payload);
      }
      setSubmitSuccess(true);
      // 提交成功后清除 AI 草案（不再可用）
      setDraft(null);
      setDraftHash(null);
      setFormState(null);
      onSubmitted?.();
    } catch (e: unknown) {
      const apiErr = e as { status?: number; message?: string };
      if (apiErr?.status === 409) {
        // Hash 不匹配 → 数据已变化
        setSubmitError(
          "数据在你编辑期间已发生变化（409）。请点击「重新生成」获取最新 AI 草案，或基于当前数据手动审查。",
        );
        setDataChanged(true);
      } else if (apiErr?.status === 400) {
        setSubmitError(`提交被拒绝（400）：${apiErr.message ?? "参数校验失败"}`);
      } else if (apiErr?.status === 403) {
        setSubmitError(
          "操作被拒绝（403）。Assessment 已进入 Stale 状态，必须走完整重新审查流程。",
        );
      } else {
        const msg = e instanceof Error ? e.message : "提交失败";
        setSubmitError(msg);
      }
    } finally {
      setSubmitting(false);
    }
  };

  // ===== 清除草案 =====
  const handleClear = () => {
    activeRequestIdRef.current = 0; // 使在途请求失效
    setDraft(null);
    setDraftHash(null);
    setFormState(null);
    setError(null);
    setSubmitError(null);
    setSubmitSuccess(false);
    setDataChanged(false);
  };

  // ===== 渲染 =====
  const scopeEmpty = draft?.scope_is_empty ?? false;
  const hasFormal = draft?.has_formal_evaluations ?? false;
  const isBackendFallback = draft?.conclusion_source === "backend_fallback";
  const canSubmit =
    !!draftHash && !dataChanged && !(draft?.data_changed_since_generation ?? false);

  return (
    <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
      {/* 标题栏 */}
      <div className="px-5 py-4 border-b border-slate-200 bg-gradient-to-r from-indigo-50 to-purple-50 flex items-center justify-between">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">
            🤖 AI 审查草案 V1
          </h3>
          <p className="text-xs text-slate-500 mt-0.5">
            对 Hypothesis #{hypothesisIdx} 基于当前 Scope 生成审查建议
          </p>
        </div>
        <div className="flex gap-2">
          {draftHash && (
            <button
              onClick={handleClear}
              className="px-3 py-1.5 text-xs font-medium text-slate-600 bg-white border border-slate-300 rounded-lg hover:bg-slate-50"
            >
              清除
            </button>
          )}
          <button
            onClick={handleGenerate}
            disabled={loading}
            className="px-3 py-1.5 text-xs font-medium text-white bg-indigo-600 rounded-lg hover:bg-indigo-700 disabled:bg-indigo-300 disabled:cursor-not-allowed"
          >
            {loading ? "生成中…" : draftHash ? "重新生成" : "生成 AI 草案"}
          </button>
        </div>
      </div>

      {/* Stale 状态横幅 */}
      {isStale && (
        <div className="bg-amber-50 border-b border-amber-200 px-5 py-3 text-xs text-amber-800">
          ⚠️ 当前 Hypothesis 的 Assessment 处于 Stale 状态。文字修订入口已锁定，请通过 AI 草案完整重新审查后提交新版本。
        </div>
      )}

      {/* 数据变化横幅 */}
      {(dataChanged || draft?.data_changed_since_generation) && !submitSuccess && (
        <div className="bg-amber-50 border-b border-amber-200 px-5 py-3 text-xs text-amber-800">
          ⚠️ 自生成 AI 草案以来，Scope 或 Evaluation 已发生变化。当前草案的 Hash 不再匹配 ——
          <button
            onClick={handleGenerate}
            className="font-medium underline mx-1 hover:text-amber-900"
          >
            重新生成
          </button>
          或基于当前数据手动审查。
        </div>
      )}

      {/* 后端兜底（PR-B / 空 Scope）横幅 */}
      {isBackendFallback && (
        <div className="bg-slate-50 border-b border-slate-200 px-5 py-3 text-xs text-slate-600">
          🔒 {draft?.degradation_reason ?? "当前审查依据范围中没有用户确认的正式证据评价，AI 无法生成有效审查草案。"}
          <br />
          <span className="text-slate-500">
            （规则：AI 强制建议「证据不足」，不得将背景证据当作正式依据。）
          </span>
        </div>
      )}

      {/* 错误横幅 */}
      {error && (
        <div className="bg-red-50 border-b border-red-200 px-5 py-3 text-xs text-red-700">
          ❌ {error}
        </div>
      )}
      {submitError && (
        <div className="bg-red-50 border-b border-red-200 px-5 py-3 text-xs text-red-700">
          ❌ {submitError}
        </div>
      )}
      {submitSuccess && (
        <div className="bg-green-50 border-b border-green-200 px-5 py-3 text-xs text-green-700">
          ✅ Assessment 提交成功！{hasExistingAssessment ? "（新版本已生效）" : "（首版已创建）"}
        </div>
      )}

      {/* 加载中占位 */}
      {loading && (
        <div className="px-5 py-12 text-center text-sm text-slate-500">
          <div className="inline-block w-5 h-5 border-2 border-indigo-500 border-t-transparent rounded-full animate-spin mb-2" />
          AI 正在分析当前 Scope…（DeepSeek 模型）
        </div>
      )}

      {/* 空状态：未生成草案 */}
      {!loading && !draft && !submitSuccess && (
        <div className="px-5 py-12 text-center text-sm text-slate-500">
          <div className="text-4xl mb-3">🧠</div>
          尚未生成 AI 审查草案。
          <br />
          点击右上角"生成 AI 草案"，AI 会基于当前 Hypothesis + Scope + 正式 Evaluation 生成六模块审查建议。
          <div className="mt-4 text-xs text-slate-400">
            <div>📌 AI 只生成建议，最终结论和依据由你决定。</div>
            <div>📌 草案不持久化，只保存在前端内存中。</div>
            <div>📌 提交前会校验数据未被篡改（Hash 一致性检查）。</div>
          </div>
        </div>
      )}

      {/* 草案内容（六模块） */}
      {!loading && draft && formState && !submitSuccess && (
        <div className="divide-y divide-slate-100">
          {/* Scope 概览 */}
          <div className="px-5 py-3 bg-slate-50/50 flex flex-wrap gap-3 text-xs text-slate-600">
            <span className="flex items-center gap-1">
              <span
                className={`w-1.5 h-1.5 rounded-full ${
                  hasFormal ? "bg-green-500" : "bg-slate-400"
                }`}
              />
              正式 Evaluation: {hasFormal ? "✅ 有" : "❌ 无"}
            </span>
            <span className="flex items-center gap-1">
              <span
                className={`w-1.5 h-1.5 rounded-full ${
                  scopeEmpty ? "bg-slate-400" : "bg-blue-500"
                }`}
              />
              审查依据范围 {scopeEmpty ? "为空" : "有内容"}
            </span>
            <span className="text-slate-400">·</span>
            <span className="font-mono text-[10px] text-slate-400">
              {draft.model_name}
            </span>
            <span className="text-slate-400">
              · 生成于 {new Date(draft.ai_generated_at).toLocaleString()}
            </span>
          </div>

          {/* ===== 模块 1 & 2：建议审查结论 + 结论理由 ===== */}
          <ModuleBlock title="① 建议审查结论 + 理由" accent="indigo">
            <div className="flex flex-wrap items-center gap-2 mb-3">
              {CONCLUSION_OPTIONS.map((opt) => {
                const selected = formState.suggested_conclusion === opt;
                return (
                  <button
                    key={opt}
                    onClick={() => updateForm("suggested_conclusion", opt)}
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
            <textarea
              value={formState.conclusion_reasoning_draft}
              onChange={(e) =>
                updateForm("conclusion_reasoning_draft", e.target.value)
              }
              rows={4}
              className="w-full text-xs border border-slate-200 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-indigo-300"
              placeholder="AI 关于支持/不支持/未解决问题的理由..."
            />
          </ModuleBlock>

          {/* ===== 模块 3：依据状态建议 ===== */}
          <ModuleBlock title="② 依据状态建议（独立于正式结论）" accent="violet">
            <div className="text-xs text-slate-600 mb-2">
              建议：
              <span className="ml-1 font-medium text-violet-700">
                {formState.basis_status_suggestion
                  ? BASIS_STATUS_LABEL[
                      formState.basis_status_suggestion as keyof typeof BASIS_STATUS_LABEL
                    ] ?? formState.basis_status_suggestion
                  : "(AI 未提供)"}
              </span>
            </div>
            <textarea
              value={formState.basis_status_detail_draft ?? ""}
              onChange={(e) =>
                updateForm("basis_status_detail_draft", e.target.value)
              }
              rows={2}
              className="w-full text-xs border border-slate-200 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-violet-300"
              placeholder="依据状态补充说明..."
            />
          </ModuleBlock>

          {/* ===== 模块 4：证据支持分析（只读，可查看 refs）===== */}
          <ModuleBlock
            title="③ 证据支持分析"
            accent="blue"
            refs={draft.evidence_support_refs}
          >
            <textarea
              value={formState.evidence_support_analysis}
              onChange={(e) =>
                updateForm("evidence_support_analysis", e.target.value)
              }
              rows={4}
              className="w-full text-xs border border-slate-200 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-blue-300"
            />
          </ModuleBlock>

          {/* ===== 模块 5：反证与薄弱环节 ===== */}
          <ModuleBlock
            title="④ 反证与薄弱环节"
            accent="amber"
            refs={draft.contradiction_refs}
          >
            <textarea
              value={formState.contradictions_and_weaknesses}
              onChange={(e) =>
                updateForm("contradictions_and_weaknesses", e.target.value)
              }
              rows={3}
              className="w-full text-xs border border-slate-200 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-amber-300"
            />
          </ModuleBlock>

          {/* ===== 模块 6：后续验证建议 ===== */}
          <ModuleBlock
            title="⑤ 后续验证建议"
            accent="emerald"
            refs={draft.follow_up_refs}
          >
            <textarea
              value={formState.follow_up_suggestions}
              onChange={(e) =>
                updateForm("follow_up_suggestions", e.target.value)
              }
              rows={3}
              className="w-full text-xs border border-slate-200 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-emerald-300"
            />
          </ModuleBlock>

          {/* ===== 正式提交按钮 ===== */}
          <div className="px-5 py-4 bg-slate-50/50 flex items-center justify-between gap-3">
            <div className="text-[11px] text-slate-500">
              <span className="inline-flex items-center gap-1">
                <span className="w-1.5 h-1.5 rounded-full bg-green-500" />
                submission_mode: <code className="font-mono">ai_draft</code>
              </span>
              {canSubmit && (
                <span className="ml-3 inline-flex items-center gap-1 text-green-700">
                  <span className="w-1.5 h-1.5 rounded-full bg-green-500" />
                  Hash 校验就绪
                </span>
              )}
            </div>
            <button
              onClick={handleSubmit}
              disabled={submitting || !canSubmit}
              className="px-4 py-2 text-xs font-semibold text-white bg-indigo-600 rounded-lg hover:bg-indigo-700 disabled:bg-slate-300 disabled:cursor-not-allowed"
              title={
                dataChanged
                  ? "数据已变化，请先重新生成"
                  : !draftHash
                    ? "请先生成 AI 草案"
                    : "正式提交 Assessment"
              }
            >
              {submitting
                ? "提交中…"
                : hasExistingAssessment
                  ? "提交新版本（re-judge）"
                  : "正式提交 Assessment"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

// ---------- 辅助：模块区块组件 ----------

function ModuleBlock({
  title,
  accent,
  refs,
  children,
}: {
  title: string;
  accent: "indigo" | "violet" | "blue" | "amber" | "emerald";
  refs?: EvidenceRef[];
  children: React.ReactNode;
}) {
  const accentMap: Record<string, string> = {
    indigo: "border-l-indigo-500",
    violet: "border-l-violet-500",
    blue: "border-l-blue-500",
    amber: "border-l-amber-500",
    emerald: "border-l-emerald-500",
  };
  return (
    <div className={`px-5 py-4 border-l-4 ${accentMap[accent]}`}>
      <div className="flex items-center justify-between mb-2">
        <h4 className="text-xs font-semibold text-slate-900">{title}</h4>
        {refs && refs.length > 0 && (
          <details className="group text-[10px] text-slate-500">
            <summary className="cursor-pointer hover:text-slate-700 select-none">
              证据引用（{refs.length}）
            </summary>
            <div className="mt-1.5 space-y-1 pl-2 border-l border-slate-200">
              {refs.map((ref, i) => (
                <div key={i} className="text-[10px] text-slate-600">
                  <code className="font-mono bg-slate-100 px-1 rounded">
                    证据 #{ref.evidence_id}
                  </code>
                  {ref.note && (
                    <span className="text-slate-400 ml-1">— {ref.note}</span>
                  )}
                </div>
              ))}
            </div>
          </details>
        )}
      </div>
      {children}
    </div>
  );
}
