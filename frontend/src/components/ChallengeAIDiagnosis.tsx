import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type {
  ChallengeAIDiagnosisOutput,
  EvidenceGapItem,
} from "../types/project";

interface Props {
  challengeId: number;
  refreshTick: number;            // 外部驱动的刷新标记（撤回/恢复/确认后 +1）
  summaryHash?: string | null;    // 上次分析的 hash，用于 stale 检测
}

const GAP_LABEL: Record<EvidenceGapItem["gap_type"], string> = {
  no_evidence: "无关联证据",
  evidence_not_started: "证据未开始验证",
  evidence_in_progress: "证据验证中",
  evidence_not_passed: "证据未通过验证",
  evidence_unverified: "证据均未核验通过",
  no_formal_evaluation: "证据已核验但无正式评价",
  ai_suggested_only: "只有 AI 建议，等待用户确认",
  pending_evaluation: "证据已关联但尚未评价",
  single_evidence: "证据单一，缺少交叉验证",
  quality_insufficient: "证据质量不足",
};

const GAP_SEVERITY_COLOR: Record<EvidenceGapItem["severity"], string> = {
  high: "bg-red-50 text-red-700 border-red-200",
  medium: "bg-amber-50 text-amber-700 border-amber-200",
  low: "bg-slate-50 text-slate-600 border-slate-200",
};

const PRIORITY_COLOR = {
  high: "bg-red-100 text-red-700",
  medium: "bg-amber-100 text-amber-700",
  low: "bg-slate-100 text-slate-600",
};

const TYPE_COLORS: Record<string, string> = {
  direction_conflict: "bg-rose-50 text-rose-700 border-rose-200",
  reasoning_conflict: "bg-orange-50 text-orange-700 border-orange-200",
  source_conflict: "bg-yellow-50 text-yellow-700 border-yellow-200",
};

