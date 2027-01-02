import { useEffect, useState, type JSX } from "react";
import PillButton from "@/components/ui/PillButton";
import { useWorkspace } from "@/store/workspace";
import type { ViewKey } from "@/types/api";
import { LIVE_BADGE, MOCK_BADGE } from "@/utils/compliance";
import { formatProviderMode } from "@/utils/format";
import "./layout.css";

export const NAV_STEPS: { key: ViewKey; no: string; label: string }[] = [
  { key: "dialogue", no: "01", label: "对话开户" },
  { key: "location", no: "02", label: "点位数据" },
  { key: "calc", no: "03", label: "测算对比" },
  { key: "report", no: "04", label: "报告" },
  { key: "history", no: "05", label: "版本历史" },
];

/**
 * 顶部导航：滚动吸顶 + 滚动后毛玻璃（`.nav.scrolled`）、品牌标、
 * 5 步药丸导航（01–05 序号 + `aria-current="page"`）、mock/live 状态点、
 * 快捷「生成报告」黑药丸；≤960px 时步骤条单行横向可滚且触控 ≥ 44px。
 * 无 props 默认导出（与 App.tsx 约定一致）。
 */
export default function TopNav(): JSX.Element {
  const { state, navigate } = useWorkspace();
  const [scrolled, setScrolled] = useState(false);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 8);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  const isLive = state.providerMode === "mcp";
  const modeShort = formatProviderMode(state.providerMode);
  const modeBadge = isLive
    ? state.meta?.badges?.live || LIVE_BADGE
    : state.meta?.badges?.mock || MOCK_BADGE;
  const llmText = state.meta?.llm_mode_text || "规则抽取模式";
  const modeTitle = `位置数据：${modeBadge}；抽取：${llmText}`;

  return (
    <header className={`nav${scrolled ? " scrolled" : ""}`}>
      <div className="wrap">
        <button
          type="button"
          className="brand"
          onClick={() => navigate("dialogue")}
          aria-label="开店测算 首页"
        >
          <span className="brand-mark" aria-hidden="true">
            店
          </span>
          开店测算
        </button>

        <nav className="steps" aria-label="流程导航">
          {NAV_STEPS.map((step) => {
            const current = state.activeView === step.key;
            return (
              <button
                key={step.key}
                type="button"
                onClick={() => navigate(step.key)}
                aria-current={current ? "page" : undefined}
              >
                <b>{step.no}</b>
                {step.label}
              </button>
            );
          })}
        </nav>

        <div className="nav-right">
          <span
            className={`mode${isLive ? " live" : ""}`}
            title={modeTitle}
            aria-label={`数据模式：${modeBadge}（${llmText}）`}
          >
            <span className="dot" aria-hidden="true" />
            {modeShort}
          </span>
          <PillButton size="sm" onClick={() => navigate("report")}>
            生成报告
          </PillButton>
        </div>
      </div>
    </header>
  );
}
