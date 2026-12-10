import type { ProjectListItem } from "../types/project";

type Props = {
  items: ProjectListItem[];
  loading: boolean;
  error: string | null;
  onOpen: (id: number) => void;
  onCreate: () => void;
  onRefresh: () => void;
};

function fmtDate(iso: string) {
  try {
    const d = new Date(iso);
    // 中文地区格式，简洁
    const pad = (n: number) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(
      d.getHours(),
    )}:${pad(d.getMinutes())}`;
  } catch {
    return iso;
  }
}

export default function ProjectList({
  items,
  loading,
  error,
  onOpen,
  onCreate,
  onRefresh,
}: Props) {
  return (
    <section>
      <header className="flex items-center justify-between mb-4">
        <div>
          <h2 className="text-xl font-semibold text-slate-800">我的方案</h2>
          <p className="text-sm text-slate-500 mt-0.5">
            {items.length === 0
              ? "还没有方案，创建第一个吧。"
              : `共 ${items.length} 条，按最近更新排序`}
          </p>
        </div>
        <div className="flex gap-2">
          <button
            onClick={onRefresh}
            disabled={loading}
            className="px-3 py-2 text-sm rounded-lg border border-slate-300 text-slate-700 hover:bg-slate-50 disabled:opacity-60"
          >
            {loading ? "刷新中…" : "刷新"}
          </button>
          <button
            onClick={onCreate}
            className="px-4 py-2 text-sm rounded-lg bg-brand text-white font-medium hover:bg-brand-dark"
          >
            + 新建方案
          </button>
        </div>
      </header>

      {error && (
        <div className="mb-4 rounded-lg bg-red-50 border border-red-200 text-red-700 px-4 py-3 text-sm">
          加载失败：{error}
        </div>
      )}

      {loading && items.length === 0 ? (
        <div className="text-center py-16 text-slate-400">加载中…</div>
      ) : items.length === 0 ? (
        <div className="text-center py-16 rounded-xl border border-dashed border-slate-300 text-slate-500">
          暂无方案记录
        </div>
      ) : (
        <ul className="divide-y divide-slate-200 rounded-xl border border-slate-200 overflow-hidden bg-white">
          {items.map((it) => (
            <li key={it.id}>
              <button
                onClick={() => onOpen(it.id)}
                className="w-full flex items-center justify-between px-5 py-4 text-left hover:bg-slate-50 transition-colors"
              >
                <div>
                  <div className="font-medium text-slate-900">{it.project_name}</div>
                  <div className="text-xs text-slate-500 mt-1">
                    最近更新 {fmtDate(it.updated_at)}
                  </div>
                </div>
                <svg
                  className="w-4 h-4 text-slate-400"
                  viewBox="0 0 20 20"
                  fill="currentColor"
                  aria-hidden
                >
                  <path
                    fillRule="evenodd"
                    d="M7.21 14.77a.75.75 0 01.02-1.06L11.168 10 7.23 6.29a.75.75 0 111.04-1.08l4.5 4.25a.75.75 0 010 1.08l-4.5 4.25a.75.75 0 01-1.06-.02z"
                    clipRule="evenodd"
                  />
                </svg>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