export default function ChallengeAIDiagnosis({
  challengeId,
  refreshTick,
  summaryHash: _summaryHash,
}: Props) {
  const [data, setData] = useState<ChallengeAIDiagnosisOutput | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [stale, setStale] = useState(false);
  const loadingRef = useRef(false);
  // 竞态保护：每次发起请求分配单调递增的 requestId，Challenge 切换时置 0
  const requestIdRef = useRef(0);
  const activeRequestIdRef = useRef(0);

  const hash = data?.input_snapshot_hash ?? null;
  const lastGenerated = data?.ai_generated_at
    ? new Date(data.ai_generated_at).toLocaleString()
    : null;

  // refreshTick 变化 → 标记 stale（D8：不自动调 AI）
  useEffect(() => {
    if (data) setStale(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshTick]);

  const handleAnalyze = async () => {
    if (loadingRef.current) return;
    loadingRef.current = true;
    const reqId = ++requestIdRef.current;
    activeRequestIdRef.current = reqId;
    setLoading(true);
    setError(null);
    setStale(false);
    try {
      const result = await api.getChallengeAIDiagnosis(challengeId);
      // 请求身份校验：Challenge 切换或新请求已发起 → 丢弃旧响应
      if (activeRequestIdRef.current !== reqId) return;
      setData(result);
    } catch (e: unknown) {
      if (activeRequestIdRef.current !== reqId) return;
      const msg = e instanceof Error ? e.message : "未知错误";
      setError(msg);
    } finally {
      // 只在本请求仍是当前活动请求时才清理 loading 状态
      if (activeRequestIdRef.current === reqId) {
        setLoading(false);
        loadingRef.current = false;
      }
    }
  };

  // Challenge 切换 → 清空 + 使在途请求失效
  useEffect(() => {
    activeRequestIdRef.current = 0; // 任何在途请求 reqId ≠ 0，都会被身份校验挡住
    loadingRef.current = false;
    setData(null);
    setLoading(false);
    setStale(false);
    setError(null);
  }, [challengeId]);

  return (
    <div className="mt-6 rounded-lg border border-indigo-200 bg-indigo-50/50 p-4">
      <div className="mb-3 flex items-center justify-between">
        <div>
          <h3 className="text-sm font-semibold text-indigo-900">
            🤖 AI 辅助诊断
          </h3>
          <p className="mt-1 text-xs text-slate-500">
            AI 诊断：证据缺口 / 矛盾发现 / 下一步建议
          </p>
        </div>
        <button
          type="button"
          onClick={handleAnalyze}
          disabled={loading}
          className="rounded-md bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white shadow-sm hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {loading ? "分析中..." : data ? "重新分析" : "开始分析"}
        </button>
      </div>

      {/* stale 警告 */}
      {stale && data && (
        <div className="mb-3 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
          ⚠ 诊断可能已过期（数据发生变化），点击上方按钮重新分析
        </div>
      )}

      {/* 加载中 */}
      {loading && (
        <div className="py-4 text-center text-sm text-slate-500">
          AI 正在分析...
        </div>
      )}

      {/* 错误 */}
      {!loading && error && (
        <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
          加载失败：{error}
        </div>
      )}

      {/* 未分析 */}
      {!loading && !error && !data && (
        <div className="py-4 text-center text-sm text-slate-500">
          尚未分析。点击「开始分析」按钮触发 AI 诊断（可能需要几秒）。
        </div>
      )}

      {/* 分析结果 */}
      {!loading && !error && data && (
        <div className="space-y-4">
          {/* 降级提示 */}
          {data.degraded_to_quick && (
            <div className="rounded-md border border-orange-200 bg-orange-50 px-3 py-2 text-xs text-orange-800">
              ⚠ {data.degradation_reason}
            </div>
          )}

          {/* 元信息 */}
          <div className="flex flex-wrap gap-4 text-[11px] text-slate-500">
            <span>激活假设 {data.active_hypotheses_count}</span>
            <span>模型 {data.model_name}</span>
            {lastGenerated && <span>生成于 {lastGenerated}</span>}
          </div>

          {/* 整体证据区域（P2：独立顶层字段，不混入 H1—H6）*/}
          <div className="rounded border border-sky-200 bg-sky-50/50 px-3 py-2">
            <div className="mb-1 flex items-center gap-2">
              <h4 className="text-xs font-semibold text-sky-800">
                🌐 Challenge 整体证据
              </h4>
              <span className="rounded-full bg-sky-100 px-2 py-0.5 text-[10px] text-sky-700">
                {data.overall_evidence_count} 条
              </span>
            </div>
            {data.overall_evidence_summary && (
              <p className="text-[11px] text-sky-700">
                {data.overall_evidence_summary}
              </p>
            )}
            {data.overall_gaps.length > 0 && (
              <div className="mt-2 space-y-1">
                {data.overall_gaps.map((g, i) => (
                  <div
                    key={i}
                    className={`rounded border px-2 py-1 text-[11px] ${GAP_SEVERITY_COLOR[g.severity]}`}
                  >
                    <span className="font-medium">
                      [{GAP_LABEL[g.gap_type]}]
                    </span>
                    {g.reason && <span className="ml-1 opacity-80">· {g.reason}</span>}
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* 缺口 */}
          <div>
            <h4 className="mb-2 text-xs font-semibold text-slate-700">
              🔍 证据缺口（{data.gaps.length}）
            </h4>
            {data.gaps.length === 0 ? (
              <p className="text-xs text-slate-500">暂无明显证据缺口</p>
            ) : (
              <div className="space-y-1.5">
                {data.gaps.map((g, i) => (
                  <div
                    key={i}
                    className={`rounded border px-2.5 py-1.5 text-xs ${GAP_SEVERITY_COLOR[g.severity]}`}
                  >
                    <span className="font-medium">
                      [{GAP_LABEL[g.gap_type]}]
                    </span>{" "}
                    {g.hypothesis_content.length > 40
                      ? g.hypothesis_content.slice(0, 40) + "..."
                      : g.hypothesis_content}
                    {g.reason && <div className="mt-0.5 opacity-70">· {g.reason}</div>}
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* 矛盾 */}
          <div>
            <h4 className="mb-2 text-xs font-semibold text-slate-700">
              ⚡ 证据矛盾（{data.contradictions.length}）
            </h4>
            {data.contradictions.length === 0 ? (
              <p className="text-xs text-slate-500">暂无明显证据矛盾</p>
            ) : (
              <div className="space-y-2">
                {data.contradictions.map((c, i) => (
                  <div
                    key={i}
                    className={`rounded border px-2.5 py-2 text-xs ${TYPE_COLORS[c.contradiction_type] ?? "bg-slate-50 border-slate-200"}`}
                  >
                    <div className="font-medium">
                      [{c.contradiction_type === "direction_conflict"
                        ? "方向冲突"
                        : c.contradiction_type === "reasoning_conflict"
                          ? "理由矛盾"
                          : "来源矛盾"}]{" "}
                      H{c.hypothesis_idx}
                    </div>
                    <div className="mt-1 text-[11px] opacity-80">
                      📎 {c.evidence_a_title ?? `证据 #${c.evidence_a_id}`}{" "}
                      ({c.evidence_a_direction ?? "?"}) vs{" "}
                      📎 {c.evidence_b_title ?? `证据 #${c.evidence_b_id}`}{" "}
                      ({c.evidence_b_direction ?? "?"})
                    </div>
                    {c.ai_judgment && (
                      <div className="mt-1 text-[11px] italic opacity-70">
                        AI 判断：{c.ai_judgment}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* 建议 */}
          <div>
            <h4 className="mb-2 text-xs font-semibold text-slate-700">
              💡 下一步建议（{data.suggestions.length}）
            </h4>
            {data.suggestions.length === 0 ? (
              <p className="text-xs text-slate-500">暂无建议</p>
            ) : (
              <div className="space-y-1.5">
                {data.suggestions.map((s, i) => (
                  <div
                    key={i}
                    className="rounded border border-indigo-200 bg-indigo-50 px-2.5 py-1.5 text-xs"
                  >
                    <span
                      className={`mr-1 inline-block rounded px-1.5 py-0.5 text-[10px] font-medium ${PRIORITY_COLOR[s.priority]}`}
                    >
                      {s.priority === "high"
                        ? "高优先"
                        : s.priority === "medium"
                          ? "中优先"
                          : "低优先"}
                    </span>
                    H{s.target_hypothesis_idx}：{s.description}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
