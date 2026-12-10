import { useMemo, useState } from "react";
import type {
  ChallengeListItem,
  ChallengeResponse,
  ProjectResponse,
} from "../types/project";
import { api } from "../api/client";
import EvidenceSection from "./EvidenceSection";

// ---------- 阶段 2.3：风险归纳类型 ----------

type RiskPriority = "high" | "medium" | "watch";

interface RiskItem {
  title: string;
  description: string;
  priority: RiskPriority;
  basis: string;          // 分级依据
  evidenceGap: string;   // 证据缺口
  verificationPlan: string; // 建议验证
  sources: string[];      // ["H1", "Q3"]
  category: string;      // hypothesis_type 或 role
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

/** 阶段 2.3 主函数：从 ChallengeResponse 聚合出风险条目 */
export function buildRiskSummary(resp: ChallengeResponse): RiskItem[] {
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

    result.push({
      title,
      description,
      priority,
      basis: _basisText(worstEvidence, hasMatchingQuestionRisk, priority),
      evidenceGap,
      verificationPlan,
      sources,
      category: cat,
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
}: {
  h: ChallengeResponse["hypotheses"][number];
  idx: number;
}) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4">
      <div className="flex items-start justify-between gap-3 mb-2">
        <div className="text-sm font-semibold text-slate-900 leading-snug">
          H{idx + 1}. {h.content}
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
    </div>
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
    </div>
  );
}

function RiskSummaryBlock({ result }: { result: ChallengeResponse }) {
  // useMemo 避免每次 render 重新聚合
  const risks = useMemo(() => buildRiskSummary(result), [result]);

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
    </div>
  );
}

function ChallengeResultBlock({ result }: { result: ChallengeResponse }) {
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

      <div>
        <div className="text-sm font-semibold text-slate-900 mb-2">
          创业假设拆解（{result.hypotheses.length} 条）
        </div>
        <div className="space-y-2.5">
          {result.hypotheses.map((h, i) => (
            <HypothesisCard key={i} h={h} idx={i} />
          ))}
        </div>
      </div>

      {/* 阶段 2.3：风险总览 —— 假设拆解之后，四角色质询之前 */}
      <RiskSummaryBlock result={result} />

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

  // 阶段 2.2 Challenge 相关状态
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

      {/* 阶段 2.2 AI 质询入口 */}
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

      {/* 最新 Challenge 结果 */}
      {latestChallenge && latestChallenge.status === "succeeded" && (
        <ChallengeResultBlock result={latestChallenge} />
      )}

      {/* 阶段 3.0：证据管理面板 */}
      <EvidenceSection projectId={project.id} />

      {/* 历史记录折叠面板 */}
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
            📜 历史质询记录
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
                        <ChallengeResultBlock result={selectedHistory} />
                      )}
                    </div>
                  )}
                </div>
              ))}
          </div>
        )}
      </div>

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
