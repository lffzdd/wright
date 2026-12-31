import { ArrowCounterClockwise, ArrowSquareOut } from "@phosphor-icons/react";
import { getLocale, useT } from "../i18n";
import type { DemoScenario } from "./fixture";

interface DemoBannerProps {
  scenarios: DemoScenario[];
  onRunScenario: (scenarioId: string) => void;
  onReset: () => void;
}

export function DemoBanner({ scenarios, onRunScenario, onReset }: DemoBannerProps) {
  useT();
  const zh = getLocale() === "zh-CN";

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
          const hasApproval = scenario.pause_request_id !== null;
          const title = zh ? scenario.title_zh : scenario.title_en;
          const subtitle = zh ? scenario.subtitle_zh : scenario.subtitle_en;
          return (
            <button
              key={scenario.id}
              type="button"
              className="demo-task-btn"
              data-scenario={scenario.id}
              data-approval={hasApproval ? "true" : "false"}
              title={subtitle}
              onClick={() => onRunScenario(scenario.id)}
            >
              {hasApproval && <span className="demo-approval-dot" aria-hidden="true" />}
              <span>{title}</span>
            </button>
          );
        })}
      </nav>

      <div className="demo-banner-right">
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
    </header>
  );
}
