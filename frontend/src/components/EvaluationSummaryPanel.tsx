/**S3 Phase A：Challenge 级正式 Evaluation 汇总面板。

展示每条 active Hypothesis 的四方向正式评价数量 + 可追溯明细。
数据源：GET /api/challenges/{challenge_id}/evaluation-summary（纯只读）。
*/

import { useEffect, useRef, useState } from "react";
import type {
  ChallengeEvaluationSummary,
  EvaluationDirection,
} from "../types/project";
import { api } from "../api/client";

// ---------- 常量 ----------

const DIRECTION_LABEL: Record<EvaluationDirection, string> = {
  support: "支持",
  contradict: "反驳",
  neutral: "中立",
  uncertain: "不确定",
};

const DIRECTION_STYLE: Record<EvaluationDirection, string> = {
  support: "bg-green-100 text-green-700 border-green-200",
  contradict: "bg-red-100 text-red-700 border-red-200",
  neutral: "bg-slate-100 text-slate-700 border-slate-200",
  uncertain: "bg-amber-100 text-amber-700 border-amber-200",
};

// ---------- 组件 ----------

interface Props {
  challengeId: number;
  /** 每次撤回/恢复/Evaluation 确认后 +1 可强制刷新。 */
  refreshTick?: number;
}

export default function EvaluationSummaryPanel({ challengeId, refreshTick }: Props) {
  const [data, setData] = useState<ChallengeEvaluationSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const _reqId = useRef(0);

  useEffect(() => {
    const myId = ++_reqId.current;
    setLoading(true);
    setError(null);
    api
      .getChallengeEvaluationSummary(challengeId)
      .then((d) => {
        if (_reqId.current !== myId) return;
        setData(d);
      })
      .catch((e) => {
        if (_reqId.current !== myId) return;
        setData(null);
        setError(e.message ?? "加载正式评价汇总失败");
      })
      .finally(() => {
        if (_reqId.current !== myId) return;
        setLoading(false);
      });
  }, [challengeId, refreshTick]);

  if (loading) {
    return (
      <div className="rounded-lg border border-slate-200 bg-white p-4 text-xs text-slate-500">
        加载正式评价汇总中…
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-xs text-red-700">
        正式评价汇总加载失败：{error}
      </div>
    );
  }

  if (!data) return null;

  return (
    <div className="rounded-lg border border-indigo-200 bg-indigo-50/30 p-4 space-y-4">
      {/* 标题 */}
      <div className="flex items-center justify-between">
        <div>
          <div className="text-sm font-semibold text-slate-900">
            📊 正式评价汇总
            <span className="ml-2 text-xs font-normal text-slate-500">
              质询 #{data.challenge_id}
              · 激活中 {data.active_hypotheses} / 总计 {data.total_hypotheses}
            </span>
          </div>
          <div className="text-xs text-slate-500 mt-1">
            仅纳入用户确认的正式证据评价，AI 建议不计入，已撤回假设不展示
          </div>
        </div>
      </div>

      {/* 整体四方向 */}
      <div className="flex items-center gap-2 flex-wrap">
        <span className="text-xs text-slate-500 mr-1">全 Challenge 合计：</span>
        {(["support", "contradict", "neutral", "uncertain"] as EvaluationDirection[]).map(
          (d) => (
            <span
              key={d}
              className={`text-[11px] px-2 py-0.5 rounded-full border font-medium ${DIRECTION_STYLE[d]}`}
            >
              {DIRECTION_LABEL[d]} {data.overall_counts[d]}
            </span>
          ),
        )}
      </div>

      {/* 逐 Hypothesis */}
      <div className="space-y-2">
        {data.hypotheses.map((h) => (
          <HypothesisSummaryRow key={h.hypothesis_idx} h={h} />
        ))}
      </div>
    </div>
  );
}

function HypothesisSummaryRow({
  h,
}: {
  h: ChallengeEvaluationSummary["hypotheses"][number];
}) {
  // 只展示 active
  if (h.hypothesis_status === "withdrawn") return null;

  const total =
    h.counts.support + h.counts.contradict + h.counts.neutral + h.counts.uncertain;

  return (
    <div className="rounded-lg border border-slate-200 bg-white p-3">
      <div className="flex items-start gap-3">
        <span className="shrink-0 w-6 text-slate-400 text-xs">
          H{h.hypothesis_idx + 1}
        </span>
        <div className="flex-1 min-w-0">
          <div className="text-xs text-slate-700">{h.hypothesis_content}</div>
          <div className="mt-2 flex items-center gap-2 flex-wrap">
            {(["support", "contradict", "neutral", "uncertain"] as EvaluationDirection[]).map(
              (d) => (
                <span
                  key={d}
                  className={`text-[11px] px-1.5 py-0.5 rounded border ${DIRECTION_STYLE[d]}`}
                >
                  {DIRECTION_LABEL[d]} {h.counts[d]}
                </span>
              ),
            )}
            {total === 0 && (
              <span className="text-[11px] text-slate-400 italic">
                暂无正式评价
              </span>
            )}
          </div>
        </div>
      </div>

      {/* 可追溯明细 */}
      {h.has_formal_evaluations && h.evaluations.length > 0 && (
        <details className="mt-3 text-xs">
          <summary className="cursor-pointer select-none text-sky-600 hover:text-sky-700">
            查看 {h.evaluations.length} 条正式评价明细 →
          </summary>
          <div className="mt-2 space-y-1.5 pl-2">
            {h.evaluations.map((ev) => (
              <div
                key={ev.evaluation_id}
                className="rounded border border-slate-100 bg-slate-50/50 px-2 py-1.5"
              >
                <div className="flex items-center gap-2 flex-wrap">
                  <span
                    className={`text-[10px] px-1.5 py-0.5 rounded border font-medium ${DIRECTION_STYLE[ev.user_direction]}`}
                  >
                    {DIRECTION_LABEL[ev.user_direction]}
                  </span>
                  <span className="text-slate-400">#{ev.evaluation_id}</span>
                  <span className="text-slate-500">
                    证据 #{ev.evidence_id}
                    {ev.evidence_title ? ` · ${ev.evidence_title}` : ""}
                  </span>
                </div>
                {ev.user_reasoning && (
                  <div className="mt-1 text-[11px] text-slate-600">
                    {ev.user_reasoning}
                  </div>
                )}
                {ev.user_confirmed_at && (
                  <div className="mt-0.5 text-[10px] text-slate-400">
                    {new Date(ev.user_confirmed_at).toLocaleString()}
                  </div>
                )}
              </div>
            ))}
          </div>
        </details>
      )}
    </div>
  );
}
