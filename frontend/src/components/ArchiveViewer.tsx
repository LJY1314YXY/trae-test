/**
 * ArchiveViewer — 审查归档结构化展示组件（只读）。
 *
 * 输入：后端 archive_snapshot 字段 parse 后的 JSON 对象，以及可选的前端上下文。
 * 不调后端，不做写入，不改变数据。
 *
 * archive_snapshot 真实字段（crud.py _build_archive_snapshot）：
 *   {
 *     hypothesis: { content },
 *     evidences: [
 *       { id, name, status, summary, evidence_type, evidence_source,
 *         has_formal_evaluations,
 *         formal_evaluations: [ { evaluation_id, user_direction, user_reasoning, user_confirmed_at } ] }
 *     ],
 *     evaluations: [],           // 永远空数组
 *     assessment: { conclusion, conclusion_reasoning, basis_status, basis_status_detail },
 *     archived_at: ISO timestamp
 *   }
 */

import React from "react";
import {
  CONCLUSION_LABEL,
  CONCLUSION_BADGE,
  BASIS_STATUS_LABEL,
} from "../types/assessment";

type ActionType = "create" | "re_judged" | "text_revision";

interface Props {
  snapshot: any;
  /** History 记录的 action 类型 — 决定标题差异 */
  actionType?: ActionType;
  /** 前端补充的 Challenge 信息（archive_snapshot 不含 Challenge 字段） */
  challengeLabel?: string;
  /** 前端补充的假设编号（archive_snapshot 不含 hypothesis_idx） */
  hypothesisIndex?: number;
}

// Evaluation direction → 中文
const DIR_LABEL: Record<string, string> = {
  support: "支持",
  contradict: "反驳",
  neutral: "中立",
  uncertain: "不确定",
};

// Evaluation status → 中文
const EVAL_STATUS_LABEL: Record<string, string> = {
  user_confirmed: "用户确认",
  ai_suggested: "AI 建议",
  withdrawn: "已撤回",
};

// Evidence status → 中文
const EVIDENCE_STATUS_LABEL: Record<string, string> = {
  pending: "未开始",
  in_progress: "验证中",
  verified: "已验证",
  not_passed: "未通过",
};

const DIR_BADGE: Record<string, string> = {
  support: "bg-green-50 text-green-700 border-green-200",
  contradict: "bg-red-50 text-red-700 border-red-200",
  neutral: "bg-slate-50 text-slate-600 border-slate-200",
  uncertain: "bg-amber-50 text-amber-700 border-amber-200",
};

const STATUS_BADGE: Record<string, string> = {
  user_confirmed: "bg-green-100 text-green-700",
  ai_suggested: "bg-indigo-100 text-indigo-700",
  withdrawn: "bg-zinc-100 text-zinc-400",
};

function safeGet(obj: any, ...keys: (string | number)[]): any {
  let cur: any = obj;
  for (const k of keys) {
    if (cur === null || cur === undefined) return null;
    cur = cur[k];
  }
  return cur;
}

function fmtTs(iso: string | null | undefined): string {
  if (!iso) return "—";
  try {
    return iso.slice(0, 19).replace("T", " ");
  } catch {
    return iso;
  }
}

