export type Recorder = {
  /** How loud it is now, from 0 to 1. */
  level: () => number;
  /** Ends the recording and gives what was recorded. */
  stop: () => Promise<Blob>;
  /** Ends the recording and forgets it. */
  cancel: () => void;
};

/** Starts to record. Rejects with the browser's error when there is no microphone or no permission. */
export async function record(): Promise<Recorder> {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  });
  const parts: Blob[] = [];
  const recorder = new MediaRecorder(stream);
  recorder.ondataavailable = (event) => { if (event.data.size) parts.push(event.data); };
  const context = new AudioContext();
  const meter = context.createAnalyser();
  meter.fftSize = 512;
  context.createMediaStreamSource(stream).connect(meter);
  const samples = new Uint8Array(meter.fftSize);
  // The browser shows that it listens for as long as a track is open.
  const release = () => {
    stream.getTracks().forEach((track) => track.stop());
    context.close().catch(() => undefined);
  };
  recorder.start();
  return {
    level: () => {
      meter.getByteTimeDomainData(samples);
      const peak = samples.reduce((most, sample) => Math.max(most, Math.abs(sample - 128)), 0);
      return Math.min(1, peak / 64);
    },
    stop: () => new Promise((resolve) => {
      recorder.onstop = () => { release(); resolve(new Blob(parts, { type: recorder.mimeType })); };
      if (recorder.state === "inactive") recorder.onstop(new Event("stop"));
      else recorder.stop();
    }),
    cancel: () => {
      recorder.onstop = null;
      if (recorder.state !== "inactive") recorder.stop();
      release();
    },
  };
}
