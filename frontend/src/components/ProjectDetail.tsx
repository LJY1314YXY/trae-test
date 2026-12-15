import { useEffect, useMemo, useRef, useState } from "react";
import type {
  ChallengeListItem,
  ChallengeResponse,
  EvidenceListItem,
  ProjectResponse,
} from "../types/project";
import { api } from "../api/client";
import EvidenceSection from "./EvidenceSection";
import HypothesisAssessmentPanel from "./HypothesisAssessmentPanel";
import ArchiveViewer from "./ArchiveViewer";

// ---------- 阶段 2.3：风险归纳类型 ----------

type RiskPriority = "high" | "medium" | "watch";

/** 单条假设的证据核验状态聚合结果。 */
interface HypothesisEvidenceStat {
  hypothesis_idx: number | null; // null 表示整体证据
  total: number;
  pending: number;
  in_progress: number;
  verified: number;
  not_passed: number;
}

interface RiskItem {
  title: string;
  description: string;
  priority: RiskPriority;
  basis: string;          // 分级依据
  evidenceGap: string;   // 证据缺口
  verificationPlan: string; // 建议验证
  sources: string[];      // ["H1", "Q3"]
  category: string;      // hypothesis_type 或 role
  /** 该 RiskItem 覆盖的 hypothesis_idx 集合（用于从 byCategory 反查） */
  hypothesis_indices: number[];
  /** 按假设索引聚合的证据核验统计（可为空数组） */
  evidenceByHypothesis: HypothesisEvidenceStat[];
}

const PRIORITY_META: Record<
  RiskPriority,
  { label: string; badge: string; dot: string; desc: string }
> = {
  high: {
    label: "高优先级",
    badge: "bg-red-100 text-red-700 border-red-200",
    dot: "bg-red-500",
    desc: "原始质询明确指出潜在影响较大，同时关键证据缺失。",
  },
  medium: {
    label: "中优先级",
    badge: "bg-amber-100 text-amber-700 border-amber-200",
    dot: "bg-amber-500",
    desc: "存在明确潜在风险，证据部分缺失或尚未验证。",
  },
  watch: {
    label: "待关注",
    badge: "bg-sky-100 text-sky-700 border-sky-200",
    dot: "bg-sky-500",
    desc: "现有材料暂未显示明显证据缺口，不能解释为风险已排除。",
  },
};

type Props = {
  project: ProjectResponse;
  loading?: boolean;
  error: string | null;
  onEdit: () => void;
  onDelete: () => Promise<void>;
  onBack: () => void;
};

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

const TYPE_LABEL: Record<string, string> = {
  demand: "需求假设",
  user: "用户假设",
  market: "市场假设",
  technology: "技术假设",
  cost: "成本假设",
  operation: "运营假设",
};

const LEVEL_BADGE: Record<string, string> = {
  sufficient: "bg-green-100 text-green-700",
  partial: "bg-amber-100 text-amber-700",
  missing: "bg-red-100 text-red-700",
};
const LEVEL_LABEL: Record<string, string> = {
  sufficient: "证据充分",
  partial: "证据部分",
  missing: "证据缺失",
};

const ROLE_LABEL: Record<string, string> = {
  user: "👤 用户需求",
  market: "🏪 市场竞争",
  technology: "⚙️ 技术实现",
  operation: "📋 运营成本",
};

// ---------- 阶段 2.3：风险归纳核心逻辑（纯函数，无副作用） ----------

/** 取前 40 个字符作为简短标题，避免过长 */
function _short(text: string | undefined | null, max = 40): string {
  const s = (text ?? "").trim();
  if (!s) return "";
  return s.length > max ? s.slice(0, max - 1) + "…" : s;
}

/** 判断一个 risk 描述是否"看起来比较严重"（启发式） */
function _looksSerious(text: string | undefined | null): boolean {
  const s = (text ?? "").toLowerCase();
  if (!s) return false;
  const keywords = [
    "失败", "崩溃", "爆炸", "安全", "泄漏", "合规",
    "无法", "不可行", "做不到", "风险高", "严重", "致命",
    "损失", "亏损", "烧钱", "没人用", "无法接受",
  ];
  return keywords.some((k) => s.includes(k));
}

/**
 * 根据 evidence_level 和是否有对应 category 的 question 风险信号判断优先级。
 *
 * 规则（用户指令明确）：
 *   - high  : evidence 缺失 AND 存在同 category 的明确风险描述
 *   - medium: evidence 部分 或 有明确风险但 evidence 充分
 *   - watch : 现有材料暂未显示明显证据缺口（不解释为排除）
 */
function _judgePriority(
  evidenceLevel: string | undefined,
  hasMatchingQuestionRisk: boolean,
  riskLooksSerious: boolean,
): RiskPriority {
  const level = evidenceLevel ?? "";
  if (level === "missing") {
    // 证据缺失。如果还有明确风险信号 → 高优先级；否则保守判中
    if (hasMatchingQuestionRisk && riskLooksSerious) return "high";
    return "medium";
  }
  if (level === "partial") {
    // 证据部分缺失，保守判中
    return "medium";
  }
  // sufficient / 未知 / 空
  if (hasMatchingQuestionRisk) {
    // 即使证据"充分"，有明确风险质询说明仍有关注点
    return "watch";
  }
  return "watch"; // 不武断说"没有风险"
}

function _basisText(
  evidenceLevel: string | undefined,
  hasMatchingQuestionRisk: boolean,
  priority: RiskPriority,
): string {
  const level = evidenceLevel ?? "(未提供)";
  const levelLabel =
    level === "sufficient"
      ? "证据充分"
      : level === "partial"
        ? "证据部分"
        : level === "missing"
          ? "证据缺失"
          : level;

  const parts: string[] = [];
  parts.push(`原始证据状态：${levelLabel}`);
  if (hasMatchingQuestionRisk) {
    parts.push("存在针对同主题的反向质询，指出潜在风险");
  } else {
    parts.push("未发现同主题的额外质询信号");
  }
  if (priority === "high") {
    parts.push("综合判断：证据缺失 + 明确风险描述 → 优先验证");
  } else if (priority === "medium") {
    parts.push("综合判断：存在风险信号，需要补充验证");
  } else {
    parts.push("综合判断：现有信息不足以判定为排除风险，建议持续关注");
  }
  return parts.join("；");
}

/** 阶段 2.3 主函数：从 ChallengeResponse 聚合出风险条目。
 *
 * evidences 和 challengeId 可选：
 *   - 两者都传入且 challengeId 有效 → 读取当前 Challenge 的真实 Evidence 数据，
 *     追加 evidenceByHypothesis 聚合结果；
 *   - evidences 为 null/undefined/空数组，或 challengeId 为 null →
 *     自动退化到"只有 AI 原始评估"的行为，evidenceByHypothesis 全为空数组。
 */
