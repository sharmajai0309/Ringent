"use client";

import { PhoneIncoming, PhoneOutgoing } from "lucide-react";
import { useState } from "react";

import { BrandLogo } from "@/components/BrandLogo";
import { cn } from "@/lib/utils";

import { Chip, MonoLabel } from "../primitives";
import type { Scenario } from "./scenarios";
import { Waveform, type WaveState } from "./Waveform";

const STATE_LABEL: Record<WaveState, string> = {
  idle: "Idle",
  listening: "Listening to caller",
  speaking: "Agent speaking",
};

/**
 * An illustrative voice-agent call screen: who is on the line, what the agent
 * is doing right now, the transcript so far, the topic being handled and the
 * fields captured. Static content, clearly captioned as an example. It is not
 * connected to a call and makes no audio.
 */
export function CallConsole({
  scenario,
  state = "speaking",
  className,
  showLanguageToggle = false,
}: {
  scenario: Scenario;
  state?: WaveState;
  className?: string;
  /** Offer English / Hindi for the transcript when the scenario has `hindiTurns`. */
  showLanguageToggle?: boolean;
}) {
  const [hindi, setHindi] = useState(false);
  const canToggle = showLanguageToggle && Boolean(scenario.hindiTurns);
  const turns = canToggle && hindi ? scenario.hindiTurns! : scenario.turns;
  const DirectionIcon = scenario.direction === "Inbound" ? PhoneIncoming : PhoneOutgoing;

  return (
    <figure
      className={cn(
        "overflow-hidden rounded-2xl border border-rs-border-strong bg-rs-surface shadow-[0_30px_80px_-30px_rgba(0,0,0,0.9)]",
        className,
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-rs-border px-4 py-3 sm:px-5">
        <div className="flex min-w-0 items-center gap-3">
          <BrandLogo mark className="h-8 shrink-0" />
          <div className="min-w-0">
            <p className="truncate text-[14.5px] font-semibold text-rs-text">
              {scenario.agentName} <span className="font-normal text-rs-text-2">· {scenario.agentRole}</span>
            </p>
            <MonoLabel>{scenario.businessLabel}</MonoLabel>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Chip>
            <DirectionIcon className="size-3.5" aria-hidden />
            {scenario.direction} call
          </Chip>
          <span className="font-mono text-[12px] tabular-nums text-rs-text-2">{scenario.timer}</span>
        </div>
      </div>

      <div className="grid md:grid-cols-[1.5fr_1fr]">
        <div className="min-w-0 p-4 sm:p-5">
          <div className="flex items-center justify-between gap-3">
            <p className="flex items-center gap-2 text-[13px] font-medium text-rs-text">
              <span
                className={cn(
                  "rs-live-dot size-2 rounded-full",
                  state === "speaking" ? "bg-rs-accent" : "bg-rs-text",
                )}
                aria-hidden
              />
              {STATE_LABEL[state]}
            </p>
            <MonoLabel>{scenario.languages}</MonoLabel>
          </div>

          <div className="mt-4 h-16 rounded-lg bg-rs-bg px-3 py-2">
            <Waveform bars={44} state={state} />
          </div>

          {canToggle ? (
            <div className="mt-4 flex gap-2" role="group" aria-label="Transcript language">
              {[
                { label: "English", value: false },
                { label: "हिन्दी", value: true },
              ].map((option) => (
                <button
                  key={option.label}
                  type="button"
                  aria-pressed={hindi === option.value}
                  onClick={() => setHindi(option.value)}
                  className={cn(
                    "min-h-9 rounded-md border px-3 text-[13px]",
                    hindi === option.value
                      ? "border-rs-accent text-rs-text"
                      : "border-rs-border text-rs-text-2 hover:text-rs-text",
                  )}
                >
                  {option.label}
                </button>
              ))}
            </div>
          ) : null}

          <ol className="mt-5 space-y-3" aria-label="Example transcript">
            {turns.map((turn, index) => (
              <li key={index} className="flex flex-col gap-1">
                <MonoLabel>{turn.who === "agent" ? scenario.agentName : "Caller"}</MonoLabel>
                <p
                  className={cn(
                    "max-w-[95%] rounded-lg px-3 py-2 text-[14px] leading-relaxed",
                    turn.who === "agent"
                      ? "bg-rs-elevated text-rs-text"
                      : "border border-rs-border text-rs-text-2",
                  )}
                >
                  {turn.text}
                </p>
              </li>
            ))}
          </ol>
        </div>

        <div className="space-y-5 border-t border-rs-border bg-rs-bg-2 p-4 sm:p-5 md:border-l md:border-t-0">
          <div>
            <MonoLabel>Current topic</MonoLabel>
            <ul className="mt-2.5 space-y-1.5">
              {scenario.topics.map((topic, index) => (
                <li
                  key={topic}
                  className={cn(
                    "flex items-center gap-2 text-[13.5px]",
                    index === scenario.activeTopic ? "font-medium text-rs-text" : "text-rs-muted",
                  )}
                >
                  <span
                    className={cn(
                      "size-1.5 shrink-0 rounded-full",
                      index === scenario.activeTopic ? "bg-rs-accent" : "bg-rs-border-strong",
                    )}
                    aria-hidden
                  />
                  {topic}
                  {index === scenario.activeTopic ? <span className="sr-only"> (current)</span> : null}
                </li>
              ))}
            </ul>
          </div>

          <div>
            <MonoLabel>Captured so far</MonoLabel>
            <dl className="mt-2.5 space-y-1.5">
              {scenario.captured.map((field) => (
                <div key={field.label} className="flex items-baseline justify-between gap-3 text-[13.5px]">
                  <dt className="text-rs-muted">{field.label}</dt>
                  <dd className="text-right text-rs-text">{field.value}</dd>
                </div>
              ))}
            </dl>
          </div>

          <div className="flex items-center justify-between gap-3 border-t border-rs-border pt-4">
            <MonoLabel>Outcome</MonoLabel>
            <span className="text-[13.5px] font-medium text-rs-text">{scenario.outcome}</span>
          </div>
        </div>
      </div>

      <figcaption className="border-t border-rs-border px-4 py-2.5 text-[12px] text-rs-muted sm:px-5">
        Illustrative example. Not a live call.
      </figcaption>
    </figure>
  );
}
