"use client";
import NetPilotSpeedtest from "@/components/NetPilotSpeedtest";
import OoklaSpeedtest from "@/components/OoklaSpeedtest";

export default function Page() {
  return (
    <div className="mx-auto max-w-4xl px-4 py-12">
      <h1 className="text-3xl font-bold">Internet speed test</h1>
      <p className="mb-6 mt-2 text-slate-500">Check your download, upload, ping and jitter in about 25 seconds. NetPilot customers can test in their portal to save results and compare them with their plan.</p>
      <NetPilotSpeedtest mode="public" />
      <p className="mb-2 mt-8 text-sm text-slate-500">Want a second opinion? Compare with Speedtest by Ookla:</p>
      <OoklaSpeedtest mode="public" />
    </div>
  );
}