export function buildRiskSummary(
  resp: ChallengeResponse,
  evidences?: EvidenceListItem[] | null,
  challengeId?: number | null,
): RiskItem[] {
  const hypotheses = resp.hypotheses ?? [];
  const questions = resp.questions ?? [];

  if (hypotheses.length === 0 && questions.length === 0) {
    return [];
  }

  // Step 1: 为每个 hypothesis 构造一个"候选风险源"
  // key = hypothesis_type，value = 该类别下所有 hypothesis 的聚合信息
  const byCategory = new Map<
    string,
    {
      hypothesisRisks: Array<{
        idx: number;
        content: string;
        whyNeeded: string;
        evidenceLevel: string;
        currentEvidence: string;
        suggestion: string;
      }>;
      questionRisks: Array<{
        idx: number;
        risk: string;
        reason: string;
        evidenceNeeded: string;
        verificationMethod: string;
      }>;
    }
  >();

  for (let i = 0; i < hypotheses.length; i++) {
    const h = hypotheses[i];
    const cat = h.hypothesis_type ?? "other";
    if (!byCategory.has(cat))
      byCategory.set(cat, { hypothesisRisks: [], questionRisks: [] });
    byCategory.get(cat)!.hypothesisRisks.push({
      idx: i,
      content: h.content ?? "",
      whyNeeded: h.why_needed ?? "",
      evidenceLevel: h.evidence_level ?? "",
      currentEvidence: h.current_evidence ?? "",
      suggestion: h.suggestion ?? "",
    });
  }

  // Step 2: 把 question 的 risk 也挂到对应 category（role 映射到 hypothesis_type）
  // role → hypothesis_type 的映射不是 1:1，但我们可以做 best-effort：
  //   user → user, market → market, technology → technology
  //   operation → 同时覆盖 cost / operation（因为 operation role 常常关成本假设）
  const roleToCategories: Record<string, string[]> = {
    user: ["user", "demand"],
    market: ["market"],
    technology: ["technology"],
    operation: ["operation", "cost"],
  };

  for (let i = 0; i < questions.length; i++) {
    const q = questions[i];
    const roles = roleToCategories[q.role] ?? [];
    // 如果 role 不认识，放一个独立 category（"role:" 前缀）
    const cats =
      roles.length > 0 ? roles : [`role:${q.role ?? "unknown"}`];
    for (const cat of cats) {
      if (!byCategory.has(cat))
        byCategory.set(cat, { hypothesisRisks: [], questionRisks: [] });
      byCategory.get(cat)!.questionRisks.push({
        idx: i,
        risk: q.risk ?? "",
        reason: q.reason ?? "",
        evidenceNeeded: q.evidence_needed ?? "",
        verificationMethod: q.verification_method ?? "",
      });
    }
  }

  // Step 3: 每个 category 产出一个 RiskItem
  const result: RiskItem[] = [];
  for (const [cat, data] of byCategory.entries()) {
    const hypoCount = data.hypothesisRisks.length;
    const qCount = data.questionRisks.length;
    if (hypoCount === 0 && qCount === 0) continue;

    // 聚合优先级取最"严重"的 hypothesis
    //（同一 category 下，evidence_level 最差的那个决定优先级基线）
    let worstEvidence: string | undefined;
    for (const h of data.hypothesisRisks) {
      if (!worstEvidence) worstEvidence = h.evidenceLevel;
      else if (h.evidenceLevel === "missing") worstEvidence = "missing";
      else if (h.evidenceLevel === "partial" && worstEvidence !== "missing")
        worstEvidence = "partial";
    }

    const hasMatchingQuestionRisk = qCount > 0;
    const riskLooksSerious = data.questionRisks.some((q) =>
      _looksSerious(q.risk),
    );

    const priority = _judgePriority(
      worstEvidence,
      hasMatchingQuestionRisk,
      riskLooksSerious,
    );

    // 标题取 category 下第一个 hypothesis 或 question 的简短内容
    const titleHypo = data.hypothesisRisks[0];
    const titleQ = data.questionRisks[0];
    const categoryLabel = TYPE_LABEL[cat] ?? cat;
    let title = "";
    if (titleHypo) {
      title = _short(titleHypo.content, 40);
    } else if (titleQ) {
      title = _short(titleQ.risk || titleQ.reason, 40);
    }
    if (!title) title = categoryLabel;
    title = `${categoryLabel}：${title}`;

    // 描述：hypothesis 的 why_needed + question 的 risk
    const descParts: string[] = [];
    if (data.hypothesisRisks.length > 0) {
      const h0 = data.hypothesisRisks[0];
      descParts.push(`【假设】${h0.content}`);
      if (h0.whyNeeded) descParts.push(`需要验证的原因：${h0.whyNeeded}`);
    }
    if (data.questionRisks.length > 0) {
      const q0 = data.questionRisks[0];
      if (q0.risk) descParts.push(`【潜在风险】${q0.risk}`);
    }
    const description = descParts.join("。") || "(无可归纳内容)";

    // 证据缺口：hypothesis 的 current_evidence 缺失 + question 的 evidence_needed
    const gapParts: string[] = [];
    for (const h of data.hypothesisRisks) {
      if (h.evidenceLevel === "missing") {
        gapParts.push(`H${h.idx + 1}：标记为证据缺失（当前仅"${h.currentEvidence || "未提供"}"）`);
      } else if (h.evidenceLevel === "partial") {
        gapParts.push(`H${h.idx + 1}：证据部分覆盖（当前"${h.currentEvidence || "—"}"）`);
      }
    }
    for (const q of data.questionRisks) {
      if (q.evidenceNeeded) gapParts.push(`Q${q.idx + 1}：需补充「${q.evidenceNeeded}」`);
    }
    const evidenceGap =
      gapParts.length > 0
        ? gapParts.join("；")
        : "现有质询未明确指出该类别的具体证据缺口。";

    // 验证建议
    const verifyParts: string[] = [];
    for (const h of data.hypothesisRisks) {
      if (h.suggestion) verifyParts.push(`H${h.idx + 1}：${h.suggestion}`);
    }
    for (const q of data.questionRisks) {
      if (q.verificationMethod)
        verifyParts.push(`Q${q.idx + 1}：${q.verificationMethod}`);
    }
    const verificationPlan =
      verifyParts.length > 0
        ? verifyParts.join("；")
        : "暂无可提取的验证建议，请回到原始质询查看。";

    // 来源编号
    const sources: string[] = [];
    for (const h of data.hypothesisRisks) sources.push(`H${h.idx + 1}`);
    for (const q of data.questionRisks) sources.push(`Q${q.idx + 1}`);

    // 本 RiskItem 覆盖的 hypothesis_idx 集合（来自 data.hypothesisRisks）
    const hypothesis_indices = data.hypothesisRisks.map((h) => h.idx);

    // Step 3.5: 追加 evidence 聚合（严格过滤 challengeId）
    // 只要 challengeId 非空且本 RiskItem 覆盖了 hypothesis，就为每个 hypothesis_idx
    // 建统计桶（哪怕 evidences 为空数组也生成 total=0 的桶，让 RiskCard 能显示"暂无登记证据"）
    let evidenceByHypothesis: HypothesisEvidenceStat[] = [];
    if (challengeId != null && hypothesis_indices.length > 0) {
      // evidences 为 null/undefined 时兜底为空数组 → filtered 为空
      const evList = evidences ?? [];
      const filtered = evList.filter(
        (ev) => ev.challenge_id === challengeId,
      );
      // 为 hypothesis_indices 中每个 idx 建桶（哪怕 filtered 为空也会生成 total=0 的桶）
      evidenceByHypothesis = hypothesis_indices.map((idx) => {
        const stat: HypothesisEvidenceStat = {
          hypothesis_idx: idx,
          total: 0,
          pending: 0,
          in_progress: 0,
          verified: 0,
          not_passed: 0,
        };
        for (const ev of filtered) {
          if (ev.hypothesis_idx !== idx) continue;
          stat.total += 1;
          const s = ev.status;
          if (s === "pending") stat.pending += 1;
          else if (s === "in_progress") stat.in_progress += 1;
          else if (s === "verified") stat.verified += 1;
          else if (s === "not_passed") stat.not_passed += 1;
        }
        return stat;
      });
    }

    result.push({
      title,
      description,
      priority,
      basis: _basisText(worstEvidence, hasMatchingQuestionRisk, priority),
      evidenceGap,
      verificationPlan,
      sources,
      category: cat,
      hypothesis_indices,
      evidenceByHypothesis,
    });
  }

  // Step 4: 按优先级排序（high → medium → watch）
  const order: Record<RiskPriority, number> = { high: 0, medium: 1, watch: 2 };
  result.sort((a, b) => order[a.priority] - order[b.priority]);

  return result;
}

// ---------- 子组件 ----------

function HypothesisCard({
  h,
  idx,
  active,
  onSelect,
}: {
  h: ChallengeResponse["hypotheses"][number];
  idx: number;
  active?: boolean;
  onSelect?: (idx: number) => void;
}) {
  const isWithdrawn = h.status === "withdrawn";
  const clickable = !!onSelect && !isWithdrawn;
  return (
    <button
      type="button"
      onClick={clickable ? () => onSelect!(idx) : undefined}
      disabled={!clickable}
      className={`w-full rounded-lg border bg-white p-4 text-left transition-all ${
        isWithdrawn
          ? "border-slate-200 opacity-60 cursor-not-allowed"
          : active
            ? "border-indigo-400 ring-2 ring-indigo-200 shadow-sm"
            : clickable
              ? "border-slate-200 hover:border-indigo-300 hover:shadow-sm cursor-pointer"
              : "border-slate-200"
      }`}
    >
      <div className="flex items-start justify-between gap-3 mb-2">
        <div className="text-sm font-semibold text-slate-900 leading-snug">
          H{idx + 1}. {h.content}
          {isWithdrawn && (
            <span className="ml-2 text-[11px] px-1.5 py-0.5 rounded bg-slate-200 text-slate-500 font-normal">
              已撤回
            </span>
          )}
        </div>
        <div className="flex gap-1.5 shrink-0">
          <span className="text-[11px] px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 font-medium">
            {TYPE_LABEL[h.hypothesis_type] ?? h.hypothesis_type}
          </span>
          <span
            className={`text-[11px] px-2 py-0.5 rounded-full font-medium ${
              LEVEL_BADGE[h.evidence_level] ?? "bg-slate-100 text-slate-600"
            }`}
          >
            {LEVEL_LABEL[h.evidence_level] ?? h.evidence_level}
          </span>
        </div>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
        <div>
          <div className="text-slate-500 font-medium mb-0.5">为什么需要验证</div>
          <div className="text-slate-700">{h.why_needed || "—"}</div>
        </div>
        <div>
          <div className="text-slate-500 font-medium mb-0.5">当前已有证据</div>
          <div className="text-slate-700">{h.current_evidence || "—"}</div>
        </div>
        <div className="md:col-span-2">
          <div className="text-slate-500 font-medium mb-0.5">建议验证方式</div>
          <div className="text-slate-700">{h.suggestion || "—"}</div>
        </div>
      </div>
    </button>
  );
}

