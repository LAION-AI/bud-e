import { parsePcmContentType } from "./openrouter.ts";
import {
  orderedSpeech,
  SpeechHttpError,
  type SpeechJob,
  type SpeechSource,
} from "./speechQueue.ts";

export class SpeechPlayer {
  private context: AudioContext;
  private scheduledUntil = 0;
  private sources = new Set<AudioBufferSourceNode>();
  private ready = false;
  private closed = false;
  private stopped = new AbortController();

  constructor(
    private update: (state: "loading" | "playing" | "paused" | "done") => void,
  ) {
    this.context = new AudioContext();
    update("loading");
    // Unlock audio on the original click, not after awaiting the provider.
    void this.context.resume().catch(() => {});
  }
  get signal() {
    return this.stopped.signal;
  }
  toggle() {
    if (this.closed) return;
    if (this.context.state === "running") {
      void this.context.suspend();
      this.update("paused");
    } else {
      void this.context.resume();
      this.update(this.sources.size ? "playing" : "loading");
    }
  }
  close() {
    if (this.closed) return;
    this.closed = true;
    this.stopped.abort();
    for (const source of this.sources) source.stop();
    this.sources.clear();
    void this.context.close().catch(() => {});
  }
  private append = (buffer: AudioBuffer) => {
    if (this.closed) return;
    const source = this.context.createBufferSource();
    source.buffer = buffer;
    source.connect(this.context.destination);
    this.sources.add(source);
    source.onended = () => {
      this.sources.delete(source);
      source.disconnect();
      if (!this.closed && !this.sources.size) {
        this.update(this.ready ? "done" : "loading");
      }
    };
    const now = this.context.currentTime;
    const start = this.scheduledUntil > now ? this.scheduledUntil : now + .012;
    source.start(start);
    this.scheduledUntil = start + buffer.duration;
    this.update(this.context.state === "running" ? "playing" : "paused");
  };
  private decode = async (
    source: SpeechSource,
    emit: (part: AudioBuffer) => void,
    signal: AbortSignal,
  ) => {
    const type = source instanceof Response
      ? source.headers.get("content-type") ?? ""
      : source.type;
    if (type && !/^(?:audio\/|application\/octet-stream)/i.test(type)) {
      if (source instanceof Response) await source.body?.cancel();
      // It is a malformed provider response, not an unsupported user input.
      throw new SpeechHttpError(
        502,
        "Der Anbieter hat kein unterstütztes Audio geliefert.",
      );
    }
    const bytes = await readAudio(source, signal);
    if (!bytes.length) return;
    if (/^audio\/(?:pcm|l16)\b/i.test(type)) {
      const { rate, channels } = parsePcmContentType(type);
      if (rate < 8_000 || rate > 192_000 || channels < 1 || channels > 2) {
        throw new SpeechHttpError(502, "Nicht unterstütztes PCM-Format.");
      }
      const stride = channels * 2;
      if (bytes.length % stride) {
        throw new Error("Der Audiostream ist unvollständig.");
      }
      const frames = bytes.length / stride;
      const audio = this.context.createBuffer(channels, frames, rate);
      const view = new DataView(
        bytes.buffer,
        bytes.byteOffset,
        bytes.byteLength,
      );
      for (let c = 0; c < channels; c++) {
        const data = audio.getChannelData(c);
        for (let i = 0; i < frames; i++) {
          data[i] = view.getInt16(i * stride + c * 2, true) / 32768;
        }
      }
      emit(audio);
      return;
    }
    if (bytes.length >= 12) {
      const view = new DataView(
        bytes.buffer,
        bytes.byteOffset,
        bytes.byteLength,
      );
      if (
        view.getUint32(0) === 0x52494646 && view.getUint32(8) === 0x57415645 &&
        view.getUint32(4, true) > bytes.length - 8
      ) throw new Error("Die WAV-Datei ist unvollständig.");
    }
    emit(await this.context.decodeAudioData(bytes.buffer));
  };
  async run(
    jobs: SpeechJob[],
    options?: Parameters<typeof orderedSpeech<AudioBuffer>>[4],
  ) {
    const count = await orderedSpeech(
      jobs,
      this.decode,
      this.append,
      this.signal,
      options,
    );
    this.ready = true;
    if (!this.sources.size && !this.closed) this.update("done");
    return count;
  }
}

async function readAudio(
  source: SpeechSource,
  signal: AbortSignal,
): Promise<Uint8Array<ArrayBuffer>> {
  const max = 12_000_000;
  signal.throwIfAborted();
  if (source instanceof Blob) {
    if (source.size > max) throw new Error("Audiodaten sind zu groß.");
    const bytes = await source.arrayBuffer();
    signal.throwIfAborted();
    return new Uint8Array(bytes);
  }
  if (!source.body) return new Uint8Array();
  const reader = source.body.getReader();
  const abort = () => void reader.cancel().catch(() => {});
  signal.addEventListener("abort", abort, { once: true });
  const parts: Uint8Array[] = [];
  let total = 0;
  try {
    for (;;) {
      const { value, done } = await reader.read();
      signal.throwIfAborted();
      if (done) break;
      total += value.length;
      if (total > max) throw new Error("Audiodaten sind zu groß.");
      parts.push(value);
    }
  } finally {
    signal.removeEventListener("abort", abort);
    abort();
    reader.releaseLock();
  }
  const bytes = new Uint8Array(total);
  let at = 0;
  for (const part of parts) {
    bytes.set(part, at);
    at += part.length;
  }
  return bytes;
}
