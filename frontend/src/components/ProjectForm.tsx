import { useState, type FormEvent } from "react";
import type {
  ProjectCreatePayload,
  ProjectResponse,
  ProjectUpdatePayload,
} from "../types/project";

type Props = {
  /** null 表示创建；否则编辑 */
  editing: ProjectResponse | null;
  onSubmit: (payload: ProjectCreatePayload | ProjectUpdatePayload) => Promise<void>;
  onCancel: () => void;
  submitLabel?: string;
};

type Errors = Partial<Record<keyof ProjectCreatePayload, string>> & { __global?: string };

const REQUIRED_LABEL: Record<
  keyof ProjectCreatePayload,
  { label: string; required: boolean }
> = {
  project_name: { label: "项目名称", required: true },
  background: { label: "项目背景", required: true },
  target_users: { label: "目标用户", required: true },
  problem: { label: "需要解决的问题", required: true },
  solution: { label: "核心解决方案", required: true },
  alternatives: { label: "现有替代方案", required: false },
  business_model: { label: "商业模式或运营方式", required: false },
  existing_evidence: { label: "当前已有的调研或证据", required: false },
};

const TEXTAREA_FIELDS: (keyof ProjectCreatePayload)[] = [
  "background",
  "target_users",
  "problem",
  "solution",
  "alternatives",
  "business_model",
  "existing_evidence",
];

function emptyForm(): ProjectCreatePayload {
  return {
    project_name: "",
    background: "",
    target_users: "",
    problem: "",
    solution: "",
    alternatives: "",
    business_model: "",
    existing_evidence: "",
  };
}

export default function ProjectForm({
  editing,
  onSubmit,
  onCancel,
  submitLabel,
}: Props) {
  const initial: ProjectCreatePayload = editing
    ? {
        project_name: editing.project_name,
        background: editing.background,
        target_users: editing.target_users,
        problem: editing.problem,
        solution: editing.solution,
        alternatives: editing.alternatives,
        business_model: editing.business_model,
        existing_evidence: editing.existing_evidence,
      }
    : emptyForm();

  const [values, setValues] = useState<ProjectCreatePayload>(initial);
  const [errors, setErrors] = useState<Errors>({});
  const [submitting, setSubmitting] = useState(false);

  function update<K extends keyof ProjectCreatePayload>(key: K, v: string) {
    setValues((prev) => ({ ...prev, [key]: v }));
    if (errors[key]) {
      setErrors((prev) => ({ ...prev, [key]: undefined }));
    }
  }

  function validate(): boolean {
    const next: Errors = {};
    (Object.keys(REQUIRED_LABEL) as (keyof ProjectCreatePayload)[]).forEach((k) => {
      const meta = REQUIRED_LABEL[k];
      if (!meta.required) return;
      const v = values[k];
      if (!v || !v.trim()) {
        next[k] = `${meta.label}不能为空`;
      }
    });
    setErrors(next);
    return Object.keys(next).length === 0;
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!validate()) return;
    setSubmitting(true);
    setErrors({});
    try {
      await onSubmit(values);
    } catch (err) {
      const msg =
        err && typeof err === "object" && "message" in err
          ? (err as { message: string }).message
          : "保存失败，请稍后重试";
      setErrors({ __global: msg });
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-5">
      <h2 className="text-xl font-semibold text-slate-800">
        {editing ? "编辑方案" : "新建方案"}
      </h2>

      {errors.__global && (
        <div className="rounded-lg bg-red-50 border border-red-200 text-red-700 px-4 py-3 text-sm">
          {errors.__global}
        </div>
      )}

      <Field
        label={REQUIRED_LABEL.project_name.label}
        required
        error={errors.project_name}
      >
        <input
          type="text"
          value={values.project_name}
          onChange={(e) => update("project_name", e.target.value)}
          className={inputCls(errors.project_name)}
          placeholder="例：银发版飞书"
          maxLength={200}
        />
      </Field>

      {(Object.keys(REQUIRED_LABEL) as (keyof ProjectCreatePayload)[])
        .filter((k) => k !== "project_name" && TEXTAREA_FIELDS.includes(k))
        .map((k) => {
          const meta = REQUIRED_LABEL[k];
          return (
            <Field
              key={k}
              label={meta.label}
              required={meta.required}
              error={errors[k]}
            >
              <textarea
                value={values[k]}
                onChange={(e) => update(k, e.target.value)}
                rows={k === "background" || k === "solution" ? 4 : 3}
                className={inputCls(errors[k])}
                placeholder={placeholderFor(k)}
              />
            </Field>
          );
        })}

      <div className="flex gap-3 pt-2">
        <button
          type="submit"
          disabled={submitting}
          className="px-5 py-2.5 rounded-lg bg-brand text-white font-medium hover:bg-brand-dark transition-colors disabled:opacity-60 disabled:cursor-not-allowed"
        >
          {submitting ? "保存中…" : submitLabel ?? (editing ? "保存修改" : "创建方案")}
        </button>
        <button
          type="button"
          onClick={onCancel}
          disabled={submitting}
          className="px-5 py-2.5 rounded-lg border border-slate-300 text-slate-700 font-medium hover:bg-slate-50 transition-colors"
        >
          取消
        </button>
      </div>
    </form>
  );
}

function Field({
  label,
  required,
  error,
  children,
}: {
  label: string;
  required: boolean;
  error?: string;
  children: React.ReactNode;
}) {
  return (
    <label className="block">
      <span className="block text-sm font-medium text-slate-700 mb-1.5">
        {label}
        {required && <span className="text-red-500 ml-0.5">*</span>}
      </span>
      {children}
      {error && (
        <span className="block text-xs text-red-600 mt-1">{error}</span>
      )}
    </label>
  );
}

function inputCls(error?: string) {
  const base =
    "w-full rounded-lg border bg-white px-3 py-2 text-sm text-slate-900 shadow-sm focus:outline-none focus:ring-2 focus:ring-brand/30";
  return error
    ? `${base} border-red-400 focus:border-red-500`
    : `${base} border-slate-300 focus:border-brand`;
}

function placeholderFor(k: string): string {
  switch (k) {
    case "background":
      return "为什么要做这件事？行业或用户处在怎样的变化中？";
    case "target_users":
      return "谁会用你的方案？描述清晰的用户画像。";
    case "problem":
      return "用户当下最痛的那个具体问题是什么？";
    case "solution":
      return "你的方案如何解决上述问题？核心链路一句话能讲清吗？";
    case "alternatives":
      return "用户现在是怎么凑合解决的？有哪些竞品？";
    case "business_model":
      return "怎么赚钱 / 怎么持续运营？";
    case "existing_evidence":
      return "访谈、问卷、数据、MVP 测试……任何能支撑假设的东西。";
    default:
      return "";
  }
}
