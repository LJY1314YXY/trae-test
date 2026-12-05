/**
 * INNO-VERIFY 前端入口组件（脚手架初始化版本）
 * 阶段0.2 —— 仅展示项目名称和初始化状态，不含业务功能
 */

function App() {
  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-900 via-slate-800 to-slate-900 flex items-center justify-center p-8">
      <div className="max-w-2xl w-full text-center">
        {/* 项目 Logo / 标题 */}
        <div className="mb-8">
          <h1 className="text-5xl md:text-6xl font-bold bg-gradient-to-r from-cyan-400 via-blue-400 to-indigo-400 bg-clip-text text-transparent mb-4 tracking-tight">
            INNO-VERIFY
          </h1>
          <p className="text-slate-400 text-lg md:text-xl font-light">
            面向创新创业方案的反向质询评估系统
          </p>
        </div>

        {/* 初始化状态卡片 */}
        <div className="bg-slate-800/50 backdrop-blur-sm border border-slate-700 rounded-2xl p-8 mb-6">
          <div className="flex items-center justify-center gap-3 mb-4">
            <span className="relative flex h-3 w-3">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
              <span className="relative inline-flex rounded-full h-3 w-3 bg-emerald-500"></span>
            </span>
            <span className="text-emerald-400 font-medium text-lg">
              系统初始化完成
            </span>
          </div>

          <div className="grid grid-cols-2 gap-4 text-sm text-left">
            <div className="bg-slate-900/50 rounded-lg p-3">
              <div className="text-slate-500 text-xs mb-1">技术栈</div>
              <div className="text-slate-300">Vite 6 · React 18 · TS 5 · Tailwind 3</div>
            </div>
            <div className="bg-slate-900/50 rounded-lg p-3">
              <div className="text-slate-500 text-xs mb-1">图表引擎</div>
              <div className="text-slate-300">Apache ECharts 5</div>
            </div>
            <div className="bg-slate-900/50 rounded-lg p-3">
              <div className="text-slate-500 text-xs mb-1">开发阶段</div>
              <div className="text-slate-300">阶段0.2 — 脚手架初始化</div>
            </div>
            <div className="bg-slate-900/50 rounded-lg p-3">
              <div className="text-slate-500 text-xs mb-1">业务功能</div>
              <div className="text-amber-400">后续阶段逐步实现</div>
            </div>
          </div>
        </div>

        {/* 底部说明 */}
        <p className="text-slate-600 text-sm">
          业务评估功能（基础档案、证据链、四大评估引擎、AI 质询等）将在后续阶段逐步交付。
        </p>
      </div>
    </div>
  )
}

export default App
