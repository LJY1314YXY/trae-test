/**阶段 3.0：证据登记与验证管理面板。

只依赖 Step 6 已有的 api client 和 types，不引入新依赖，不触碰后端。
*/

import { useEffect, useMemo, useRef, useState } from "react";
import type {
  ChallengeListItem,
  ChallengeResponse,
  EvidenceCreate,
  EvidenceListItem,
  EvidenceResponse,
  EvidenceStatus,
  EvidenceType,
  HypothesisLifecycleHistoryItem,
} from "../types/project";
import { api } from "../api/client";
import EvaluationPanel from "./EvaluationPanel";
import EvaluationSummaryPanel from "./EvaluationSummaryPanel";
import ChallengeAIDiagnosis from "./ChallengeAIDiagnosis";

// ---------- 常量 ----------

const EVIDENCE_TYPE_LABEL: Record<EvidenceType, string> = {
  survey: "问卷调研",
  interview: "用户访谈",
  competitor: "竞品分析",
  doc: "公开文档",
  data: "数据报告",
  other: "其他",
};

const STATUS_LABEL: Record<string, string> = {
  pending: "待验证",
  in_progress: "验证中",
  verified: "已验证",
  not_passed: "未通过",
};

const STATUS_BADGE: Record<string, string> = {
  pending: "bg-slate-100 text-slate-600 border-slate-200",
  in_progress: "bg-sky-100 text-sky-700 border-sky-200",
  verified: "bg-green-100 text-green-700 border-green-200",
  not_passed: "bg-red-100 text-red-700 border-red-200",
};

// 严格匹配后端 EVIDENCE_STATUS_ALLOWED_NEXT
const STATUS_ALLOWED_NEXT: Record<string, EvidenceStatus[]> = {
  pending: ["in_progress"],
  in_progress: ["verified", "not_passed"],
  verified: ["in_progress"],
  not_passed: ["in_progress"],
};

// ---------- 工具 ----------

