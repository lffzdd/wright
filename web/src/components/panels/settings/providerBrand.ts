/** Provider marks and colors aligned with Loom's demo catalog (fallback: stable hash). */
const KNOWN: Record<string, { mark: string; color: string }> = {
  anthropic: { mark: "A", color: "#d97757" },
  openai: { mark: "O", color: "#10a37f" },
  google: { mark: "G", color: "#4285f4" },
  openrouter: { mark: "OR", color: "#6467f2" },
  deepseek: { mark: "D", color: "#4d6bfe" },
  ollama: { mark: "Ol", color: "#52525b" },
  qwen: { mark: "Q", color: "#6366f1" },
  groq: { mark: "Gq", color: "#f55036" },
  mistral: { mark: "Mi", color: "#fa500f" },
  xai: { mark: "X", color: "#0a0a0a" },
};

function hashColor(id: string) {
  let hash = 0;
  for (let i = 0; i < id.length; i += 1) hash = (hash * 31 + id.charCodeAt(i)) >>> 0;
  const hue = hash % 360;
  return `hsl(${hue} 45% 42%)`;
}

export function providerBrand(providerId: string, providerName: string) {
  const known = KNOWN[providerId.toLowerCase()];
  if (known) return known;
  const mark = providerName.trim().slice(0, 2).toUpperCase() || providerId.slice(0, 2).toUpperCase();
  return { mark, color: hashColor(providerId) };
}