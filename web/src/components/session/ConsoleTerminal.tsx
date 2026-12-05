import { Icon } from "../ui/Icon";
import { useT } from "../../i18n";
import type { ViewState } from "../../types";

export function ConsoleTerminal({ state, placement, close }: {
  state: ViewState;
  placement: "right" | "bottom";
  close: () => void;
}) {
  const tr = useT();
  const entries = (state.timeline ?? []).filter((item) => item.kind === "shell" || item.name === "shell");
  return <section className={`console-terminal term ${placement}`} aria-label={tr("web.terminal.title")}>
    <header className="console-terminal-head"><Icon name="terminal" size={14} />{tr("web.terminal.title")}
      <button type="button" className="icon-button console-terminal-close" aria-label={tr("web.close")}
        onClick={close}>
        <Icon name="x" size={14} />
      </button>
    </header>
    <div className="console-terminal-output">
      {!entries.length && <p className="hint">{tr("web.terminal.empty")}</p>}
      {entries.map((item) => {
        const result = item.result?.data as { output?: unknown } | undefined;
        const output = item.output || (typeof result?.output === "string" ? result.output : "");
        return <div key={item.id}>
          {typeof item.arguments?.command === "string" && <code>$ {item.arguments.command}</code>}
          {output && <pre className="term-body">{output}</pre>}
        </div>;
      })}
    </div>
  </section>;
}
