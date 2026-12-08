/**
 * NetPilot Speed Test engine — measures like Ookla does:
 *  1. Ping: 20 small requests; ping = median, jitter = average change between one ping and the next.
 *  2. Download: 6 parallel streams for 10 s. The first 2 s (connections speeding up) are left out of the result.
 *  3. Upload: 4 parallel streams for 10 s, counted from the browser's upload progress, same 2 s warm-up.
 *
 * The server is either this NetPilot site (default) or a dedicated speed test server close to customers
 * (deploy/speedtest-server), set in Admin → Settings → speedtest.server_url.
 */

export type Phase = "idle" | "ping" | "download" | "upload" | "done";
export type SpeedResult = { latency_ms: number; jitter_ms: number; download_mbps: number; upload_mbps: number };
export type Progress = {
  phase: Phase;
  /** Live speed (Mbps) in the download/upload phase. */
  mbps: number;
  /** 0–1 through the current phase. */
  fraction: number;
  partial: Partial<SpeedResult>;
};

const PING_COUNT = 20;
const STREAMS_DOWN = 6;
const STREAMS_UP = 4;
const PHASE_SECONDS = 10;
const WARMUP_SECONDS = 2;
const DOWNLOAD_CHUNK_MB = 25;
const UPLOAD_CHUNK_BYTES = 4 * 1024 * 1024;

export class SpeedTestError extends Error {}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const rnd = () => Math.random().toString(36).slice(2);

function round(n: number, digits = 2) {
  const f = 10 ** digits;
  return Math.round(n * f) / f;
}

async function checkStatus(r: Response) {
  if (r.status === 429) throw new SpeedTestError("You've reached the speed test limit for this hour. Please try again a little later.");
  if (!r.ok) throw new SpeedTestError(`The speed test server answered with an error (${r.status}). Please try again.`);
}

/** Time one small request. Uses the browser's own network timing when it's available (more exact than a stopwatch). */
async function onePing(url: string, signal: AbortSignal): Promise<number> {
  const full = `${url}?r=${rnd()}`;
  const t0 = performance.now();
  const r = await fetch(full, { cache: "no-store", credentials: "omit", signal });
  await r.arrayBuffer();
  const elapsed = performance.now() - t0;
  await checkStatus(r);
  const entries = performance.getEntriesByName(new URL(full, location.href).href) as PerformanceResourceTiming[];
  const e = entries[entries.length - 1];
  if (e && e.requestStart > 0 && e.responseStart > e.requestStart) return e.responseStart - e.requestStart;
  return elapsed;
}

type Meter = { bytes: number };

/** Live speed over the last ~1.5 s, and the final speed after the warm-up. */
class SpeedSampler {
  private samples: { t: number; b: number }[] = [];
  private start = performance.now();
  constructor(private meter: Meter) {}
  sample() {
    const t = performance.now() - this.start;
    this.samples.push({ t, b: this.meter.bytes });
    return t;
  }
  live(): number {
    const s = this.samples;
    if (s.length < 2) return 0;
    const last = s[s.length - 1];
    let first = s[0];
    for (let i = s.length - 1; i >= 0; i--) { if (last.t - s[i].t >= 1500) { first = s[i]; break; } }
    const dt = (last.t - first.t) / 1000;
    return dt > 0 ? ((last.b - first.b) * 8) / dt / 1e6 : 0;
  }
  final(): number {
    const s = this.samples;
    if (s.length < 2) return 0;
    const last = s[s.length - 1];
    // From the warm-up point (or the start, for very short runs) to the end.
    const from = s.find((x) => x.t >= WARMUP_SECONDS * 1000 && x.t < last.t) ?? s[0];
    const dt = (last.t - from.t) / 1000;
    return dt > 0 ? ((last.b - from.b) * 8) / dt / 1e6 : 0;
  }
}

async function runPhase(
  meter: Meter, startStreams: (stop: AbortSignal) => Promise<unknown>[], onTick: (mbps: number, fraction: number) => void, signal: AbortSignal,
): Promise<number> {
  const stop = new AbortController();
  const abort = () => stop.abort();
  signal.addEventListener("abort", abort);
  const sampler = new SpeedSampler(meter);
  sampler.sample();
  let failure: unknown = null;
  const streams = startStreams(stop.signal).map((p) => p.catch((e) => { if (!stop.signal.aborted) failure = e; }));
  try {
    while (!stop.signal.aborted) {
      await sleep(200);
      const t = sampler.sample();
      onTick(sampler.live(), Math.min(1, t / (PHASE_SECONDS * 1000)));
      if (failure) break;
      if (t >= PHASE_SECONDS * 1000) break;
    }
  } finally {
    stop.abort();
    signal.removeEventListener("abort", abort);
  }
  await Promise.all(streams);
  if (signal.aborted) throw new DOMException("Stopped", "AbortError");
  const result = sampler.final();
  if (failure && result <= 0) throw failure;
  return result;
}

