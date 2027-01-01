import { Icon } from "./Icon";

/** Puts something back as it was at first. The same arrow everywhere; what it does shows on hover. */
export function ResetButton({ label, tip = label, disabled, onClick }: {
  label: string; tip?: string; disabled?: boolean; onClick: () => void;
}) {
  return <button type="button" className="icon-button reset-button" aria-label={label} data-tip={tip}
    disabled={disabled} onClick={onClick}><Icon name="retry" size={14} /></button>;
}
