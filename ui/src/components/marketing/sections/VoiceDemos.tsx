"use client";

import { Pause, Play } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { cn } from "@/lib/utils";

import { Container, MonoLabel, Section, SectionHeader } from "../primitives";
import { Waveform } from "../visuals/Waveform";
import { DEMO_VOICES, type DemoVoice } from "../voice-demos";

const FILTERS = ["All", "Hindi", "Hinglish", "English"] as const;
type Filter = (typeof FILTERS)[number];

const BARS = 56;

/** Loudness per slice of the clip (0 to 1), read from the real audio file. */
async function loadPeaks(src: string): Promise<number[]> {
  const res = await fetch(src);
  if (!res.ok) throw new Error(`clip ${res.status}`);
  const ctx = new AudioContext();
  try {
    const data = (await ctx.decodeAudioData(await res.arrayBuffer())).getChannelData(0);
    const size = Math.floor(data.length / BARS);
    const peaks = Array.from({ length: BARS }, (_, i) => {
      let max = 0;
      for (let j = i * size; j < (i + 1) * size; j++) max = Math.max(max, Math.abs(data[j]));
      return max;
    });
    const top = Math.max(...peaks) || 1;
    return peaks.map((p) => p / top);
  } finally {
    void ctx.close();
  }
}

/** The clip's own sound wave; the part already played is filled in. */
function ClipWave({ peaks, progress, active }: { peaks: number[] | null; progress: number; active: boolean }) {
  if (!peaks) return <Waveform bars={BARS} state="idle" />;
  return (
    <div className="flex h-full items-center gap-[2px]" aria-hidden>
      {peaks.map((p, i) => (
        <span
          key={i}
          className={cn(
            "w-full rounded-full transition-colors duration-100",
            active && i / BARS < progress ? "bg-rs-accent" : "bg-rs-muted/50",
          )}
          style={{ height: `${Math.max(8, Math.round(p * 100))}%` }}
        />
      ))}
    </div>
  );
}

export function VoiceDemos() {
  const [filter, setFilter] = useState<Filter>("All");
  const [playing, setPlaying] = useState<string | null>(null);
  const [progress, setProgress] = useState(0);
  const [missing, setMissing] = useState<Set<string>>(new Set());
  const [peaks, setPeaks] = useState<Record<string, number[]>>({});
  const audio = useRef<HTMLAudioElement | null>(null);

  const markMissing = (id: string) => setMissing((prev) => new Set(prev).add(id));

  // Draw each clip's real wave. Without Web Audio (or if decoding fails) the cards keep the placeholder bars.
  useEffect(() => {
    if (typeof AudioContext === "undefined" || typeof fetch === "undefined") return;
    let alive = true;
    for (const v of DEMO_VOICES) {
      loadPeaks(`/demo-voices/${v.id}.mp3`).then(
        (p) => alive && setPeaks((prev) => ({ ...prev, [v.id]: p })),
        () => alive && markMissing(v.id),
      );
    }
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => () => audio.current?.pause(), []);

  // Move the fill along with the clip.
  useEffect(() => {
    if (!playing) return;
    let raf = 0;
    const tick = () => {
      const el = audio.current;
      if (el && el.duration) setProgress(el.currentTime / el.duration);
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing]);

  const toggle = (voice: DemoVoice) => {
    audio.current?.pause();
    if (playing === voice.id) {
      setPlaying(null);
      return;
    }
    const el = new Audio(`/demo-voices/${voice.id}.mp3`);
    el.onended = () => {
      setPlaying(null);
      setProgress(0);
    };
    el.onerror = () => {
      setPlaying(null);
      markMissing(voice.id);
    };
    audio.current = el;
    setProgress(0);
    setPlaying(voice.id);
    el.play().catch(() => el.onerror?.(new Event("error")));
  };

  const voices = DEMO_VOICES.filter((v) => filter === "All" || v.language === filter);

  return (
    <Section id="hear-the-voices">
      <Container>
        <SectionHeader
          eyebrow="Hear it"
          title="Pick a voice your callers will trust."
          description="Press play on a voice. Each clip is a short recording of a sample line, so you can judge the sound before you set anything up."
        />

        <div role="group" aria-label="Filter voices by language" className="mt-8 flex flex-wrap gap-2">
          {FILTERS.map((f) => (
            <button
              key={f}
              type="button"
              aria-pressed={filter === f}
              onClick={() => setFilter(f)}
              className={cn(
                "min-h-11 cursor-pointer rounded-full border px-4 text-[14px] font-medium transition-colors duration-150",
                filter === f
                  ? "border-rs-accent bg-rs-accent text-rs-accent-fg"
                  : "border-rs-border-strong bg-rs-surface text-rs-text-2 hover:bg-rs-elevated hover:text-rs-text",
              )}
            >
              {f}
            </button>
          ))}
        </div>

        <ul className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {voices.map((voice) => {
            const isPlaying = playing === voice.id;
            const isMissing = missing.has(voice.id);
            return (
              <li
                key={voice.id}
                className={cn(
                  "rounded-2xl border bg-rs-surface p-5 transition-colors duration-200",
                  isPlaying ? "border-rs-accent" : "border-rs-border-strong",
                )}
              >
                <div className="flex items-center gap-4">
                  <button
                    type="button"
                    onClick={() => toggle(voice)}
                    disabled={isMissing}
                    aria-label={`${isPlaying ? "Pause" : "Play"} ${voice.name}, ${voice.language} ${voice.gender.toLowerCase()} voice`}
                    className="flex size-12 shrink-0 cursor-pointer items-center justify-center rounded-full bg-rs-accent text-rs-accent-fg transition-colors duration-150 hover:bg-rs-accent-hover disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    {isPlaying ? <Pause className="size-5" aria-hidden /> : <Play className="size-5 translate-x-px" aria-hidden />}
                  </button>
                  <div className="min-w-0 flex-1">
                    <p className="font-rs-display text-[18px] font-semibold text-rs-text">{voice.name}</p>
                    <MonoLabel>
                      {voice.language} · {voice.gender}
                    </MonoLabel>
                  </div>
                  <span className="shrink-0 rounded-full border border-rs-border px-2.5 py-1 text-[12px] text-rs-text-2">
                    {voice.scene}
                  </span>
                </div>
                <div className="mt-4 h-14 rounded-lg bg-rs-bg px-3 py-2">
                  <ClipWave peaks={peaks[voice.id] ?? null} progress={progress} active={isPlaying} />
                </div>
                <p className="mt-4 text-[14.5px] leading-relaxed text-rs-text-2">
                  {isMissing ? "Sample not added yet." : `“${voice.line}”`}
                </p>
              </li>
            );
          })}
        </ul>
        <p className="mt-6 text-[12.5px] text-rs-muted" aria-live="polite">
          {playing ? "Playing a sample voice." : "Sample recordings of the voices you can choose for your agent."}
        </p>
      </Container>
    </Section>
  );
}