function QuestionCard({
  q,
  idx,
}: {
  q: ChallengeResponse["questions"][number];
  idx: number;
}) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4">
      <div className="flex items-start justify-between gap-3 mb-2">
        <div className="text-sm font-semibold text-slate-900 leading-snug">
          Q{idx + 1}. {q.question}
        </div>
        <span className="text-[11px] px-2 py-0.5 rounded-full bg-purple-50 text-purple-700 font-medium shrink-0">
          {ROLE_LABEL[q.role] ?? q.role}
        </span>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
        <div>
          <div className="text-slate-500 font-medium mb-0.5">质疑原因</div>
          <div className="text-slate-700">{q.reason || "—"}</div>
        </div>
        <div>
          <div className="text-slate-500 font-medium mb-0.5">潜在风险</div>
          <div className="text-slate-700">{q.risk || "—"}</div>
        </div>
        <div>
          <div className="text-slate-500 font-medium mb-0.5">需要补充的证据</div>
          <div className="text-slate-700">{q.evidence_needed || "—"}</div>
        </div>
        <div>
          <div className="text-slate-500 font-medium mb-0.5">建议验证方法</div>
          <div className="text-slate-700">{q.verification_method || "—"}</div>
        </div>
      </div>
    </div>
  );
}

// ---------- 阶段 2.3：风险总览 ----------