export default function ArchiveViewer({
  snapshot,
  actionType = "create",
  challengeLabel,
  hypothesisIndex,
}: Props) {
  if (!snapshot || typeof snapshot !== "object") {
    return (
      <div className="text-[11px] text-red-500">归档数据解析失败</div>
    );
  }

  const hypothesis: any = snapshot.hypothesis ?? {};
  const evidences: any[] = Array.isArray(snapshot.evidences)
    ? snapshot.evidences
    : [];
  const assessment: any = snapshot.assessment ?? {};
  const archived_at: string | undefined = snapshot.archived_at;

  const conclusion = assessment.conclusion ?? null;
  const conclusionReasoning = assessment.conclusion_reasoning ?? null;
  const basisStatus = assessment.basis_status ?? null;
  const basisStatusDetail = assessment.basis_status_detail ?? null;

  const conclusionLabel =
    CONCLUSION_LABEL[conclusion as keyof typeof CONCLUSION_LABEL] ??
    conclusion ??
    null;
  const conclusionBadge =
    CONCLUSION_BADGE[conclusion as keyof typeof CONCLUSION_BADGE] ??
    "bg-slate-100 text-slate-600 border-slate-200";

  const basisStatusLabel =
    basisStatus && BASIS_STATUS_LABEL[basisStatus as keyof typeof BASIS_STATUS_LABEL]
      ? BASIS_STATUS_LABEL[basisStatus as keyof typeof BASIS_STATUS_LABEL]
      : null;

  // --- 标题 ---
  const titleText =
    actionType === "text_revision"
      ? "📦 原正式版本归档（修订前快照）"
      : "📦 审查归档副本（提交时快照）";
  const titleHint =
    actionType === "text_revision"
      ? "文字修订不会生成新归档，此处查看的是修订前的原正式版本快照"
      : "此为提交时的历史快照，非当前最新版本";

  return (
    <div className="rounded border border-indigo-200 bg-indigo-50 p-3">
      {/* 归档标题 */}
      <div className="flex items-start justify-between gap-2 mb-3 pb-2 border-b border-indigo-200">
        <div className="min-w-0">
          <div className="text-[10px] font-semibold text-indigo-700 mb-0.5">
            {titleText}
          </div>
          <div className="text-[10px] text-slate-500">{titleHint}</div>
        </div>
        {archived_at && (
          <span className="text-[10px] text-slate-400 shrink-0">
            归档于 {fmtTs(archived_at)}
          </span>
        )}
      </div>

      {/* 1. 审查对象 */}
      <Section title="① 审查对象">
        {challengeLabel && (
          <div className="text-[10px] text-slate-500 mb-1.5">{challengeLabel}</div>
        )}
        <div className="text-[11px]">
          <span className="text-slate-500">假设原文：</span>
          <span className="text-slate-800 font-medium">
            {hypothesis.content ?? "—"}
          </span>
        </div>
        {hypothesisIndex !== undefined && hypothesisIndex !== null && (
          <div className="text-[10px] text-slate-400 mt-0.5">
            假设编号：H{hypothesisIndex + 1}
          </div>
        )}
      </Section>

      {/* 2. 审查结论 */}
      <Section title="② 正式审查结论">
        <div className="flex items-center gap-2 mb-1.5">
          {conclusionLabel ? (
            <span
              className={`text-[11px] px-2 py-0.5 rounded border font-medium ${conclusionBadge}`}
            >
              {conclusionLabel}
            </span>
          ) : (
            <span className="text-[11px] text-slate-400">未设置</span>
          )}
        </div>
        <div className="text-[11px] text-slate-700 whitespace-pre-wrap leading-relaxed">
          {conclusionReasoning?.trim() || "—"}
        </div>
      </Section>

      {/* 3. 依据状态 */}
      <Section title="③ 依据状态">
        <div className="text-[11px] text-slate-700">
          <span className="text-slate-500">状态：</span>
          {basisStatusLabel ? (
            <span className="font-medium">{basisStatusLabel}</span>
          ) : (
            <span className="text-slate-400">未设置</span>
          )}
        </div>
        <div className="text-[11px] text-slate-600 mt-1 whitespace-pre-wrap">
          {basisStatusDetail?.trim() || "—"}
        </div>
      </Section>

      {/* 4. 证据材料 + 正式评价（合并到同一 Section，减少视觉断裂） */}
      <Section title={`④ 证据材料（${evidences.length} 条）`}>
        {evidences.length === 0 ? (
          <div className="text-[11px] text-slate-400 italic">
            本次审查快照中无关联证据
          </div>
        ) : (
          <div className="space-y-2">
            {evidences.map((ev: any, idx: number) => {
              const formalEvals: any[] = Array.isArray(ev.formal_evaluations)
                ? ev.formal_evaluations
                : [];
              return (
                <div
                  key={ev?.id ?? idx}
                  className="bg-white rounded border border-slate-200 p-2"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0 flex-1">
                      <div className="text-[11px] font-semibold text-slate-800">
                        {ev?.name ?? `证据 #${ev?.id ?? "?"}`}
                      </div>
                      {ev?.summary && (
                        <div className="text-[10px] text-slate-500 mt-0.5 line-clamp-2">
                          {ev.summary}
                        </div>
                      )}
                    </div>
                    <div className="flex flex-col items-end gap-1 shrink-0">
                      {ev?.status && (
                        <span className="text-[9px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-500">
                          {EVIDENCE_STATUS_LABEL[ev.status] ?? ev.status}
                        </span>
                      )}
                      {ev?.evidence_type && (
                        <span className="text-[9px] px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-600">
                          {ev.evidence_type}
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Evidence 元信息 */}
                  <div className="flex flex-wrap gap-x-3 gap-y-0.5 mt-1 text-[9px] text-slate-400">
                    {ev?.evidence_source && (
                      <span>来源：{ev.evidence_source}</span>
                    )}
                  </div>

                  {/* 正式评价 —— 遍历 archive_snapshot 中的全部条目 */}
                  {formalEvals.length > 0 ? (
                    <div className="mt-2 pt-1.5 border-t border-dashed border-slate-200 space-y-2">
                      {formalEvals.map((fe: any, feIdx: number) => (
                        <div key={feIdx}>
                          <div className="flex items-center gap-1.5">
                            <span className="text-[9px] text-slate-400">
                              {formalEvals.length > 1
                                ? `正式评价 #${feIdx + 1}：`
                                : "正式评价："}
                            </span>
                            <span
                              className={`text-[9px] px-1.5 py-0.5 rounded border font-medium ${
                                DIR_BADGE[fe.user_direction] ??
                                "bg-slate-100 text-slate-600"
                              }`}
                            >
                              {DIR_LABEL[fe.user_direction] ??
                                fe.user_direction ??
                                "—"}
                            </span>
                            {fe.user_confirmed_at && (
                              <span className="text-[9px] text-slate-400 ml-auto">
                                确认于 {fmtTs(fe.user_confirmed_at)}
                              </span>
                            )}
                          </div>
                          {fe.user_reasoning && (
                            <div className="text-[10px] text-slate-600 whitespace-pre-wrap mt-0.5">
                              {fe.user_reasoning}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="mt-1 text-[9px] text-slate-400 italic">
                      无正式评价（背景证据）
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </Section>
    </div>
  );
}

function Section({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <div className="mb-3 last:mb-0">
      <div className="text-[10px] font-semibold text-indigo-700 mb-1.5">
        {title}
      </div>
      <div className="pl-1">{children}</div>
    </div>
  );
}
