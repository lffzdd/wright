/** The one format every speech provider reads, at the rate they work with. */
export const RATE = 16_000;

export function wavFrom(samples: Float32Array, rate = RATE): Blob {
  const view = new DataView(new ArrayBuffer(44 + samples.length * 2));
  const word = (at: number, text: string) => [...text].forEach((sign, n) => view.setUint8(at + n, sign.charCodeAt(0)));
  word(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  word(8, "WAVEfmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, rate, true);
  view.setUint32(28, rate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  word(36, "data");
  view.setUint32(40, samples.length * 2, true);
  samples.forEach((sample, n) => {
    const level = Math.max(-1, Math.min(1, sample));
    view.setInt16(44 + n * 2, level * (level < 0 ? 0x8000 : 0x7fff), true);
  });
  return new Blob([view.buffer], { type: "audio/wav" });
}

/** What the browser recorded, in whatever format it has, as mono WAV. */
export async function toWav(recorded: Blob): Promise<Blob> {
  const reader = new AudioContext();
  try {
    const sound = await reader.decodeAudioData(await recorded.arrayBuffer());
    const target = new OfflineAudioContext(1, Math.max(1, Math.ceil(sound.duration * RATE)), RATE);
    const source = target.createBufferSource();
    source.buffer = sound;
    source.connect(target.destination);
    source.start();
    return wavFrom((await target.startRendering()).getChannelData(0));
  } finally {
    reader.close().catch(() => undefined);
  }
}