function downloadStream(base: string, meter: Meter, stop: AbortSignal) {
  return (async () => {
    while (!stop.aborted) {
      const r = await fetch(`${base}download/?size=${DOWNLOAD_CHUNK_MB}&r=${rnd()}`, { cache: "no-store", credentials: "omit", signal: stop });
      await checkStatus(r);
      const reader = r.body?.getReader();
      if (!reader) { meter.bytes += (await r.arrayBuffer()).byteLength; continue; }
      try {
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          meter.bytes += value.byteLength;
        }
      } finally { reader.releaseLock?.(); }
    }
  })();
}

function uploadStream(base: string, payload: Blob, meter: Meter, stop: AbortSignal) {
  return (async () => {
    while (!stop.aborted) {
      await new Promise<void>((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        let sent = 0;
        const onStop = () => xhr.abort();
        stop.addEventListener("abort", onStop, { once: true });
        xhr.upload.onprogress = (e) => { meter.bytes += e.loaded - sent; sent = e.loaded; };
        xhr.onload = () => {
          stop.removeEventListener("abort", onStop);
          if (xhr.status === 429) return reject(new SpeedTestError("You've reached the speed test limit for this hour. Please try again a little later."));
          if (xhr.status >= 400) return reject(new SpeedTestError(`The speed test server answered with an error (${xhr.status}).`));
          meter.bytes += payload.size - sent; // the last progress event can come in short
          resolve();
        };
        xhr.onerror = () => { stop.removeEventListener("abort", onStop); reject(new SpeedTestError("The upload test lost its connection.")); };
        xhr.onabort = () => resolve();
        xhr.open("POST", `${base}upload/?r=${rnd()}`);
        xhr.setRequestHeader("Content-Type", "application/octet-stream");
        xhr.send(payload);
      });
    }
  })();
}

function randomPayload(bytes: number): Blob {
  const buf = new Uint8Array(bytes);
  for (let i = 0; i < bytes; i += 65536) crypto.getRandomValues(buf.subarray(i, Math.min(i + 65536, bytes)));
  return new Blob([buf], { type: "application/octet-stream" });
}

export async function runSpeedTest(base: string, onProgress: (p: Progress) => void, signal: AbortSignal): Promise<SpeedResult> {
  if (!base.endsWith("/")) base += "/";
  const partial: Partial<SpeedResult> = {};
  const emit = (phase: Phase, mbps: number, fraction: number) => onProgress({ phase, mbps, fraction, partial: { ...partial } });
  performance.clearResourceTimings?.();

  // 1. Ping and jitter
  emit("ping", 0, 0);
  try {
    await onePing(`${base}ping/`, signal); // opens the connection; not counted
  } catch (e: any) {
    if (e?.name === "AbortError" || e instanceof SpeedTestError) throw e;
    throw new SpeedTestError("Couldn't reach the speed test server. Check that you're connected to the internet.");
  }
  const pings: number[] = [];
  for (let i = 0; i < PING_COUNT; i++) {
    pings.push(await onePing(`${base}ping/`, signal));
    emit("ping", 0, (i + 1) / PING_COUNT);
  }
  const sorted = [...pings].sort((a, b) => a - b);
  partial.latency_ms = round(sorted[Math.floor(sorted.length / 2)], 0);
  partial.jitter_ms = round(pings.slice(1).reduce((a, p, i) => a + Math.abs(p - pings[i]), 0) / (pings.length - 1), 1);
  emit("ping", 0, 1);

  // 2. Download
  const down: Meter = { bytes: 0 };
  partial.download_mbps = round(await runPhase(down,
    (stop) => Array.from({ length: STREAMS_DOWN }, (_, i) => sleep(i * 100).then(() => downloadStream(base, down, stop))),
    (mbps, f) => emit("download", mbps, f), signal));
  emit("download", partial.download_mbps, 1);

  // 3. Upload
  const payload = randomPayload(UPLOAD_CHUNK_BYTES);
  const up: Meter = { bytes: 0 };
  partial.upload_mbps = round(await runPhase(up,
    (stop) => Array.from({ length: STREAMS_UP }, (_, i) => sleep(i * 100).then(() => uploadStream(base, payload, up, stop))),
    (mbps, f) => emit("upload", mbps, f), signal));
  emit("done", 0, 1);

  return partial as SpeedResult;
}
