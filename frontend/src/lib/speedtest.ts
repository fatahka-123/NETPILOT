/**
 * NetPilot Speed Test engine — measures like Ookla does:
 *  1. Ping: 20 small requests; ping = median, jitter = average change between one ping and the next.
 *  2. Download: 6 parallel streams for 10 s. The first 2 s (connections speeding up) are left out of the result.
 *  3. Upload: 4 parallel streams for 10 s, counted from the browser's upload progress, same 2 s warm-up.
 *
 * Where it measures to (a "target"):
 *  - Cloudflare's nearest server (default; Cloudflare has servers in Nairobi and Mombasa, so Kenyan customers see
 *    their real speed, and the test data doesn't count against NetPilot's hosting bandwidth),
 *  - a NetPilot speed test server close to customers (deploy/speedtest-server, Admin → Settings → speedtest.server_url),
 *  - or this NetPilot site itself (fallback).
 */

export type Target = {
  ping: () => string;
  download: (bytes: number) => string;
  upload: () => string;
  streamsDown: number;
  streamsUp: number;
};

export function netpilotTarget(base: string): Target {
  if (!base.endsWith("/")) base += "/";
  return {
    ping: () => `${base}ping/?r=${rnd()}`,
    download: (bytes) => `${base}download/?size=${Math.max(1, Math.round(bytes / 1048576))}&r=${rnd()}`,
    upload: () => `${base}upload/?r=${rnd()}`,
    streamsDown: 6, streamsUp: 4,
  };
}

/** Cloudflare's public speed test service (the one behind speed.cloudflare.com). */
export const CLOUDFLARE = "https://speed.cloudflare.com";
export function cloudflareTarget(): Target {
  return {
    ping: () => `${CLOUDFLARE}/__down?bytes=0&r=${rnd()}`,
    download: (bytes) => `${CLOUDFLARE}/__down?bytes=${bytes}&r=${rnd()}`,
    upload: () => `${CLOUDFLARE}/__up?r=${rnd()}`,
    streamsDown: 8, streamsUp: 4,
  };
}

/** Cloudflare data centres near NetPilot's customers (airport code → city). */
const COLO_CITY: Record<string, string> = {
  NBO: "Nairobi", MBA: "Mombasa", DAR: "Dar es Salaam", EBB: "Kampala", KGL: "Kigali", ADD: "Addis Ababa",
  JIB: "Djibouti", JNB: "Johannesburg", CPT: "Cape Town", DUR: "Durban", LOS: "Lagos", ACC: "Accra", CAI: "Cairo",
  MPM: "Maputo", LUN: "Lusaka", HRE: "Harare", MRU: "Mauritius", FIH: "Kinshasa", DXB: "Dubai", FJR: "Fujairah",
  MCT: "Muscat", BAH: "Bahrain", DOH: "Doha", RUH: "Riyadh", JED: "Jeddah", BOM: "Mumbai", LHR: "London",
  FRA: "Frankfurt", AMS: "Amsterdam", MRS: "Marseille", CDG: "Paris", MXP: "Milan", MAD: "Madrid", IST: "Istanbul",
};

/**
 * City of the Cloudflare server the test actually talks to (best effort). The edge's own /cdn-cgi/trace names the
 * data centre that answers; /meta can name a different place (where Cloudflare runs the test code), which made
 * the label say "Dar es Salaam" while the visitor was really on Cloudflare's Mombasa server.
 */