function RiskCard({ risk }: { risk: RiskItem }) {
  const meta = PRIORITY_META[risk.priority];
  // 判断是否有任何假设的证据统计（哪怕 total=0 也要展示"暂无登记证据"）
  const hasAnyHypothesis = risk.evidenceByHypothesis.length > 0;

  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4">
      <div className="flex items-start justify-between gap-3 mb-2">
        <div className="flex items-start gap-2 min-w-0">
          <span className={`mt-1.5 w-2 h-2 rounded-full shrink-0 ${meta.dot}`} />
          <div className="text-sm font-semibold text-slate-900 leading-snug truncate">
            {risk.title}
          </div>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <span
            className={`text-[11px] px-2 py-0.5 rounded-full font-medium border ${meta.badge}`}
          >
            {meta.label}
          </span>
          {risk.sources.length > 0 && (
            <span className="text-[11px] text-slate-500">
              来源 {risk.sources.join(", ")}
            </span>
          )}
        </div>
      </div>

      <div className="text-xs text-slate-700 mb-3 leading-relaxed">
        {risk.description}
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
        <div>
          <div className="text-slate-500 font-medium mb-0.5">分级依据</div>
          <div className="text-slate-700 leading-relaxed">{risk.basis}</div>
        </div>
        <div>
          <div className="text-slate-500 font-medium mb-0.5">证据缺口</div>
          <div className="text-slate-700 leading-relaxed">{risk.evidenceGap}</div>
        </div>
        <div className="md:col-span-2">
          <div className="text-slate-500 font-medium mb-0.5">建议验证</div>
          <div className="text-slate-700 leading-relaxed">
            {risk.verificationPlan}
          </div>
        </div>
      </div>

      {/* ========== 用户实际证据核验现状（M4 新增） ========== */}
      {hasAnyHypothesis && (
        <div className="mt-3 pt-3 border-t border-slate-100">
          <div className="flex items-center justify-between mb-1.5">
            <div className="text-[11px] text-slate-500 font-medium uppercase tracking-wide">
              📝 用户证据核验现状
            </div>
            <div className="text-[10px] text-slate-400 leading-relaxed max-w-[60%] text-right">
              仅反映材料核验进度，不代表对假设的支持或反驳方向
            </div>
          </div>
          <div className="space-y-1.5">
            {risk.evidenceByHypothesis.map((stat) => {
              const idxLabel = stat.hypothesis_idx === null
                ? "整体关联证据"
                : `H${stat.hypothesis_idx + 1}`;
              if (stat.total === 0) {
                return (
                  <div
                    key={`${stat.hypothesis_idx ?? "overall"}`}
                    className="flex items-center gap-2 text-[11px] text-slate-400"
                  >
                    <span className="font-mono shrink-0">{idxLabel}</span>
                    <span>暂无登记证据</span>
                  </div>
                );
              }
              return (
                <div
                  key={`${stat.hypothesis_idx ?? "overall"}`}
                  className="flex items-center gap-2 text-[11px]"
                >
                  <span className="font-mono text-slate-600 shrink-0 w-16">
                    {idxLabel}
                  </span>
                  <span className="text-slate-500">共 {stat.total}</span>
                  {stat.pending > 0 && (
                    <span className="px-1.5 py-0.5 rounded-full bg-slate-100 text-slate-600">
                      待 {stat.pending}
                    </span>
                  )}
                  {stat.in_progress > 0 && (
                    <span className="px-1.5 py-0.5 rounded-full bg-sky-100 text-sky-700">
                      验 {stat.in_progress}
                    </span>
                  )}
                  {stat.verified > 0 && (
                    <span className="px-1.5 py-0.5 rounded-full bg-green-100 text-green-700">
                      通 {stat.verified}
                    </span>
                  )}
                  {stat.not_passed > 0 && (
                    <span className="px-1.5 py-0.5 rounded-full bg-red-100 text-red-700">
                      未 {stat.not_passed}
                    </span>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}

function RiskSummaryBlock({
  result,
  evidences,
  challengeId,
  evidencesLoading,
  evidencesError,
}: {
  result: ChallengeResponse;
  evidences?: EvidenceListItem[] | null;
  challengeId?: number | null;
  evidencesLoading?: boolean;
  evidencesError?: string | null;
}) {
  // useMemo 避免每次 render 重新聚合
  const risks = useMemo(
    () => buildRiskSummary(result, evidences ?? null, challengeId ?? null),
    [result, evidences, challengeId],
  );

  // ========== M3: 整体关联证据（hypothesis_idx=null）独立统计 ==========
  const overallStat = useMemo(() => {
    if (challengeId == null || !evidences || evidences.length === 0) return null;
    const filtered = evidences.filter(
      (ev) => ev.challenge_id === challengeId && ev.hypothesis_idx === null,
    );
    if (filtered.length === 0) return null;
    const stat: HypothesisEvidenceStat = {
      hypothesis_idx: null,
      total: filtered.length,
      pending: 0,
      in_progress: 0,
      verified: 0,
      not_passed: 0,
    };
    for (const ev of filtered) {
      const s = ev.status;
      if (s === "pending") stat.pending += 1;
      else if (s === "in_progress") stat.in_progress += 1;
      else if (s === "verified") stat.verified += 1;
      else if (s === "not_passed") stat.not_passed += 1;
    }
    return stat;
  }, [evidences, challengeId]);

  return (
    <div className="rounded-xl border border-amber-200 bg-amber-50/40 p-5">
      <div className="flex items-start justify-between gap-3 mb-1">
        <div>
          <div className="text-xs text-amber-700 font-medium uppercase tracking-wide">
            📊 关键风险总览（基于本次质询结果聚合）
          </div>
          <div className="text-xs text-slate-500 mt-1 leading-relaxed">
            以下内容由前端从原始假设和质询中按规则归纳而成，未经 AI
            二次分析。风险等级不代表经过科学验证的客观结论，请结合原始质询内容自行判断。
          </div>
        </div>
        <span className="text-[11px] px-2 py-0.5 rounded-full bg-amber-100 text-amber-700 font-medium shrink-0">
          {risks.length} 项
        </span>
      </div>

      {/* 证据加载状态提示 */}
      {evidencesLoading && (
        <div className="mt-2 text-xs text-slate-500">证据加载中…</div>
      )}
      {evidencesError && (
        <div className="mt-2 text-xs rounded-lg bg-red-50 border border-red-200 text-red-700 px-3 py-2">
          证据加载失败：{evidencesError}
        </div>
      )}

      {risks.length === 0 ? (
        <div className="mt-3 text-sm text-slate-500">
          本次质询未能提取出可归纳的风险条目（原始质询结果为空）。
        </div>
      ) : (
        <div className="mt-3 space-y-2.5">
          {risks.map((r, i) => (
            <RiskCard key={`${r.category}-${i}`} risk={r} />
          ))}
        </div>
      )}

      {/* ========== M3: 整体关联证据独立展示块 ========== */}
      {overallStat && (
        <div className="mt-4 pt-3 border-t border-amber-200/60">
          <div className="text-[11px] text-slate-600 font-medium uppercase tracking-wide mb-2">
            🌐 本次质询整体关联证据（不针对某条具体假设）
          </div>
          <div className="flex items-center gap-3 text-[12px]">
            <span className="text-slate-600">共 {overallStat.total}</span>
            {overallStat.pending > 0 && (
              <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-600">
                待核验 {overallStat.pending}
              </span>
            )}
            {overallStat.in_progress > 0 && (
              <span className="px-2 py-0.5 rounded-full bg-sky-100 text-sky-700">
                核验中 {overallStat.in_progress}
              </span>
            )}
            {overallStat.verified > 0 && (
              <span className="px-2 py-0.5 rounded-full bg-green-100 text-green-700">
                已核验 {overallStat.verified}
              </span>
            )}
            {overallStat.not_passed > 0 && (
              <span className="px-2 py-0.5 rounded-full bg-red-100 text-red-700">
                未通过 {overallStat.not_passed}
              </span>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function ChallengeResultBlock({
  result,
  evidences,
  challengeId,
  evidencesLoading,
  evidencesError,
  activeHypothesisIdx,
  onSelectHypothesis,
  showHypotheses = true,
}: {
  result: ChallengeResponse;
  evidences?: EvidenceListItem[] | null;
  challengeId?: number | null;
  evidencesLoading?: boolean;
  evidencesError?: string | null;
  activeHypothesisIdx?: number | null;
  onSelectHypothesis?: (idx: number | null) => void;
  /** Phase B: 是否渲染 HypothesisCard 列表（区域③独立展示时传 false） */
  showHypotheses?: boolean;
}) {
  return (
    <div className="rounded-xl border border-indigo-200 bg-indigo-50/40 p-5 space-y-5">
      <div className="flex items-center justify-between">
        <div>
          <div className="text-xs text-indigo-700 font-medium uppercase tracking-wide">
            AI 反向质询结果
          </div>
          <div className="text-sm text-slate-600 mt-0.5">
            模型 {result.model_name} · 生成于 {fmtDate(result.created_at)}
          </div>
        </div>
        <span className="text-[11px] px-2 py-0.5 rounded-full bg-green-100 text-green-700 font-medium">
          质询成功
        </span>
      </div>

      {showHypotheses && (
        <div>
          <div className="flex items-center justify-between mb-2">
            <div className="text-sm font-semibold text-slate-900">
              创业假设拆解（{result.hypotheses.length} 条）
            </div>
            {onSelectHypothesis && (
              <span className="text-[11px] text-slate-500">
                点击活跃的假设开始审查
              </span>
            )}
          </div>
          <div className="space-y-2.5">
            {result.hypotheses.map((h, i) => (
              <HypothesisCard
                key={i}
                h={h}
                idx={i}
                active={activeHypothesisIdx === i}
                onSelect={onSelectHypothesis ? () => onSelectHypothesis(i) : undefined}
              />
            ))}
          </div>
        </div>
      )}

      {/* 阶段 2.3：风险总览 —— 假设拆解之后，四角色质询之前 */}
      <RiskSummaryBlock
        result={result}
        evidences={evidences}
        challengeId={challengeId}
        evidencesLoading={evidencesLoading}
        evidencesError={evidencesError}
      />

      <div>
        <div className="text-sm font-semibold text-slate-900 mb-2">
          四角色反向质询（{result.questions.length} 条）
        </div>
        <div className="space-y-2.5">
          {result.questions.map((q, i) => (
            <QuestionCard key={i} q={q} idx={i} />
          ))}
        </div>
      </div>
    </div>
  );
}

// ---------- 主组件 ----------

// ---------- Phase A：四区域导航 ----------

type SectionKey = "info" | "challenge" | "evidence" | "assessment";

const SECTIONS: { key: SectionKey; label: string; icon: string }[] = [
  { key: "info", label: "方案信息", icon: "📋" },
  { key: "challenge", label: "AI 反向质询", icon: "🤖" },
  { key: "evidence", label: "假设 & 证据", icon: "📝" },
  { key: "assessment", label: "假设审查", icon: "🎯" },
];

// ---------- 主组件 ----------

export default function ProjectDetail({
  project,
  loading,
  error,
  onEdit,
  onDelete,
  onBack,
}: Props) {
  const [confirming, setConfirming] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [delErr, setDelErr] = useState<string | null>(null);

  // ====== Phase A：四区域导航 ======
  const [activeSection, setActiveSection] = useState<SectionKey>("info");

  // ====== Phase A：Challenge 列表（ProjectDetail 统一持有，后端 created_at DESC）======
  const [challenges, setChallenges] = useState<ChallengeListItem[]>([]);
  const [challengesLoading, setChallengesLoading] = useState(false);

  // ====== 阶段 2.2 Challenge 相关状态 ======
  const [challengeLoading, setChallengeLoading] = useState(false);
  const [challengeError, setChallengeError] = useState<string | null>(null);
  const [latestChallenge, setLatestChallenge] = useState<ChallengeResponse | null>(
    null,
  );
  const [historyOpen, setHistoryOpen] = useState(false);
  const [history, setHistory] = useState<ChallengeListItem[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [selectedHistoryId, setSelectedHistoryId] = useState<number | null>(null);
  const [selectedHistory, setSelectedHistory] = useState<ChallengeResponse | null>(
    null,
  );
  const [selectedHistoryLoading, setSelectedHistoryLoading] = useState(false);

  // ====== Phase A：区域③ Challenge 选择（ProjectDetail 唯一持有）======
  const [selectedChallengeId, setSelectedChallengeId] = useState<number | null>(null);
  const [selectedChallengeDetail, setSelectedChallengeDetail] =
    useState<ChallengeResponse | null>(null);
  const [selectedChallengeDetailLoading, setSelectedChallengeDetailLoading] =
    useState(false);
  const _activeDetailReqId = useRef(0);

  // ====== Phase A：区域④独立 Challenge + Hypothesis 双层选择 ======
  const [assessmentChallengeId, setAssessmentChallengeId] = useState<number | null>(null);
  const [assessmentChallengeDetail, setAssessmentChallengeDetail] =
    useState<ChallengeResponse | null>(null);
  const [assessmentChallengeLoading, setAssessmentChallengeLoading] =
    useState(false);
  const [assessmentHypothesisIdx, setAssessmentHypothesisIdx] =
    useState<number | null>(null);
  const _activeAssessmentDetailReqId = useRef(0);
  // 初始化只跑一次的开关
  const [assessmentInitDone, setAssessmentInitDone] = useState(false);

  // ====== M1: Evidence 数据（ProjectDetail 统一持有）======
  const [evidences, setEvidences] = useState<EvidenceListItem[]>([]);
  const [evidencesLoading, setEvidencesLoading] = useState(false);
  const [evidencesError, setEvidencesError] = useState<string | null>(null);
  const _activeEvidenceReqId = useRef(0);

  // ====== S4 AI 审查草案 V1：每次 Assessment 提交 / 撤回 / 恢复后 +1，驱动 AssessmentPanel 刷新 ======
  const [assessmentRefreshTick, setAssessmentRefreshTick] = useState(0);

  // ====== Phase 3：withdrawn Hypothesis 只读历史 Modal ======
  const [showWithdrawnHistory, setShowWithdrawnHistory] = useState(false);
  const [withdrawnHistoryChallengeId, setWithdrawnHistoryChallengeId] = useState<number | null>(null);
  const [withdrawnHistoryIdx, setWithdrawnHistoryIdx] = useState<number | null>(null);
  const [withdrawnHistoryList, setWithdrawnHistoryList] = useState<unknown[]>([]);
  const [withdrawnHistoryLoading, setWithdrawnHistoryLoading] = useState(false);
  const [withdrawnArchiveId, setWithdrawnArchiveId] = useState<number | null>(null);
  const [withdrawnArchiveContent, setWithdrawnArchiveContent] = useState<string | null>(null);
  const [withdrawnArchiveLoading, setWithdrawnArchiveLoading] = useState(false);
  // 探测 withdrawn History 对应的 archive_snapshot 存在性
  const [withdrawnArchiveExistsMap, setWithdrawnArchiveExistsMap] = useState<
    Record<number, boolean | null>
  >({});
  const [withdrawnArchiveProbeErr, setWithdrawnArchiveProbeErr] = useState<
    Record<number, string>
  >({});

  // ====== Phase A：succeededChallenges 计算（保留后端 created_at DESC 顺序）======
  const succeededChallenges = useMemo(
    () => challenges.filter((c) => c.status === "succeeded"),
    [challenges],
  );

  // ====== Phase A：加载 Challenge 列表 ======
  async function loadChallenges() {
    setChallengesLoading(true);
    try {
      const items = await api.listChallenges(project.id);
      setChallenges(items);
    } catch (err) {
      console.warn("loadChallenges failed", err);
    } finally {
      setChallengesLoading(false);
    }
  }

  // ====== Phase A：初始加载 + project.id 变化时刷新 ======
  useEffect(() => {
    loadChallenges();
    loadHistory();
    refreshEvidences();
    // latestChallenge 保持原有的加载逻辑（handleStartChallenge 成功后 setLatestChallenge）
    // 这里只负责列表和历史
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project.id]);

  // ====== Phase A：区域③ selectedChallengeId 自动选中最新 ======
  // 只在 selectedChallengeId 为空时自动选中，用户手动选后不覆盖
  useEffect(() => {
    const currentExists =
      selectedChallengeId !== null &&
      succeededChallenges.some((c) => c.id === selectedChallengeId);

    if (
      !currentExists &&
      succeededChallenges.length > 0 &&
      selectedChallengeId === null
    ) {
      // 用后端 created_at DESC 返回顺序 — 最新在索引 0
      setSelectedChallengeId(succeededChallenges[0].id);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [succeededChallenges]);

  // ====== Phase A：区域③ Challenge 详情加载（selectedChallengeId 变化触发）======
  useEffect(() => {
    if (selectedChallengeId === null) {
      setSelectedChallengeDetail(null);
      setSelectedChallengeDetailLoading(false);
      return;
    }
    // 修正 2: A→B 切换时立即清空旧详情 + 旧依赖状态
    setSelectedChallengeDetail(null);
    let cancelled = false;
    const myReqId = ++_activeDetailReqId.current;
    setSelectedChallengeDetailLoading(true);

    api
      .getChallenge(selectedChallengeId)
      .then((data) => {
        if (_activeDetailReqId.current !== myReqId) return;
        if (cancelled) return;
        setSelectedChallengeDetail(data);
      })
      .catch((err) => {
        if (_activeDetailReqId.current !== myReqId) return;
        if (cancelled) return;
        console.warn("load selected challenge detail failed", err);
        setSelectedChallengeDetail(null);
      })
      .finally(() => {
        if (_activeDetailReqId.current === myReqId) {
          setSelectedChallengeDetailLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedChallengeId]);

  // ====== Phase A：区域④ 初始化 useEffect（只跑一次，带门控）======
  // 修正 1: 只有 activeSection === "assessment" 时才执行；区分加载中 vs 加载完成空列表
  useEffect(() => {
    // 门控 1: 区域④未激活 — 不初始化
    if (activeSection !== "assessment") return;
    // 门控 2: Challenge 列表还在加载 — 等它完成
    if (challengesLoading) return;
    // 门控 3: 已初始化过 — 不重复
    if (assessmentInitDone) return;
    // 门控 4: 加载完成但没有成功记录 — 空态，不标记 initialized（留给未来 Challenge 完成后重跑）
    if (succeededChallenges.length === 0) return;

    // 三档优先级：区域③当前有有效选择 → 最新成功记录
    const region3HasValid =
      selectedChallengeId !== null &&
      succeededChallenges.some((c) => c.id === selectedChallengeId);

    const chosen = region3HasValid
      ? selectedChallengeId!
      : succeededChallenges[0].id;

    setAssessmentChallengeId(chosen);
    setAssessmentInitDone(true); // 标记已初始化，后续 effect 不再覆盖
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    assessmentInitDone,
    succeededChallenges,
    activeSection,
    challengesLoading,
  ]);

  // ====== Phase A：区域④ Challenge 失效检测 — 只有 assessmentChallengeId 不在 succeededChallenges 里才自动重选 ======
  useEffect(() => {
    if (assessmentChallengeId === null) return;
    const stillValid = succeededChallenges.some(
      (c) => c.id === assessmentChallengeId,
    );
    if (!stillValid && succeededChallenges.length > 0) {
      setAssessmentChallengeId(succeededChallenges[0].id);
    }
  }, [succeededChallenges, assessmentChallengeId]);

  // ====== Phase A：区域④ Challenge 详情加载（assessmentChallengeId 变化触发）======
  useEffect(() => {
    if (assessmentChallengeId === null) {
      setAssessmentChallengeDetail(null);
      setAssessmentHypothesisIdx(null);
      setAssessmentChallengeLoading(false);
      return;
    }
    // 修正 2: A→B 切换时立即清空旧 Challenge 详情 + 旧 Hypothesis 选中
    setAssessmentChallengeDetail(null);
    setAssessmentHypothesisIdx(null);
    let cancelled = false;
    const myReqId = ++_activeAssessmentDetailReqId.current;
    setAssessmentChallengeLoading(true);

    api
      .getChallenge(assessmentChallengeId)
      .then((data) => {
        if (_activeAssessmentDetailReqId.current !== myReqId) return;
        if (cancelled) return;
        setAssessmentChallengeDetail(data);
        // 自动选中第一个 active Hypothesis（不是 withdrawn）
        const firstActive = data.hypotheses.findIndex(
          (h) => h.status !== "withdrawn",
        );
        setAssessmentHypothesisIdx(firstActive >= 0 ? firstActive : null);
      })
      .catch((err) => {
        if (_activeAssessmentDetailReqId.current !== myReqId) return;
        if (cancelled) return;
        console.warn("load assessment challenge detail failed", err);
        setAssessmentChallengeDetail(null);
        setAssessmentHypothesisIdx(null);
      })
      .finally(() => {
        if (_activeAssessmentDetailReqId.current === myReqId) {
          setAssessmentChallengeLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [assessmentChallengeId]);

  async function handleDelete() {
    setDeleting(true);
    setDelErr(null);
    try {
      await onDelete();
    } catch (err) {
      setDelErr(
        err && typeof err === "object" && "message" in err
          ? (err as { message: string }).message
          : "删除失败",
      );
    } finally {
      setDeleting(false);
      setConfirming(false);
    }
  }

  async function handleStartChallenge() {
    setChallengeLoading(true);
    setChallengeError(null);
    try {
      const result = await api.startChallenge(project.id);
      setLatestChallenge(result);
      // Phase A: 成功后刷新列表 + 自动选中新 Challenge（区域③默认选中最新）
      loadChallenges();
      setSelectedChallengeId(result.id);
    } catch (err) {
      const e = err as { message?: string; code?: string; status?: number };
      let msg = e.message || "AI 质询失败";
      if (e.code === "not_configured") {
        msg = "后端未配置 DeepSeek API Key。请在 backend/.env 中填写 DEEPSEEK_API_KEY 后重启后端。";
      } else if (e.code === "auth_failed") {
        msg = "API Key 无效（401 鉴权失败）。请检查 Key 是否正确。";
      } else if (e.code === "timeout") {
        msg = "AI 调用超时，请稍后重试。";
      } else if (e.code === "network") {
        msg = "网络异常，无法连接 DeepSeek。";
      } else if (e.code === "invalid_response") {
        // 保留后端返回的真实原因（如 "结构校验失败：字段 hypotheses.0.hypothesis_type"），
        // 同时在前面加友好前缀。后端 AIResponseParseError.message 已做过安全脱敏，
        // 不会带 API Key / Authorization / traceback。
        const raw = typeof e.message === "string" ? e.message.trim() : "";
        const useful = raw && !/^请求失败/i.test(raw) ? raw : "";
        msg = useful
          ? `AI 返回内容结构异常，未能生成有效结果。（${useful}）`
          : "AI 返回内容结构异常，未能生成有效结果。";
      }
      setChallengeError(msg);
    } finally {
      setChallengeLoading(false);
    }
  }

  async function loadHistory() {
    setHistoryLoading(true);
    try {
      const items = await api.listChallenges(project.id);
      setHistory(items);
    } catch (err) {
      // 列表失败不阻塞页面
      console.warn("load history failed", err);
    } finally {
      setHistoryLoading(false);
    }
  }

  async function openHistoryItem(id: number) {
    setSelectedHistoryId(id);
    setSelectedHistoryLoading(true);
    try {
      const detail = await api.getChallenge(id);
      setSelectedHistory(detail);
    } catch (err) {
      setSelectedHistory(null);
    } finally {
      setSelectedHistoryLoading(false);
    }
  }

  // ====== M1: Evidence 数据获取（竞态保护 + projectId 变化自动清理） ======
  async function refreshEvidences() {
    const reqId = ++_activeEvidenceReqId.current;
    setEvidencesLoading(true);
    setEvidencesError(null);
    try {
      const items = await api.getProjectEvidences(project.id);
      // 旧请求返回 → 丢弃
      if (reqId !== _activeEvidenceReqId.current) return;
      setEvidences(items);
    } catch (err) {
      if (reqId !== _activeEvidenceReqId.current) return;
      const e = err as { message?: string };
      setEvidencesError(e.message || "加载证据列表失败");
    } finally {
      if (reqId === _activeEvidenceReqId.current) {
        setEvidencesLoading(false);
      }
    }
  }

  // projectId 变化：清空旧 Evidence + 重新拉取（防跨项目串数据）
  useEffect(() => {
    // projectId 变了，之前的请求立即作废
    _activeEvidenceReqId.current++;
    setEvidences([]);
    setEvidencesError(null);
    refreshEvidences();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project.id]);

  if (loading) {
    return <div className="text-slate-500 text-center py-16">加载中…</div>;
  }

  if (error) {
    return (
      <div className="rounded-lg bg-red-50 border border-red-200 text-red-700 px-4 py-3 text-sm">
        加载方案详情失败：{error}
        <div className="mt-3">
          <button
            onClick={onBack}
            className="text-sm font-medium text-red-700 underline"
          >
            返回列表
          </button>
        </div>
      </div>
    );
  }

  return (
    <article className="space-y-6">
      {/* 页头（保持不变） */}
      <div className="flex items-start justify-between gap-4">
        <div>
          <button
            onClick={onBack}
            className="text-sm text-slate-500 hover:text-slate-800 flex items-center gap-1 mb-3"
          >
            ← 返回列表
          </button>
          <h1 className="text-2xl font-bold text-slate-900">{project.project_name}</h1>
          <p className="text-xs text-slate-500 mt-1">
            ID #{project.id} · 创建 {fmtDate(project.created_at)} · 更新{" "}
            {fmtDate(project.updated_at)}
          </p>
        </div>
        <div className="flex gap-2 shrink-0">
          <button
            onClick={onEdit}
            className="px-4 py-2 text-sm rounded-lg border border-slate-300 text-slate-700 hover:bg-slate-50 font-medium"
          >
            编辑
          </button>
          <button
            onClick={() => setConfirming(true)}
            className="px-4 py-2 text-sm rounded-lg border border-red-200 text-red-600 hover:bg-red-50 font-medium"
          >
            删除
          </button>
        </div>
      </div>

      {/* ====== Phase A：四区域导航条（sticky）====== */}
      <nav className="sticky top-0 z-20 rounded-xl border border-slate-200 bg-white shadow-sm">
        <div className="flex max-sm:flex-nowrap max-sm:overflow-x-auto">
          {SECTIONS.map((s) => {
            const active = activeSection === s.key;
            return (
              <button
                key={s.key}
                onClick={() => setActiveSection(s.key)}
                className={`flex-1 px-3 py-2.5 text-xs font-medium text-center transition-colors border-b-2 max-sm:flex-shrink-0 max-sm:min-w-[88px] max-sm:whitespace-nowrap ${
                  active
                    ? "border-indigo-500 text-indigo-700 bg-indigo-50/50"
                    : "border-transparent text-slate-600 hover:text-slate-900 hover:bg-slate-50"
                }`}
              >
                <span className="mr-1">{s.icon}</span>
                {s.label}
              </button>
            );
          })}
        </div>
      </nav>

      {/* ====== Phase A：四区域 keep-alive 容器 ====== */}

      {/* 区域 ① 方案信息 */}
      <section hidden={activeSection !== "info"}>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-5 rounded-xl border border-slate-200 bg-white p-6">
          <Section title="项目背景" body={project.background} />
          <Section title="目标用户" body={project.target_users} />
          <Section title="需要解决的问题" body={project.problem} />
          <Section title="核心解决方案" body={project.solution} />
          <Section title="现有替代方案" body={project.alternatives} />
          <Section title="商业模式或运营方式" body={project.business_model} />
          <Section
            title="当前已有的调研或证据"
            body={project.existing_evidence}
          />
        </div>
      </section>

      {/* 区域 ② AI 反向质询 */}
      <section hidden={activeSection !== "challenge"} className="space-y-6">
        {/* AI 质询入口（保持不变） */}
        <div className="rounded-xl border-2 border-dashed border-indigo-200 bg-indigo-50/30 p-5">
          <div className="flex items-center justify-between gap-4 flex-wrap">
            <div>
              <div className="text-sm font-semibold text-slate-900">
                🤖 开始 AI 反向质询
              </div>
              <div className="text-xs text-slate-600 mt-1">
                调用 DeepSeek 分析本方案的创业假设，从「用户需求 · 市场竞争 · 技术实现 ·
                运营成本」四个角度提出针对性问题。
              </div>
            </div>
            <button
              onClick={handleStartChallenge}
              disabled={challengeLoading}
              className="px-5 py-2.5 text-sm rounded-lg bg-indigo-600 text-white font-medium hover:bg-indigo-700 disabled:opacity-60 disabled:cursor-not-allowed shrink-0"
            >
              {challengeLoading ? "分析中…" : "开始 AI 质询"}
            </button>
          </div>
          {challengeError && (
            <div className="mt-3 rounded-lg bg-red-50 border border-red-200 text-red-700 px-4 py-3 text-sm">
              {challengeError}
            </div>
          )}
        </div>

        {/* Challenge 结果 — 使用 ProjectDetail 已加载的 latestChallenge；HypothesisCard 列表已迁到区域③ */}
        {latestChallenge && latestChallenge.status === "succeeded" && (
          <ChallengeResultBlock
            result={latestChallenge}
            evidences={evidences}
            challengeId={latestChallenge.id}
            evidencesLoading={evidencesLoading}
            evidencesError={evidencesError}
            showHypotheses={false}
          />
        )}

        {/* Phase A：重命名为「AI 质询历史」明确层级（Challenge 级） */}
        <div className="rounded-xl border border-slate-200 bg-white">
          <button
            onClick={() => {
              const next = !historyOpen;
              setHistoryOpen(next);
              if (next && history.length === 0) loadHistory();
            }}
            className="w-full text-left px-5 py-3 flex items-center justify-between hover:bg-slate-50 rounded-xl"
          >
            <span className="text-sm font-semibold text-slate-900">
              📜 AI 质询历史
              {history.length > 0 && (
                <span className="ml-2 text-xs text-slate-500 font-normal">
                  （{history.length} 次）
                </span>
              )}
            </span>
            <span className="text-slate-400 text-lg">{historyOpen ? "−" : "+"}</span>
          </button>
          {historyOpen && (
            <div className="px-5 pb-5 space-y-2">
              {historyLoading && (
                <div className="text-sm text-slate-500 py-4 text-center">加载中…</div>
              )}
              {!historyLoading && history.length === 0 && (
                <div className="text-sm text-slate-500 py-4 text-center">
                  暂无历史记录
                </div>
              )}
              {!historyLoading &&
                history.map((item) => (
                  <div key={item.id} className="border border-slate-200 rounded-lg">
                    <button
                      onClick={() =>
                        selectedHistoryId === item.id
                          ? setSelectedHistoryId(null)
                          : openHistoryItem(item.id)
                      }
                      className="w-full text-left px-4 py-3 hover:bg-slate-50 flex items-center justify-between gap-3"
                    >
                      <div className="text-sm">
                        <span className="text-slate-900 font-medium">
                          #{item.id} · {fmtDate(item.created_at)}
                        </span>
                        <span className="text-slate-500 ml-2">
                          模型 {item.model_name}
                        </span>
                        {item.status === "failed" && item.error_message && (
                          <span className="ml-2 text-red-600 text-xs">
                            · {item.error_message}
                          </span>
                        )}
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        <span
                          className={`text-[11px] px-2 py-0.5 rounded-full font-medium ${
                            item.status === "succeeded"
                              ? "bg-green-100 text-green-700"
                              : "bg-red-100 text-red-700"
                          }`}
                        >
                          {item.status === "succeeded"
                            ? `成功 · ${item.hypotheses_count}H/${item.questions_count}Q`
                            : "失败"}
                        </span>
                      </div>
                    </button>
                    {selectedHistoryId === item.id && (
                      <div className="border-t border-slate-200 px-4 py-3">
                        {selectedHistoryLoading && (
                          <div className="text-sm text-slate-500">加载中…</div>
                        )}
                        {!selectedHistoryLoading && selectedHistory && (
                          <ChallengeResultBlock
                            result={selectedHistory}
                            evidences={evidences}
                            challengeId={selectedHistoryId}
                            evidencesLoading={evidencesLoading}
                            evidencesError={evidencesError}
                            showHypotheses={false}
                          />
                        )}
                      </div>
                    )}
                  </div>
                ))}
            </div>
          )}
        </div>
      </section>

      {/* 区域 ③ 假设 & 证据 — EvidenceSection 改为受控；HypothesisCard 独立展示 */}
      <section hidden={activeSection !== "evidence"} className="space-y-6">
        {succeededChallenges.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center">
            <div className="text-3xl mb-2">🤖</div>
            <div className="text-sm font-semibold text-slate-700 mb-1">
              请先完成 AI 反向质询
            </div>
            <div className="text-xs text-slate-500">
              切到「AI 反向质询」Tab 启动 AI 质询后，才能登记证据和查看假设。
            </div>
          </div>
        ) : (
          <>
            {/* 区域③顶部：操作指引 + Challenge 选择器 */}
            <div className="rounded-xl border border-indigo-200 bg-indigo-50/40 p-5 space-y-4">
              {/* 操作指引 */}
              <div className="text-xs text-indigo-700">
                💡 先选择一次反向质询记录，再查看该记录产生的假设。
                选择假设后，可以登记和评价相关证据，并查看 AI 辅助诊断。
              </div>

              {/* Challenge 选择器（唯一入口） */}
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  当前正在查看的 AI 反向质询
                </label>
                <select
                  value={selectedChallengeId ?? ""}
                  onChange={(e) => {
                    const id = e.target.value === "" ? null : Number(e.target.value);
                    setSelectedChallengeId(id);
                  }}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:border-transparent"
                >
                  <option value="">— 请选择一次成功的 AI 质询 —</option>
                  {succeededChallenges.map((c) => (
                    <option key={c.id} value={c.id}>
                      #{c.id} · {fmtDate(c.created_at)} · {c.hypotheses_count}H/{c.questions_count}Q
                    </option>
                  ))}
                </select>
                {selectedChallengeDetailLoading && (
                  <div className="mt-1 text-[11px] text-indigo-600">加载假设详情中…</div>
                )}
              </div>
            </div>

            {/* Phase B: HypothesisCard 独立列表 — 锚定区域③当前 selectedChallengeId */}
            {selectedChallengeDetail && !selectedChallengeDetailLoading && (
              <div className="rounded-xl border border-slate-200 bg-white p-5">
                <div className="flex items-center justify-between mb-3">
                  <div>
                    <div className="text-sm font-semibold text-slate-900">
                      🎯 创业假设（{selectedChallengeDetail.hypotheses.length} 条）
                    </div>
                    <div className="text-[11px] text-slate-500">
                      #{selectedChallengeDetail.id} · {fmtDate(selectedChallengeDetail.created_at)}
                    </div>
                  </div>
                  <span className="text-[11px] text-slate-500">
                    点击活跃假设 → 进入假设审查
                  </span>
                </div>
                <div className="space-y-2.5">
                  {selectedChallengeDetail.hypotheses.map((h, i) => {
                    const isActive =
                      assessmentChallengeId === selectedChallengeId &&
                      assessmentHypothesisIdx === i;
                    return (
                      <HypothesisCard
                        key={i}
                        h={h}
                        idx={i}
                        active={isActive}
                        onSelect={() => {
                          // Phase B: 桥接 → 切区域④ + 选中对应 Hypothesis
                          setAssessmentChallengeId(selectedChallengeId!);
                          setAssessmentHypothesisIdx(i);
                          setActiveSection("assessment");
                        }}
                      />
                    );
                  })}
                </div>
              </div>
            )}

            {/* EvidenceSection — 受控组件，Challenge 上下文由父组件统一持有 */}
            <EvidenceSection
              projectId={project.id}
              selectedChallengeId={selectedChallengeId}
              onChallengeChange={(id) => setSelectedChallengeId(id)}
              onEvidencesChanged={refreshEvidences}
            />
          </>
        )}
      </section>

      {/* 区域 ④ 假设审查 — 独立 Challenge + Hypothesis 双层选择 */}
      <section hidden={activeSection !== "assessment"} className="space-y-6">
        {/* Phase A：区域④ 双层选择器 */}
        <div className="rounded-xl border border-indigo-200 bg-indigo-50/40 p-5">
          <div className="text-xs text-indigo-700 font-medium uppercase tracking-wide mb-3">
            🎯 审查目标选择
          </div>

          {/* Challenge 下拉 */}
          <div className="mb-4">
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              当前挑战记录
            </label>
            {succeededChallenges.length === 0 ? (
              <div className="text-xs text-slate-500 italic">
                还没有成功的 AI 质询记录
              </div>
            ) : (
              <select
                value={assessmentChallengeId ?? ""}
                onChange={(e) => {
                  const id = e.target.value === "" ? null : Number(e.target.value);
                  setAssessmentChallengeId(id);
                }}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
              >
                {succeededChallenges.map((c) => (
                  <option key={c.id} value={c.id}>
                    #{c.id} · {fmtDate(c.created_at)} · {c.hypotheses_count}H/
                    {c.questions_count}Q
                  </option>
                ))}
              </select>
            )}
          </div>

          {/* Hypothesis 卡片列表（当前 Challenge 的 hypotheses） */}
          {assessmentChallengeDetail && (
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                选择要审查的假设（点击切换）
              </label>
              <div className="space-y-2">
                {assessmentChallengeDetail.hypotheses.map((h, i) => {
                  const isWithdrawn = h.status === "withdrawn";
                  const isActive = assessmentHypothesisIdx === i;
                  if (isWithdrawn) {
                    // withdrawn：外层 div 容器（非 button），内部两个独立按钮互不阻断
                    return (
                      <div
                        key={i}
                        className="w-full rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm"
                      >
                        <div className="flex items-center justify-between gap-3">
                          <div className="font-semibold text-slate-500">
                            H{i + 1}. {h.content}
                            <span className="ml-2 text-[11px] px-1.5 py-0.5 rounded bg-slate-200 text-slate-500 font-normal">
                              已撤回
                            </span>
                          </div>
                        </div>
                        <div className="mt-2 flex items-center justify-between gap-2">
                          <span className="text-[11px] text-slate-400">
                            🚫 不可审查 · 不可修改
                          </span>
                          <button
                            type="button"
                            onClick={async () => {
                              setWithdrawnHistoryChallengeId(
                                assessmentChallengeId!,
                              );
                              setWithdrawnHistoryIdx(i);
                              setShowWithdrawnHistory(true);
                              setWithdrawnHistoryLoading(true);
                              setWithdrawnHistoryList([]);
                              setWithdrawnArchiveId(null);
                              setWithdrawnArchiveContent(null);
                              setWithdrawnArchiveExistsMap({});
                              setWithdrawnArchiveProbeErr({});
                              try {
                                const list: unknown[] = await api.getAssessmentHistory(
                                  assessmentChallengeId!,
                                  i,
                                );
                                setWithdrawnHistoryList(list);
                                // 并行探测 archive_snapshot 存在性
                                const uniqueIds = Array.from(
                                  new Set(
                                    list.map((h: any) => h.assessment_id).filter(Boolean),
                                  ),
                                ) as number[];
                                const existsMap: Record<number, boolean> = {};
                                const errMap: Record<number, string> = {};
                                await Promise.all(
                                  uniqueIds.map(async (aid) => {
                                    try {
                                      const data: any = await api.getAssessmentByID(
                                        assessmentChallengeId!,
                                        i,
                                        aid,
                                      );
                                      const snap = data?.archive_snapshot;
                                      existsMap[aid] = !!snap && typeof snap === "string";
                                    } catch (e: any) {
                                      if ((e?.status ?? 0) === 404) {
                                        existsMap[aid] = false;
                                      } else {
                                        errMap[aid] = "归档探测加载失败";
                                      }
                                    }
                                  }),
                                );
                                setWithdrawnArchiveExistsMap(existsMap);
                                setWithdrawnArchiveProbeErr(errMap);
                              } catch {
                                setWithdrawnHistoryList([]);
                              } finally {
                                setWithdrawnHistoryLoading(false);
                              }
                            }}
                            className="text-[11px] text-indigo-600 hover:text-indigo-700 hover:bg-indigo-50 rounded px-2 py-1 font-medium"
                          >
                            📜 查看历史
                          </button>
                        </div>
                      </div>
                    );
                  }
                  return (
                    <button
                      key={i}
                      type="button"
                      onClick={() => setAssessmentHypothesisIdx(i)}
                      className={`w-full text-left rounded-lg border bg-white p-3 text-sm transition-all ${
                        isActive
                          ? "border-indigo-400 ring-2 ring-indigo-200 shadow-sm"
                          : "border-slate-200 hover:border-indigo-300 hover:shadow-sm"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-3">
                        <div className="font-semibold text-slate-900">
                          H{i + 1}. {h.content}
                        </div>
                        {isActive && (
                          <span className="text-[11px] px-2 py-0.5 rounded-full bg-indigo-500 text-white font-medium">
                            当前
                          </span>
                        )}
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </div>

        {/* 当前审查对象信息区 —— Challenge + 假设；withdrawn 仍可查看 */}
        {assessmentChallengeDetail && assessmentHypothesisIdx !== null && (() => {
          const h = assessmentChallengeDetail.hypotheses[assessmentHypothesisIdx];
          if (!h) return null;
          const isWithdrawn = h.status === "withdrawn";
          return (
            <div
              className={`rounded-xl border p-4 ${
                isWithdrawn
                  ? "border-slate-200 bg-slate-50"
                  : "border-indigo-200 bg-indigo-50/40"
              }`}
            >
              <div className="text-[11px] font-medium uppercase tracking-wide text-slate-400 mb-2">
                📌 当前审查对象
              </div>
              <div className="flex items-start justify-between gap-3 flex-wrap">
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="text-xs text-slate-500">
                    质询 #{assessmentChallengeDetail.id} ·{" "}
                    {fmtDate(assessmentChallengeDetail.created_at)} ·{" "}
                    {assessmentChallengeDetail.hypotheses.length} 条假设
                  </div>
                  <div className="text-sm font-semibold text-slate-900">
                    H{assessmentHypothesisIdx + 1}. {h.content}
                  </div>
                </div>
                <span
                  className={`text-[11px] px-2 py-1 rounded-full font-medium shrink-0 ${
                    isWithdrawn
                      ? "bg-slate-200 text-slate-500"
                      : "bg-emerald-100 text-emerald-700"
                  }`}
                >
                  {isWithdrawn ? "🚫 已撤回" : "✅ 有效"}
                </span>
              </div>
            </div>
          );
        })()}

        {/* HypothesisAssessmentPanel — 使用区域④独立的 Challenge + Hypothesis */}
        {succeededChallenges.length > 0 &&
          assessmentChallengeId !== null &&
          assessmentChallengeDetail &&
          assessmentHypothesisIdx !== null && (
            <HypothesisAssessmentPanel
              challengeId={assessmentChallengeId}
              hypotheses={assessmentChallengeDetail.hypotheses}
              activeHypothesisIdx={assessmentHypothesisIdx}
              refreshTick={assessmentRefreshTick}
              onRefresh={() => setAssessmentRefreshTick((t) => t + 1)}
            />
          )}

        {/* 空态 */}
        {(succeededChallenges.length === 0 || assessmentChallengeId === null) && (
          <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center">
            <div className="text-3xl mb-2">🎯</div>
            <div className="text-sm font-semibold text-slate-700 mb-1">
              {succeededChallenges.length === 0
                ? "请先完成 AI 反向质询"
                : "请选择要审查的挑战记录和假设"}
            </div>
            <div className="text-xs text-slate-500">
              {succeededChallenges.length === 0
                ? "切到「AI 反向质询」Tab 启动后即可开始审查。"
                : "在上方选择挑战记录和假设卡片开始审查。"}
            </div>
          </div>
        )}
      </section>

      {/* Phase 3：withdrawn Hypothesis 只读历史 Modal */}
      {showWithdrawnHistory && (
        <div
          className="fixed inset-0 bg-slate-900/40 flex items-center justify-center p-4 z-50"
          onClick={() => setShowWithdrawnHistory(false)}
        >
          <div
            className="bg-white rounded-xl shadow-xl border border-slate-200 max-w-2xl w-full max-h-[85vh] overflow-hidden flex flex-col"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Modal 头部 */}
            <div className="px-5 py-4 border-b border-slate-200 bg-slate-50 flex items-center justify-between">
              <div>
                <div className="text-xs font-medium uppercase tracking-wide text-slate-500">
                  📜 已撤回假设 · 历史查看（只读）
                </div>
                {withdrawnHistoryChallengeId !== null &&
                  withdrawnHistoryIdx !== null &&
                  assessmentChallengeDetail &&
                  (() => {
                    const h =
                      assessmentChallengeDetail.hypotheses[withdrawnHistoryIdx];
                    return h ? (
                      <div className="text-sm font-semibold text-slate-800 mt-1">
                        质询 #{withdrawnHistoryChallengeId} · H
                        {withdrawnHistoryIdx + 1}. {h.content}
                      </div>
                    ) : null;
                  })()}
              </div>
              <button
                type="button"
                onClick={() => setShowWithdrawnHistory(false)}
                className="text-slate-400 hover:text-slate-700 text-xl leading-none px-2"
              >
                ×
              </button>
            </div>

            {/* Modal 内容区：History 列表 */}
            <div className="flex-1 overflow-y-auto px-5 py-4 space-y-2">
              {withdrawnHistoryLoading && (
                <div className="text-sm text-slate-500 text-center py-8">
                  加载历史中…
                </div>
              )}
              {!withdrawnHistoryLoading && withdrawnHistoryList.length === 0 && (
                <div className="text-sm text-slate-400 text-center py-8">
                  暂无审查历史记录
                </div>
              )}
              {!withdrawnHistoryLoading &&
                withdrawnHistoryList.map((h: any) => {
                  const isTextRevision = h.action === "text_revision";
                  const isReJudged = h.action === "re_judged";
                  const actionBadge = isTextRevision
                    ? "bg-slate-100 text-slate-600"
                    : isReJudged
                    ? "bg-purple-100 text-purple-700"
                    : "bg-blue-100 text-blue-700";
                  const archiveLabel = isTextRevision
                    ? withdrawnArchiveId === h.assessment_id
                      ? "收起"
                      : "📦 查看原正式版本归档"
                    : isReJudged
                    ? withdrawnArchiveId === h.assessment_id
                      ? "收起"
                      : "📦 查看本次重新审查归档"
                    : withdrawnArchiveId === h.assessment_id
                    ? "收起"
                    : "📦 查看本次正式审查归档";
                  const hasProbeErr = !!withdrawnArchiveProbeErr[h.assessment_id];
                  const showBtn = withdrawnArchiveExistsMap[h.assessment_id] === true;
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
                        {/* 归档入口：探测确认存在才显示；加载失败显示错误 */}
                        {hasProbeErr ? (
                          <span className="text-[10px] text-red-500">
                            {withdrawnArchiveProbeErr[h.assessment_id]}
                          </span>
                        ) : showBtn ? (
                          <button
                            type="button"
                            onClick={async () => {
                              if (withdrawnArchiveId === h.assessment_id) {
                                setWithdrawnArchiveId(null);
                                setWithdrawnArchiveContent(null);
                                return;
                              }
                              setWithdrawnArchiveId(h.assessment_id);
                              setWithdrawnArchiveLoading(true);
                              try {
                                const data: any = await api.getAssessmentByID(
                                  withdrawnHistoryChallengeId!,
                                  withdrawnHistoryIdx!,
                                  h.assessment_id,
                                );
                                setWithdrawnArchiveContent(
                                  data?.archive_snapshot || null,
                                );
                              } catch {
                                setWithdrawnArchiveContent(null);
                              } finally {
                                setWithdrawnArchiveLoading(false);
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
                      {/* Archive 展开 —— 结构化展示 */}
                      {withdrawnArchiveId === h.assessment_id && (() => {
                        if (withdrawnArchiveLoading) {
                          return (
                            <div className="mt-2 rounded border border-indigo-200 bg-indigo-50 p-3">
                              <div className="text-[11px] text-slate-400 text-center py-2">
                                加载归档中…
                              </div>
                            </div>
                          );
                        }
                        if (!withdrawnArchiveContent) {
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
                          parsed = JSON.parse(withdrawnArchiveContent);
                        } catch {
                          parsed = null;
                        }
                        return (
                          <div className="mt-2">
                            <ArchiveViewer
                              snapshot={parsed}
                              actionType={h.action}
                              challengeLabel={
                                withdrawnHistoryChallengeId !== null
                                  ? `质询 #${withdrawnHistoryChallengeId}`
                                  : undefined
                              }
                              hypothesisIndex={withdrawnHistoryIdx ?? undefined}
                            />
                          </div>
                        );
                      })()}
                    </div>
                  );
                })}
            </div>

            {/* Modal 底部提示 */}
            <div className="px-5 py-3 border-t border-slate-200 bg-slate-50 text-center">
              <span className="text-[11px] text-slate-400">
                🔒 只读历史查看 · 撤回假设不可新建或修改审查
              </span>
            </div>
          </div>
        </div>
      )}

      {/* 删除确认 Modal（保持不变） */}
      {delErr && (
        <div className="rounded-lg bg-red-50 border border-red-200 text-red-700 px-4 py-3 text-sm">
          {delErr}
        </div>
      )}

      {confirming && (
        <div className="fixed inset-0 bg-slate-900/40 flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded-xl shadow-xl border border-slate-200 max-w-sm w-full p-6">
            <h3 className="text-lg font-semibold text-slate-900">确认删除？</h3>
            <p className="text-sm text-slate-600 mt-2">
              「{project.project_name}」删除后无法恢复。
            </p>
            <div className="flex gap-3 justify-end mt-5">
              <button
                onClick={() => {
                  setConfirming(false);
                  setDelErr(null);
                }}
                disabled={deleting}
                className="px-4 py-2 text-sm rounded-lg border border-slate-300 text-slate-700 hover:bg-slate-50"
              >
                取消
              </button>
              <button
                onClick={handleDelete}
                disabled={deleting}
                className="px-4 py-2 text-sm rounded-lg bg-red-600 text-white font-medium hover:bg-red-700 disabled:opacity-60"
              >
                {deleting ? "删除中…" : "确认删除"}
              </button>
            </div>
          </div>
        </div>
      )}
    </article>
  );
}

// 复用 Section 辅助（避免额外组件文件，保持精简）
function Section({
  title,
  body,
  placeholder = "（未填写）",
}: {
  title: string;
  body: string;
  placeholder?: string;
}) {
  return (
    <div>
      <div className="text-xs font-medium uppercase tracking-wide text-slate-500 mb-1.5">
        {title}
      </div>
      <div
        className={`whitespace-pre-wrap leading-relaxed text-sm ${
          body ? "text-slate-800" : "text-slate-400 italic"
        }`}
      >
        {body || placeholder}
      </div>
    </div>
  );
}