function fmtDate(iso: string) {
  try {
    const d = new Date(iso);
    const pad = (n: number) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(
      d.getHours(),
    )}:${pad(d.getMinutes())}`;
  } catch {
    return iso;
  }
}

// ---------- 汇总统计类型 ----------

interface EvidenceStat {
  idx: number | null; // null = 整体证据
  label: string;
  total: number;
  pending: number;
  in_progress: number;
  verified: number;
  not_passed: number;
}

function buildStats(
  evidences: EvidenceListItem[],
  hypotheses: ChallengeResponse["hypotheses"],
  selectedChallengeId: number | null,
): EvidenceStat[] {
  // 只统计当前选中 Challenge 的证据，避免跨 Challenge 污染（Bug #1 修复）
  const filtered =
    selectedChallengeId !== null
      ? evidences.filter((ev) => ev.challenge_id === selectedChallengeId)
      : [];

  // 为每条假设 + 整体证据各建一个统计桶
  // S2：跳过已撤回的 Hypothesis（产品规则 — 正式汇总排除 withdrawn）
  const hypothesisBuckets: { idx: number | null; label: string }[] =
    hypotheses
      .map((h, i) => ({ h, i }))
      .filter(({ h }) => h.status !== "withdrawn")
      .map(({ h, i }) => ({
        idx: i,
        label: `H${i + 1}. ${(h.content ?? "").slice(0, 24)}${
          (h.content ?? "").length > 24 ? "…" : ""
        }`,
      }));
  const buckets = hypothesisBuckets.concat([
    { idx: null, label: "本次 Challenge 整体证据" },
  ]);

  const result: EvidenceStat[] = buckets.map((b) => ({
    idx: b.idx,
    label: b.label,
    total: 0,
    pending: 0,
    in_progress: 0,
    verified: 0,
    not_passed: 0,
  }));

  for (const ev of filtered) {
    const target = result.find((r) => r.idx === ev.hypothesis_idx);
    if (!target) continue;
    target.total += 1;
    const s = ev.status;
    if (s === "pending") target.pending += 1;
    else if (s === "in_progress") target.in_progress += 1;
    else if (s === "verified") target.verified += 1;
    else if (s === "not_passed") target.not_passed += 1;
  }

  // 没有任何记录的桶过滤掉（假设为空时 hypotheses=[]，只保留整体证据桶）
  return result.filter((b) => b.total > 0);
}

// ---------- 主组件 ----------

interface Props {
  projectId: number;
  /** Phase A: 父组件统一持有。受控 Challenge 选择。 */
  selectedChallengeId: number | null;
  /** Phase A: Challenge 切换回调，通知父组件更新。 */
  onChallengeChange: (id: number | null) => void;
  /** 证据创建/更新/删除成功后回调父组件刷新。可选。 */
  onEvidencesChanged?: () => void;
}

export default function EvidenceSection({
  projectId,
  selectedChallengeId,
  onChallengeChange,
  onEvidencesChanged,
}: Props) {
  // —— Challenge 列表（用于表单下拉选）
  const [challenges, setChallenges] = useState<ChallengeListItem[]>([]);
  const [challengesLoading, setChallengesLoading] = useState(false);

  // —— 当前选中的 Challenge（Phase A：由父组件通过 props 传入，不再自管 useState）
  const [selectedChallengeDetail, setSelectedChallengeDetail] =
    useState<ChallengeResponse | null>(null);
  const [challengeDetailLoading, setChallengeDetailLoading] = useState(false);
  const [challengeDetailError, setChallengeDetailError] = useState<string | null>(null);

  // —— 竞态保护：每次切换 Challenge 都递增此 counter，
  //    旧请求返回时比对自己的序号，不是最新的就丢弃结果和 finally。
  const _activeDetailReqId = useRef(0);
  // —— 重试按钮专用：相同 ChallengeId 下想重新拉数据时，用 retryTick 强制 effect 重跑
  const [detailRetryTick, setDetailRetryTick] = useState(0);

  // —— S3 Phase A：正式评价汇总刷新触发器（仅 Hypothesis 生命周期变化 increment）
  const [summaryRefreshTick, setSummaryRefreshTick] = useState(0);

  // —— S3 Phase B：AI 辅助诊断 stale 触发（Evidence + Hypothesis 任一变化都 increment）
  // 独立 tick，确保 Phase B stale 行为不影响 Phase A
  const [aiDiagnosisRefreshTick, setAiDiagnosisRefreshTick] = useState(0);

  // —— S2：Hypothesis 生命周期管理 state
  const [withdrawLoadingIdx, setWithdrawLoadingIdx] = useState<number | null>(null);
  const [withdrawError, setWithdrawError] = useState<string | null>(null);
  const [lifecycleHistory, setLifecycleHistory] = useState<
    HypothesisLifecycleHistoryItem[]
  >([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [showHistoryPanel, setShowHistoryPanel] = useState(false);

  // —— S2 action：撤回假设
  async function handleWithdraw(idx: number, reason: string | null) {
    if (selectedChallengeId === null) return;
    setWithdrawLoadingIdx(idx);
    setWithdrawError(null);
    try {
      const updated = await api.withdrawHypothesis(
        Number(selectedChallengeId), idx, reason,
      );
      setSelectedChallengeDetail(updated);
      setSummaryRefreshTick((v) => v + 1);
      setAiDiagnosisRefreshTick((v) => v + 1);
      // 成功后刷新 History（如果面板已开）
      if (showHistoryPanel) {
        await loadHistory(Number(selectedChallengeId));
      }
    } catch (err) {
      const e = err as { message?: string };
      setWithdrawError(e.message || "撤回失败");
    } finally {
      setWithdrawLoadingIdx(null);
    }
  }

  // —— S2 action：重新激活
  async function handleReactivate(idx: number) {
    if (selectedChallengeId === null) return;
    setWithdrawLoadingIdx(idx);
    setWithdrawError(null);
    try {
      const updated = await api.reactivateHypothesis(
        Number(selectedChallengeId), idx,
      );
      setSelectedChallengeDetail(updated);
      setSummaryRefreshTick((v) => v + 1);
      setAiDiagnosisRefreshTick((v) => v + 1);
      if (showHistoryPanel) {
        await loadHistory(Number(selectedChallengeId));
      }
    } catch (err) {
      const e = err as { message?: string };
      setWithdrawError(e.message || "重新激活失败");
    } finally {
      setWithdrawLoadingIdx(null);
    }
  }

  // —— S2 action：加载 Hypothesis 生命周期 History
  async function loadHistory(challengeId: number) {
    setHistoryLoading(true);
    try {
      const items = await api.getHypothesisLifecycleHistory(challengeId);
      setLifecycleHistory(items);
    } catch {
      setLifecycleHistory([]);
    } finally {
      setHistoryLoading(false);
    }
  }
  // —— S1：Evaluation Modal 管理
  const [evaluationModalEvidence, setEvaluationModalEvidence] =
    useState<EvidenceListItem | null>(null);

  // —— 证据列表
  const [evidences, setEvidences] = useState<EvidenceListItem[]>([]);
  const [evidencesLoading, setEvidencesLoading] = useState(false);
  const [evidencesError, setEvidencesError] = useState<string | null>(null);

  // —— 状态更新 / 删除操作失败专用错误提示
  const [actionError, setActionError] = useState<string | null>(null);

  // —— 创建表单
  const [form, setForm] = useState<{
    name: string;
    evidence_type: EvidenceType | "";
    source: string;
    summary: string;
    hypothesis_idx: number | null; // null = 整体证据
  }>({
    name: "",
    evidence_type: "",
    source: "",
    summary: "",
    hypothesis_idx: null,
  });
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // —— 二次确认删除
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const [deletingLoading, setDeletingLoading] = useState(false);

  // —— 状态切换中
  const [updatingId, setUpdatingId] = useState<number | null>(null);
  const [updatingNewStatus, setUpdatingNewStatus] = useState<string>("");

  // ====== 初始加载 ======
  useEffect(() => {
    loadChallenges();
    loadEvidences();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId]);

  // ====== Challenge 切换时重置表单 hypothesis_idx ======
  // 原逻辑在已移除的内部 Challenge select onChange 里，现在由父组件切换触发
  useEffect(() => {
    setForm((f) => ({ ...f, hypothesis_idx: null }));
  }, [selectedChallengeId]);

  // ====== 选中 Challenge 后加载详情（用于渲染 H1/H2 假设 + 汇总）======
  //
  // 竞态保护：
  //   - 每次 effect 触发时 _activeDetailReqId 自增作为本次请求的序号
  //   - 所有回调（then / catch / finally）里先比对 "我是不是最新那次"
  //   - 旧请求返回时立即丢弃，不覆盖当前 Challenge 的数据
  //
  // 重试机制：
  //   - detailRetryTick 加到依赖里
  //   - 用户点重试按钮时 setDetailRetryTick(v => v + 1) → effect 重新跑
  useEffect(() => {
    if (selectedChallengeId === null) {
      // 使所有此前发出的 Challenge 详情请求立即失效：
      // counter 自增后，旧请求的 myReqId 永远追不上。
      _activeDetailReqId.current++;
      setSelectedChallengeDetail(null);
      setChallengeDetailError(null);
      setChallengeDetailLoading(false);
      return;
    }
    const id = Number(selectedChallengeId);
    const myReqId = ++_activeDetailReqId.current;

    setChallengeDetailLoading(true);
    setChallengeDetailError(null);
    // 注意：不在此处清空 selectedChallengeDetail
    // —— 我们希望 loading 期间继续展示上一次的正确数据（过渡态更平滑），
    //    也避免竞态里"旧请求把新请求清空"。只有当确认请求过期时才跳过。
    api
      .getChallenge(id)
      .then((d) => {
        if (_activeDetailReqId.current !== myReqId) return;
        setSelectedChallengeDetail(d);
        setChallengeDetailError(null);
      })
      .catch(() => {
        if (_activeDetailReqId.current !== myReqId) return;
        setSelectedChallengeDetail(null);
        setChallengeDetailError(
          `加载质询记录 #${id} 的详情失败，请稍后重试。`,
        );
      })
      .finally(() => {
        if (_activeDetailReqId.current !== myReqId) return;
        setChallengeDetailLoading(false);
      });
  }, [selectedChallengeId, detailRetryTick]);

  // ====== 只保留 succeeded 的 Challenge 供登记证据 ======
  const succeededChallenges = useMemo(
    () => challenges.filter((c) => c.status === "succeeded"),
    [challenges],
  );

  // ====== 表单里可用的 hypothesis 选项 ======
  const hypothesisOptions = useMemo(() => {
    if (!selectedChallengeDetail) return [];
    return selectedChallengeDetail.hypotheses.map((h, i) => ({
      idx: i,
      label: `H${i + 1}. ${(h.content ?? "").slice(0, 28)}${
        (h.content ?? "").length > 28 ? "…" : ""
      }`,
    }));
  }, [selectedChallengeDetail]);

  // ====== 汇总统计（必须等待 Challenge 详情加载完成 + 成功后才计算）======
  const stats = useMemo(() => {
    // 还没选 Challenge / 正在加载 / 加载失败 → 不计算，避免显示上一个 Challenge 的统计
    if (
      selectedChallengeId === null ||
      challengeDetailLoading ||
      challengeDetailError
    ) {
      return [];
    }
    const hypotheses = selectedChallengeDetail?.hypotheses ?? [];
    return buildStats(evidences, hypotheses, Number(selectedChallengeId));
  }, [
    evidences,
    selectedChallengeDetail,
    selectedChallengeId,
    challengeDetailLoading,
    challengeDetailError,
  ]);

  // ====== 按 challenge_id 分组的证据（主展示列表）======
  const evidencesByChallenge = useMemo(() => {
    const map = new Map<number, EvidenceListItem[]>();
    for (const ev of evidences) {
      if (!map.has(ev.challenge_id)) map.set(ev.challenge_id, []);
      map.get(ev.challenge_id)!.push(ev);
    }
    // 按 challenge_id 降序（最新 Challenge 先显示）
    return Array.from(map.entries()).sort((a, b) => b[0] - a[0]);
  }, [evidences]);

  // ====== 刷新列表 ======
  async function loadEvidences() {
    setEvidencesLoading(true);
    setEvidencesError(null);
    try {
      const items = await api.getProjectEvidences(projectId);
      setEvidences(items);
    } catch (err) {
      const e = err as { message?: string };
      setEvidencesError(e.message || "加载证据列表失败");
    } finally {
      setEvidencesLoading(false);
    }
  }

  async function loadChallenges() {
    setChallengesLoading(true);
    try {
      const items = await api.listChallenges(projectId);
      setChallenges(items);
    } catch {
      // 静默，不阻塞证据面板
    } finally {
      setChallengesLoading(false);
    }
  }

  // ====== 创建证据 ======
  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    setFormError(null);
    if (!selectedChallengeId) {
      setFormError("请先选择一次 AI 质询记录");
      return;
    }
    if (!form.name.trim()) {
      setFormError("证据名称不能为空");
      return;
    }
    if (!form.evidence_type) {
      setFormError("请选择证据类型");
      return;
    }

    const payload: EvidenceCreate = {
      challenge_id: Number(selectedChallengeId),
      name: form.name.trim(),
      evidence_type: form.evidence_type as EvidenceType,
      source: form.source.trim() || null,
      summary: form.summary.trim() || null,
    };
    if (form.hypothesis_idx !== null) {
      payload.hypothesis_idx = form.hypothesis_idx;
    }

    setSubmitting(true);
    try {
      const result: EvidenceResponse = await api.createEvidence(payload);
      // 用返回值插入列表头部（比重新拉取更快）
      setEvidences((prev) => [
        {
          id: result.id,
          challenge_id: result.challenge_id,
          hypothesis_idx: result.hypothesis_idx,
          name: result.name,
          evidence_type: result.evidence_type,
          status: result.status,
          created_at: result.created_at,
        },
        ...prev,
      ]);
      onEvidencesChanged?.();
      setAiDiagnosisRefreshTick((v) => v + 1);
      // 重置表单（保留当前 Challenge 选择，方便连续登记）
      setForm((f) => ({
        ...f,
        name: "",
        source: "",
        summary: "",
        hypothesis_idx: null,
      }));
    } catch (err) {
      const e = err as { message?: string };
      setFormError(e.message || "登记证据失败");
    } finally {
      setSubmitting(false);
    }
  }

  // ====== 更新状态 ======
  async function handleChangeStatus(evId: number, newStatus: EvidenceStatus) {
    setUpdatingId(evId);
    setUpdatingNewStatus(newStatus);
    setActionError(null); // 操作开始时清除之前的操作错误
    try {
      const updated = await api.updateEvidence(evId, { status: newStatus });
      // 乐观更新列表
      setEvidences((prev) =>
        prev.map((ev) =>
          ev.id === evId ? { ...ev, status: updated.status } : ev,
        ),
      );
      setActionError(null); // 新操作成功，清除残留（上一轮 catch 可能还没 set）
      onEvidencesChanged?.();
      setAiDiagnosisRefreshTick((v) => v + 1);
    } catch (err) {
      const e = err as { message?: string };
      setActionError(`状态更新失败：${e.message || "请稍后重试"}`);
    } finally {
      setUpdatingId(null);
      setUpdatingNewStatus("");
    }
  }

  // ====== 删除 ======
  async function handleConfirmDelete() {
    if (deletingId === null) return;
    setDeletingLoading(true);
    setActionError(null); // 操作开始时清除之前的操作错误
    try {
      await api.deleteEvidence(deletingId);
      setEvidences((prev) => prev.filter((e) => e.id !== deletingId));
      setDeletingId(null);
      setActionError(null); // 新操作成功，清除残留
      onEvidencesChanged?.();
      setAiDiagnosisRefreshTick((v) => v + 1);
    } catch (err) {
      const e = err as { message?: string };
      setActionError(`删除失败：${e.message || "请稍后重试"}`);
    } finally {
      setDeletingLoading(false);
    }
  }

  // ====== 没有 succeeded 的 Challenge ======
  const noSucceededChallenge =
    !challengesLoading && succeededChallenges.length === 0;

  return (
    <section className="rounded-xl border border-emerald-200 bg-emerald-50/30 p-5 space-y-5">
      {/* 标题 */}
      <div>
        <div className="text-xs text-emerald-700 font-medium uppercase tracking-wide">
          📝 证据管理
        </div>
        <div className="text-sm text-slate-600 mt-1">
          为本次方案收集和验证真实证据材料，可按 AI 质询提出的假设逐条登记，
          也可登记整体证据。
        </div>
      </div>

      {/* ========== 空态：没有成功的 Challenge ========== */}
      {noSucceededChallenge && (
        <div className="rounded-lg bg-amber-50 border border-amber-200 text-amber-700 px-4 py-3 text-sm">
          还没有成功完成的 AI 质询记录。请先在上方点击「开始 AI 质询」生成一份反
          向质询结果，之后才能登记证据。
        </div>
      )}

      {!noSucceededChallenge && (
        <>
          {/* ========== 创建表单 ========== */}
          <form
            onSubmit={handleCreate}
            className="rounded-lg border border-slate-200 bg-white p-4 space-y-3"
          >
            <div className="text-sm font-semibold text-slate-900">
              登记一条新证据
            </div>

            {/* Challenge 选择器已提取到 ProjectDetail 区域③顶部（唯一入口）*/}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {/* 关联假设（Challenge 上下文由外部选择器提供）*/}
              <div className="md:col-span-2">
                <label className="text-xs font-medium text-slate-600 block mb-1">
                  关联假设
                </label>
                <select
                  value={
                    form.hypothesis_idx === null
                      ? "__overall__"
                      : form.hypothesis_idx
                  }
                  onChange={(e) => {
                    const v = e.target.value;
                    setForm((f) => ({
                      ...f,
                      hypothesis_idx:
                        v === "__overall__" ? null : Number(v),
                    }));
                  }}
                  disabled={!selectedChallengeDetail}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-emerald-500 focus:border-transparent disabled:bg-slate-100 disabled:cursor-not-allowed"
                >
                  <option value="__overall__">
                    不针对某条假设（本次 Challenge 整体证据）
                  </option>
                  {challengeDetailLoading && (
                    <option disabled>加载假设中…</option>
                  )}
                  {!challengeDetailLoading &&
                    hypothesisOptions.map((opt) => (
                      <option key={opt.idx} value={opt.idx}>
                        {opt.label}
                      </option>
                    ))}
                </select>
              </div>

              {/* 名称 */}
              <div>
                <label className="text-xs font-medium text-slate-600 block mb-1">
                  证据名称 <span className="text-red-500">*</span>
                </label>
                <input
                  type="text"
                  value={form.name}
                  onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
                  placeholder="如：用户访谈 5 份 / 行业白皮书 2025"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-emerald-500 focus:border-transparent"
                  maxLength={200}
                />
              </div>

              {/* 类型 */}
              <div>
                <label className="text-xs font-medium text-slate-600 block mb-1">
                  证据类型 <span className="text-red-500">*</span>
                </label>
                <select
                  value={form.evidence_type}
                  onChange={(e) =>
                    setForm((f) => ({
                      ...f,
                      evidence_type: e.target.value as EvidenceType | "",
                    }))
                  }
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-emerald-500 focus:border-transparent"
                >
                  <option value="">— 请选择 —</option>
                  {(Object.keys(EVIDENCE_TYPE_LABEL) as EvidenceType[]).map((k) => (
                    <option key={k} value={k}>
                      {EVIDENCE_TYPE_LABEL[k]}
                    </option>
                  ))}
                </select>
              </div>

              {/* 来源 */}
              <div className="md:col-span-2">
                <label className="text-xs font-medium text-slate-600 block mb-1">
                  来源
                </label>
                <input
                  type="text"
                  value={form.source}
                  onChange={(e) =>
                    setForm((f) => ({ ...f, source: e.target.value }))
                  }
                  placeholder="如：问卷星 / 艾瑞咨询 / 竞品官网"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-emerald-500 focus:border-transparent"
                  maxLength={300}
                />
              </div>

              {/* 摘要 */}
              <div className="md:col-span-2">
                <label className="text-xs font-medium text-slate-600 block mb-1">
                  摘要（选填，简要描述证据内容）
                </label>
                <textarea
                  value={form.summary}
                  onChange={(e) =>
                    setForm((f) => ({ ...f, summary: e.target.value }))
                  }
                  placeholder="如：用户访谈显示 70% 受访者最看重隐私保护功能"
                  rows={2}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-emerald-500 focus:border-transparent resize-y"
                />
              </div>
            </div>

            {formError && (
              <div className="rounded-lg bg-red-50 border border-red-200 text-red-700 px-3 py-2 text-xs">
                {formError}
              </div>
            )}

            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() =>
                  setForm({
                    name: "",
                    evidence_type: "",
                    source: "",
                    summary: "",
                    hypothesis_idx: null,
                  })
                }
                disabled={submitting}
                className="px-4 py-2 text-sm rounded-lg border border-slate-300 text-slate-700 hover:bg-slate-50 disabled:opacity-60"
              >
                清空
              </button>
              <button
                type="submit"
                disabled={submitting}
                className="px-5 py-2 text-sm rounded-lg bg-emerald-600 text-white font-medium hover:bg-emerald-700 disabled:opacity-60"
              >
                {submitting ? "提交中…" : "登记证据"}
              </button>
            </div>
          </form>

          {/* ========== 汇总统计 ========== */}
          {evidences.length > 0 && (
            <div className="rounded-lg border border-slate-200 bg-white p-4">
              <div className="text-sm font-semibold text-slate-900 mb-3">
                证据汇总（按当前选中的质询 #{selectedChallengeId} 假设计算）
              </div>

              {selectedChallengeId === null ? (
                <div className="text-xs text-slate-500">
                  汇总需要先在上方选中一个 AI 质询记录。
                </div>
              ) : challengeDetailLoading ? (
                <div className="text-xs text-slate-500">
                  加载 Challenge 详情中…
                </div>
              ) : challengeDetailError ? (
                <div className="rounded-lg bg-red-50 border border-red-200 text-red-700 px-3 py-2 text-xs flex items-center gap-2">
                  {challengeDetailError}
                  <button
                    onClick={() => {
                      // 递增 retryTick 强制 useEffect 重跑；
                      // 竞态保护会自动让旧请求的结果失效
                      setDetailRetryTick((v) => v + 1);
                    }}
                    className="underline font-medium shrink-0"
                  >
                    重试
                  </button>
                </div>
              ) : stats.length === 0 ? (
                <div className="text-xs text-slate-500">
                  当前 Challenge 暂时没有证据。
                </div>
              ) : (
                <div className="space-y-2">
                  {stats.map((s) => (
                    <div
                      key={s.idx === null ? "overall" : `h${s.idx}`}
                      className="flex items-center gap-3 text-xs"
                    >
                      <span className="w-6 shrink-0 text-slate-500 font-mono">
                        {s.idx === null ? "—" : `H${s.idx + 1}`}
                      </span>
                      <span className="flex-1 text-slate-700 truncate">
                        {s.label}
                      </span>
                      <span className="text-slate-500">共 {s.total}</span>
                      <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-600">
                        待 {s.pending}
                      </span>
                      <span className="px-2 py-0.5 rounded-full bg-sky-100 text-sky-700">
                        验 {s.in_progress}
                      </span>
                      <span className="px-2 py-0.5 rounded-full bg-green-100 text-green-700">
                        通 {s.verified}
                      </span>
                      <span className="px-2 py-0.5 rounded-full bg-red-100 text-red-700">
                        未 {s.not_passed}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* ========== S2：Hypothesis 生命周期管理 ========== */}
          {selectedChallengeDetail && selectedChallengeId !== null && (
            <div className="rounded-lg border border-slate-200 bg-white p-4">
              <div className="flex items-center justify-between mb-3">
                <div className="text-sm font-semibold text-slate-900">
                  假设生命周期管理
                  <span className="ml-2 text-xs font-normal text-slate-500">
                    （质询 #{selectedChallengeId} · 共 {selectedChallengeDetail.hypotheses.length} 条）
                  </span>
                </div>
                <button
                  onClick={async () => {
                    if (showHistoryPanel) {
                      setShowHistoryPanel(false);
                    } else {
                      setShowHistoryPanel(true);
                      await loadHistory(Number(selectedChallengeId!));
                    }
                  }}
                  className="text-xs text-sky-600 hover:text-sky-700"
                >
                  {showHistoryPanel ? "隐藏生命周期 History" : "查看生命周期 History →"}
                </button>
              </div>

              {/* 撤回/恢复 错误提示 */}
              {withdrawError && (
                <div className="mb-3 rounded-lg bg-red-50 border border-red-200 text-red-700 px-3 py-2 text-xs">
                  {withdrawError}
                </div>
              )}

              {/* 假设列表 */}
              <div className="space-y-2">
                {selectedChallengeDetail.hypotheses.map((h, idx) => {
                  const isWithdrawn = h.status === "withdrawn";
                  return (
                    <div
                      key={idx}
                      className={
                        "rounded-lg border px-3 py-2 text-xs " +
                        (isWithdrawn
                          ? "border-amber-300 bg-amber-50/50"
                          : "border-slate-200 bg-white")
                      }
                    >
                      <div className="flex items-start gap-2">
                        <span className="shrink-0 w-6 text-slate-400">
                          H{idx + 1}
                        </span>
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center gap-2">
                            <span
                              className={
                                "inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-medium " +
                                (isWithdrawn
                                  ? "bg-amber-100 text-amber-700"
                                  : "bg-green-100 text-green-700")
                              }
                            >
                              {isWithdrawn ? "🚫 已撤回" : "✓ 有效"}
                            </span>
                            {h.hypothesis_type && (
                              <span className="text-[10px] text-slate-400">
                                {h.hypothesis_type}
                              </span>
                            )}
                          </div>
                          <div className={
                            "mt-1 text-slate-700 " +
                            (isWithdrawn ? "line-through opacity-60" : "")
                          }>
                            {h.content}
                          </div>
                          {isWithdrawn && h.withdrawn_reason && (
                            <div className="mt-1 text-[10px] text-amber-600">
                              撤回原因：{h.withdrawn_reason}
                              {h.withdrawn_at && (
                                <span className="ml-2 text-amber-500">
                                  · {new Date(h.withdrawn_at).toLocaleString()}
                                </span>
                              )}
                            </div>
                          )}
                        </div>

                        {/* 操作按钮 */}
                        <div className="shrink-0">
                          {isWithdrawn ? (
                            <button
                              onClick={() => handleReactivate(idx)}
                              disabled={withdrawLoadingIdx === idx}
                              className="rounded px-2 py-1 text-[11px] border border-emerald-400 text-emerald-700 hover:bg-emerald-50 disabled:opacity-60"
                            >
                              {withdrawLoadingIdx === idx ? "处理中…" : "重新激活"}
                            </button>
                          ) : (
                            <button
                              onClick={() => {
                                const reason = window.prompt(
                                  "撤回原因（选填，可直接取消）：",
                                );
                                if (reason !== undefined) {
                                  handleWithdraw(idx, reason || null);
                                }
                              }}
                              disabled={withdrawLoadingIdx === idx}
                              className="rounded px-2 py-1 text-[11px] border border-amber-400 text-amber-700 hover:bg-amber-50 disabled:opacity-60"
                            >
                              {withdrawLoadingIdx === idx ? "处理中…" : "撤回"}
                            </button>
                          )}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>

              {/* 生命周期 History 面板 */}
              {showHistoryPanel && (
                <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <div className="text-xs font-semibold text-slate-700 mb-2">
                    生命周期 History
                  </div>
                  {historyLoading ? (
                    <div className="text-xs text-slate-500 py-2">加载中…</div>
                  ) : lifecycleHistory.length === 0 ? (
                    <div className="text-xs text-slate-500 py-2">
                      暂无撤回 / 重新激活记录
                    </div>
                  ) : (
                    <div className="space-y-1.5">
                      {lifecycleHistory.map((item) => {
                        const isWithdrawnAction = item.action === "withdrawn";
                        return (
                          <div
                            key={item.id}
                            className={
                              "rounded border px-2 py-1.5 text-[11px] " +
                              (isWithdrawnAction
                                ? "border-amber-200 bg-amber-50"
                                : "border-green-200 bg-green-50")
                            }
                          >
                            <div className="flex items-center gap-2 text-slate-700">
                              <span
                                className={
                                  "rounded px-1.5 py-0.5 text-[10px] font-medium " +
                                  (isWithdrawnAction
                                    ? "bg-amber-100 text-amber-700"
                                    : "bg-green-100 text-green-700")
                                }
                              >
                                {isWithdrawnAction ? "撤回" : "重新激活"}
                              </span>
                              <span>H{item.hypothesis_idx + 1}</span>
                              <span className="text-slate-400">
                                {item.previous_status ?? "—"} → {item.new_status ?? "—"}
                              </span>
                              <span className="text-slate-400">
                                · {item.by}
                              </span>
                            </div>
                            <div className="flex items-center justify-between mt-1 text-[10px] text-slate-500">
                              {item.reason ? (
                                <span>原因：{item.reason}</span>
                              ) : (
                                <span className="text-slate-400">
                                  {item.new_status === "active" ? "重新激活（清除撤回标记）" : ""}
                                </span>
                              )}
                              <span>
                                {new Date(item.created_at).toLocaleString()}
                              </span>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* ========== S3 Phase A：Challenge 级正式 Evaluation 汇总 ========== */}
          {selectedChallengeId !== null && (
            <EvaluationSummaryPanel
              challengeId={Number(selectedChallengeId)}
              refreshTick={summaryRefreshTick}
            />
          )}

          {/* ========== S3 Phase B：Challenge 级 AI 辅助诊断 ========== */}
          {selectedChallengeId !== null && (
            <ChallengeAIDiagnosis
              challengeId={Number(selectedChallengeId)}
              refreshTick={aiDiagnosisRefreshTick}
            />
          )}

          {/* ========== 证据列表 ========== */}
          <div>
            <div className="flex items-center justify-between mb-3">
              <div className="text-sm font-semibold text-slate-900">
                证据列表
                {evidences.length > 0 && (
                  <span className="ml-2 text-xs font-normal text-slate-500">
                    （{evidences.length} 条，按 Challenge 分组）
                  </span>
                )}
              </div>
              {evidences.length > 0 && (
                <button
                  onClick={loadEvidences}
                  className="text-xs text-slate-500 hover:text-slate-700 underline"
                >
                  刷新
                </button>
              )}
            </div>

            {evidencesLoading && (
              <div className="text-sm text-slate-500 py-6 text-center">
                加载中…
              </div>
            )}

            {!evidencesLoading && evidencesError && (
              <div className="rounded-lg bg-red-50 border border-red-200 text-red-700 px-4 py-3 text-sm">
                {evidencesError}
              </div>
            )}

            {actionError && (
              <div className="rounded-lg bg-red-50 border border-red-200 text-red-700 px-3 py-2 text-xs">
                {actionError}
              </div>
            )}

            {!evidencesLoading && !evidencesError && evidences.length === 0 && (
              <div className="rounded-lg border border-dashed border-slate-300 bg-white px-4 py-8 text-center">
                <div className="text-sm text-slate-500">
                  还没有登记任何证据。使用上方表单登记你的第一条证据。
                </div>
              </div>
            )}

            {!evidencesLoading && evidences.length > 0 && (
              <div className="space-y-3">
                {evidencesByChallenge.map(([cid, list]) => (
                  <div
                    key={cid}
                    className="rounded-lg border border-slate-200 bg-white overflow-hidden"
                  >
                    {/* Challenge 分组头 */}
                    <div className="px-4 py-2 bg-slate-50 border-b border-slate-200 text-xs text-slate-600">
                      质询记录 #{cid} · {fmtDate(list[0].created_at)  /* 占位，列表内证据都属同一 Challenge 但不同时间 */}
                    </div>
                    <div className="divide-y divide-slate-100">
                      {list.map((ev) => (
                        <EvidenceRow
                          key={ev.id}
                          evidence={ev}
                          hypotheses={
                            // 传全项目所有 Challenge 的 hypotheses 不现实，这里只传选中的
                            selectedChallengeDetail?.hypotheses ?? []
                          }
                          selectedChallengeId={selectedChallengeId}
                          onStatusChange={handleChangeStatus}
                          onDeleteRequest={(id) => setDeletingId(id)}
                          onOpenEvaluation={
                            // 只在选中 Challenge 存在时允许评价
                            selectedChallengeDetail
                              ? (e) => setEvaluationModalEvidence(e)
                              : undefined
                          }
                          updatingId={updatingId}
                          updatingNewStatus={updatingNewStatus}
                        />
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </>
      )}

      {/* ========== 二次确认删除 Modal ========== */}
      {deletingId !== null && (
        <div className="fixed inset-0 bg-slate-900/40 flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded-xl shadow-xl border border-slate-200 max-w-sm w-full p-6">
            <h3 className="text-lg font-semibold text-slate-900">
              确认删除证据？
            </h3>
            <p className="text-sm text-slate-600 mt-2">
              删除后不可恢复。所属的 Challenge 和 Project 不会被影响。
            </p>
            <div className="flex gap-3 justify-end mt-5">
              <button
                onClick={() => setDeletingId(null)}
                disabled={deletingLoading}
                className="px-4 py-2 text-sm rounded-lg border border-slate-300 text-slate-700 hover:bg-slate-50"
              >
                取消
              </button>
              <button
                onClick={handleConfirmDelete}
                disabled={deletingLoading}
                className="px-4 py-2 text-sm rounded-lg bg-red-600 text-white font-medium hover:bg-red-700 disabled:opacity-60"
              >
                {deletingLoading ? "删除中…" : "确认删除"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* S1: EvidenceEvaluation Modal */}
      {evaluationModalEvidence && selectedChallengeDetail && (
        <EvaluationPanel
          evidence={{
            id: evaluationModalEvidence.id,
            name: evaluationModalEvidence.name,
          }}
          hypotheses={selectedChallengeDetail.hypotheses}
          onClose={() => setEvaluationModalEvidence(null)}
        />
      )}
    </section>
  );
}

// ---------- Evidence 行组件 ----------

interface RowProps {
  evidence: EvidenceListItem;
  hypotheses: ChallengeResponse["hypotheses"];
  selectedChallengeId: number | null; // 当前选中 Challenge，用于判断是否能显示真实假设内容
  onStatusChange: (id: number, newStatus: EvidenceStatus) => void;
  onDeleteRequest: (id: number) => void;
  onOpenEvaluation?: (evidence: EvidenceListItem) => void;
  updatingId: number | null;
  updatingNewStatus: string;
}

function EvidenceRow({
  evidence,
  hypotheses,
  selectedChallengeId,
  onStatusChange,
  onDeleteRequest,
  onOpenEvaluation,
  updatingId,
  updatingNewStatus,
}: RowProps) {
  const isUpdating = updatingId === evidence.id;
  const allowedNext = STATUS_ALLOWED_NEXT[evidence.status] ?? [];

  // 显示关联假设标签
  // Bug #2 修复：只有 evidence 所属 Challenge === 当前选中 Challenge 时，
  // 才能用 hypotheses 显示真实假设内容；否则只显示通用 H1/H2 编号
  const belongsToSelectedChallenge =
    selectedChallengeId !== null &&
    selectedChallengeId !== undefined &&
    evidence.challenge_id === selectedChallengeId;

  const hypothesisLabel = useMemo(() => {
    if (evidence.hypothesis_idx === null) return "整体证据";
    if (belongsToSelectedChallenge) {
      const h = hypotheses[evidence.hypothesis_idx];
      if (!h) return `H${evidence.hypothesis_idx + 1}`;
      return `H${evidence.hypothesis_idx + 1}. ${(h.content ?? "").slice(0, 20)}${
        (h.content ?? "").length > 20 ? "…" : ""
      }`;
    }
    // 其他 Challenge 的证据：只显示通用编号，不引用当前 Challenge 的假设文本
    return `H${evidence.hypothesis_idx + 1}`;
  }, [evidence.hypothesis_idx, belongsToSelectedChallenge, hypotheses]);

  const typeLabel =
    (EVIDENCE_TYPE_LABEL as Record<string, string>)[evidence.evidence_type] ??
    evidence.evidence_type;

  return (
    <div className="px-4 py-3 flex items-start gap-3">
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="text-sm font-medium text-slate-900 truncate">
            {evidence.name}
          </span>
          <span className="text-[11px] px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 font-medium">
            {typeLabel}
          </span>
          <span className="text-[11px] text-slate-500">
            {hypothesisLabel}
          </span>
        </div>
        <div className="text-xs text-slate-500 mt-1">
          #{evidence.id} · 创建 {fmtDate(evidence.created_at)}
        </div>
      </div>

      <div className="flex items-center gap-2 shrink-0">
        <span
          className={`text-[11px] px-2 py-0.5 rounded-full border font-medium ${
            STATUS_BADGE[evidence.status] ?? "bg-slate-100 text-slate-600"
          }`}
        >
          {STATUS_LABEL[evidence.status] ?? evidence.status}
        </span>

        {/* 状态切换按钮 */}
        {allowedNext.map((next) => (
          <button
            key={next}
            onClick={() => onStatusChange(evidence.id, next)}
            disabled={isUpdating}
            title={`切换到「${STATUS_LABEL[next] ?? next}」`}
            className="text-[11px] px-2 py-1 rounded border border-slate-300 text-slate-600 hover:bg-slate-50 disabled:opacity-50"
          >
            {isUpdating && updatingNewStatus === next
              ? "保存中…"
              : STATUS_LABEL[next] ?? next}
          </button>
        ))}

        <button
          onClick={() => onDeleteRequest(evidence.id)}
          disabled={isUpdating}
          title="删除"
          className="text-[11px] px-2 py-1 rounded border border-red-200 text-red-600 hover:bg-red-50 disabled:opacity-50"
        >
          删除
        </button>

        {onOpenEvaluation && (
          <button
            onClick={() => onOpenEvaluation(evidence)}
            disabled={isUpdating}
            title="评价此证据对假设的意义"
            className="text-[11px] px-2 py-1 rounded border border-sky-200 text-sky-600 hover:bg-sky-50 disabled:opacity-50"
          >
            评价
          </button>
        )}
      </div>
    </div>
  );
}