export async function cloudflareCity(): Promise<string> {
  const timed = async (url: string) => {
    const c = new AbortController();
    const t = setTimeout(() => c.abort(), 3000);
    try { return await fetch(url, { credentials: "omit", cache: "no-store", signal: c.signal }); } finally { clearTimeout(t); }
  };
  try {
    const trace = await (await timed(`${CLOUDFLARE}/cdn-cgi/trace?r=${rnd()}`)).text();
    const colo = (trace.match(/^colo=(\w+)$/m) || [])[1];
    if (colo) return COLO_CITY[colo] || colo;
  } catch { /* fall through */ }
  try {
    const m = await (await timed(`${CLOUDFLARE}/meta`)).json();
    return String(m?.colo?.city || m?.city || "").slice(0, 40);
  } catch { return ""; }
}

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
const PHASE_SECONDS = 10;
const WARMUP_SECONDS = 2;
const DOWNLOAD_CHUNK_BYTES = 25 * 1024 * 1024;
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
async function onePing(full: string, signal: AbortSignal): Promise<number> {
  const t0 = performance.now();
  const r = await fetch(full, { cache: "no-store", credentials: "omit", signal });
  await r.arrayBuffer();
  const elapsed = performance.now() - t0;
  await checkStatus(r);
  const entries = performance.getEntriesByName(new URL(full, location.href).href) as PerformanceResourceTiming[];
  const e = entries[entries.length - 1];
  if (e && e.requestStart > 0 && e.responseStart > e.requestStart) {
    // Leave out the time the server spent preparing the reply (it says so in Server-Timing), as Cloudflare's own
    // test does: only the time on the network counts as ping.
    const server = (e.serverTiming ?? []).reduce((a, t) => a + (Number.isFinite(t.duration) ? t.duration : 0), 0);
    const net = e.responseStart - e.requestStart - server;
    return net > 0 ? net : e.responseStart - e.requestStart;
  }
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
  /**
   * Final speed, the way Ookla's web test works it out: the speed of each moment (every ~0.2 s) after the warm-up,
   * leaving out the slowest 30% (brief dips, e.g. Wi-Fi hiccups) and the fastest 10% (bursts), averaging the rest.
   */
  final(): number {
    const s = this.samples;
    if (s.length < 2) return 0;
    const speeds: number[] = [];
    for (let i = 1; i < s.length; i++) {
      const dt = (s[i].t - s[i - 1].t) / 1000;
      if (s[i - 1].t >= WARMUP_SECONDS * 1000 && dt > 0) speeds.push(((s[i].b - s[i - 1].b) * 8) / dt / 1e6);
    }
    if (speeds.length < 5) { // very short run: plain average from start to end
      const dt = (s[s.length - 1].t - s[0].t) / 1000;
      return dt > 0 ? ((s[s.length - 1].b - s[0].b) * 8) / dt / 1e6 : 0;
    }
    speeds.sort((a, b) => a - b);
    const kept = speeds.slice(Math.floor(speeds.length * 0.3), Math.ceil(speeds.length * 0.9));
    return kept.reduce((a, b) => a + b, 0) / kept.length;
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

function downloadStream(target: Target, meter: Meter, stop: AbortSignal) {
  return (async () => {
    while (!stop.aborted) {
      const r = await fetch(target.download(DOWNLOAD_CHUNK_BYTES), { cache: "no-store", credentials: "omit", signal: stop });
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

function uploadStream(target: Target, payload: Blob, meter: Meter, stop: AbortSignal) {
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
        xhr.open("POST", target.upload());
        // text/plain keeps it a "simple" request: no extra permission round trip to another server first.
        xhr.setRequestHeader("Content-Type", "text/plain");
        xhr.send(payload);
      });
    }
  })();
}

function randomPayload(bytes: number): Blob {
  // Random letters: can't be compressed on the way, and is valid text for text/plain.
  const letters = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";
  const buf = new Uint8Array(bytes);
  for (let i = 0; i < bytes; i += 65536) crypto.getRandomValues(buf.subarray(i, Math.min(i + 65536, bytes)));
  for (let i = 0; i < bytes; i++) buf[i] = letters.charCodeAt(buf[i] % 62);
  return new Blob([buf], { type: "text/plain" });
}

export async function runSpeedTest(target: Target, onProgress: (p: Progress) => void, signal: AbortSignal): Promise<SpeedResult> {
  const partial: Partial<SpeedResult> = {};
  const emit = (phase: Phase, mbps: number, fraction: number) => onProgress({ phase, mbps, fraction, partial: { ...partial } });
  performance.clearResourceTimings?.();

  // 1. Ping and jitter
  emit("ping", 0, 0);
  try {
    await onePing(target.ping(), signal); // opens the connection; not counted
  } catch (e: any) {
    if (e?.name === "AbortError" || e instanceof SpeedTestError) throw e;
    throw new SpeedTestError("Couldn't reach the speed test server. Check that you're connected to the internet.");
  }
  const pings: number[] = [];
  for (let i = 0; i < PING_COUNT; i++) {
    pings.push(await onePing(target.ping(), signal));
    emit("ping", 0, (i + 1) / PING_COUNT);
  }
  const sorted = [...pings].sort((a, b) => a - b);
  // Idle ping: the typical low value (25th percentile), so a few Wi-Fi hiccups don't inflate it.
  partial.latency_ms = round(sorted[Math.floor(sorted.length / 4)], 0);
  partial.jitter_ms = round(pings.slice(1).reduce((a, p, i) => a + Math.abs(p - pings[i]), 0) / (pings.length - 1), 1);
  emit("ping", 0, 1);

  // 2. Download
  const down: Meter = { bytes: 0 };
  partial.download_mbps = round(await runPhase(down,
    (stop) => Array.from({ length: target.streamsDown }, (_, i) => sleep(i * 100).then(() => downloadStream(target, down, stop))),
    (mbps, f) => emit("download", mbps, f), signal));
  emit("download", partial.download_mbps, 1);

  // 3. Upload
  const payload = randomPayload(UPLOAD_CHUNK_BYTES);
  const up: Meter = { bytes: 0 };
  partial.upload_mbps = round(await runPhase(up,
    (stop) => Array.from({ length: target.streamsUp }, (_, i) => sleep(i * 100).then(() => uploadStream(target, payload, up, stop))),
    (mbps, f) => emit("upload", mbps, f), signal));
  emit("done", 0, 1);

  return partial as SpeedResult;
}
