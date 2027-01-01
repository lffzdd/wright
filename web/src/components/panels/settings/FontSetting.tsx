import type { CSSProperties } from "react";
import { DEFAULT_FONT, RECOMMENDED, fontStack, measureFonts, type FontKind } from "../../../app/fonts";
import { useT } from "../../../i18n";
import type { RuntimeSetting } from "../../../types";
import type { MenuEntry } from "../../ui/Menu";
import { ResetButton } from "../../ui/ResetButton";
import { Select } from "../../ui/Select";
import { RangeControl } from "./AppearanceControls";
import { SettingRow, type FieldContext } from "./fields";
import { useDraft } from "./useDraft";
import { useInstalledFonts, type InstalledFonts } from "./useInstalledFonts";

const CODE_SAMPLE = "const size = 0O1lI;  // 中文 == 12\nif (a !== b) return [a, b];";

function FontSelect({ kind, label, value, disabled, apply, installed: { fonts, prepare } }: {
  kind: FontKind; label: string; value: string; disabled: boolean; apply: (value: string) => void;
  installed: InstalledFonts;
}) {
  const tr = useT();
  const named = (name: string) => tr(`web.fonts.${kind}.${name}`);
  const choice = (id: string, text: string, known = ""): MenuEntry => ({
    label: text, hint: known || undefined, terms: known, face: fontStack(kind, id),
    checked: id === value, onSelect: () => { if (id !== value) apply(id); },
  });
  const usable = [...fonts ?? []].filter(([, face]) => kind === "text" || face.fixed).map(([family]) => family);
  const recommended = Object.entries(RECOMMENDED[kind]).filter(([family]) => usable.includes(family));
  const others = usable.filter((family) => !(family in RECOMMENDED[kind]));
  const part = (title: string, rows: MenuEntry[]): MenuEntry[] => rows.length ? [{ section: title }, ...rows] : [];
  const items: MenuEntry[] = [
    choice(DEFAULT_FONT[kind], named("default")), choice("system", named("system")),
    ...part(tr("web.fonts.recommended"), recommended.map(([family, known]) => choice(family, family, known))),
    ...part(tr("web.fonts.all"), others.map((family) => choice(family, family))),
    ...fonts ? [] : [{ label: tr("web.fonts.reading") }],
  ];
  const own = value !== DEFAULT_FONT[kind] && value !== "system";
  return <Select className="field-select" ariaLabel={label} disabled={disabled} value={value} align="end" matchWidth
    valueLabel={own ? value : named(value === "system" ? "system" : "default")} onChange={apply}
    menuItems={items} menuClass="font-menu" menuKey={fonts ? "read" : "reading"} search={tr("web.fonts.search")}
    onPrepare={prepare} />;
}

/** The font and the size of one kind of text, with a sample that follows both. */
export function FontSetting({ kind, font, size, ctx }: {
  kind: FontKind; font: RuntimeSetting; size: RuntimeSetting; ctx: FieldContext;
}) {
  const tr = useT();
  const installed = useInstalledFonts();
  const pixels = Number(size.value ?? size.default);
  const [preview, setPreview] = useDraft(pixels);
  const value = String(font.value || DEFAULT_FONT[kind]);
  const own = value !== DEFAULT_FONT[kind] && value !== "system";
  const missing = own && !measureFonts([value]).get(value)?.present;
  const save = (item: RuntimeSetting, next: unknown) => {
    ctx.save(item.key, next === item.default ? null : next, "user").catch(() => undefined);
  };
  const changed = [font, size].filter((item) => !item.env_override && item.value !== item.default);
  const sizes = size.choices.map(Number);
  const sample: CSSProperties = { fontFamily: fontStack(kind, value), fontSize: preview };
  return <SettingRow item={font} ctx={ctx} advice={missing ? tr("web.fonts.missing") : undefined}
    control={({ label, disabled, apply }) => <div className="font-controls">
      {changed.length > 0 && <ResetButton label={tr("web.fonts.reset_named", { name: label })}
        tip={tr("web.fonts.reset")} onClick={() => changed.forEach((item) => save(item, item.default))} />}
      <FontSelect kind={kind} label={label} value={value} disabled={disabled} apply={apply} installed={installed} />
      <RangeControl label={tr(`web.setting.${size.key}`)} stored={size.value} disabled={size.env_override} actions={[]}
        apply={(next) => save(size, next)} min={Math.min(...sizes)} max={Math.max(...sizes)} step={1} unit="px"
        mark={Number(size.default)} fallback={pixels} onPreview={setPreview} />
    </div>}>
    {kind === "code" ? <pre className="fs-prev" style={sample}>{CODE_SAMPLE}</pre>
      : <div className="fs-prev" style={sample}>
        {tr("web.settings.message_size_preview_before")}<code>refreshToken()</code>
        {tr("web.settings.message_size_preview_after")}
      </div>}
  </SettingRow>;
}
