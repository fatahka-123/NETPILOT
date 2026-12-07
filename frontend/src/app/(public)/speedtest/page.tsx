"use client";
import OoklaSpeedtest from "@/components/OoklaSpeedtest";

export default function Page() {
  return (
    <div className="mx-auto max-w-3xl px-4 py-12">
      <h1 className="text-3xl font-bold">Internet speed test</h1>
      <p className="mb-6 mt-2 text-slate-500">Check your connection with Speedtest by Ookla. NetPilot customers can save results in their portal to compare with their plan.</p>
      <OoklaSpeedtest mode="public" />
    </div>
  );
}
