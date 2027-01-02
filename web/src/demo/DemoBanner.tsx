import { ArrowCounterClockwise, ArrowSquareOut, GlobeSimple } from "@phosphor-icons/react";
import { getLocale, useT, type Locale } from "../i18n";
import type { DemoScenario } from "./fixture";

interface DemoBannerProps {
  scenarios: DemoScenario[];
  locale: Locale;
  onRunScenario: (scenarioId: string) => void;
  onReset: () => void;
  onSwitchLocale: (next: Locale) => void;
}

function scenarioBadge(scenario: DemoScenario): "approval" | "blocks" | "preset" | "none" {
  if (scenario.id === "suggest_blocks") return "blocks";
  if (scenario.id === "preset_review") return "preset";
  if (scenario.pause_request_id !== null) return "approval";
  return "none";
}

export function DemoBanner({ scenarios, locale, onRunScenario, onReset, onSwitchLocale }: DemoBannerProps) {
  useT();
  const zh = getLocale() === "zh-CN";
  const nextLocale: Locale = locale === "zh-CN" ? "en" : "zh-CN";

  return (
    <header className="demo-banner" aria-label={zh ? "交互演示导航" : "Interactive demo bar"}>
      <div className="demo-banner-left">
        <span className="demo-pill">
          <span className="demo-pill-dot" aria-hidden="true" />
          <span>{zh ? "免登录交互演示" : "Interactive Demo"}</span>
        </span>
        <button
          type="button"
          className="text-button"
          onClick={onReset}
          title={zh ? "恢复初始状态" : "Reset demo state"}
        >
          <ArrowCounterClockwise size={13} aria-hidden="true" />
          <span>{zh ? "重置" : "Reset"}</span>
        </button>
      </div>

      <nav className="demo-banner-tasks" aria-label={zh ? "一键体验任务" : "Preset demo tasks"}>
        {scenarios.map((scenario) => {
          const badge = scenarioBadge(scenario);
          return (
            <button
              key={scenario.id}
              type="button"
              className="demo-task-btn"
              data-scenario={scenario.id}
              data-badge={badge}
              title={scenario.subtitle}
              onClick={() => onRunScenario(scenario.id)}
            >
              {badge !== "none" && <span className={`demo-dot ${badge}`} aria-hidden="true" />}
              <span>{scenario.title}</span>
            </button>
          );
        })}
      </nav>

      <div className="demo-banner-right">
        <button
          type="button"
          className="text-button demo-lang-btn"
          onClick={() => onSwitchLocale(nextLocale)}
          title={zh ? "Switch to English demo" : "切换到中文演示"}
        >
          <GlobeSimple size={13} aria-hidden="true" />
          <span>{locale === "zh-CN" ? "EN" : "中文"}</span>
        </button>
        <a
          className="demo-banner-link"
          href="https://williamlao.com/wright"
          target="_blank"
          rel="noopener noreferrer"
        >
          {zh ? "介绍页" : "Overview"}
        </a>
        <a
          className="demo-banner-link"
          href="https://github.com/lffzdd/wright"
          target="_blank"
          rel="noopener noreferrer"
        >
          <span>GitHub</span>
          <ArrowSquareOut size={12} aria-hidden="true" className="demo-link-icon" />
        </a>
      </div>

      <div className="demo-mobile-tip" role="note">
        <span>
          {zh
            ? "手机端较紧凑，建议电脑体验完整控制台，或先回介绍页看 24 秒演示视频。"
            : "Compact on mobile — try on desktop for the full workspace, or watch the video overview."}
        </span>
        <a href="https://williamlao.com/wright" target="_blank" rel="noopener noreferrer">
          {zh ? "看视频" : "Watch"}
        </a>
      </div>
    </header>
  );
}
