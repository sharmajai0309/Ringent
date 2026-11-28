"use client";

import { Fragment, useState } from "react";

import { cn } from "@/lib/utils";

import { MonoLabel } from "./primitives";

// One made-up description, cut into the pieces that each topic is built from.
// Selecting a topic highlights the exact words it was built from, because that
// is what Plan My Agent does: facts are copied from the owner's own text.
const TOPICS = [
  { id: "availability", title: "Product availability" },
  { id: "offers", title: "Offers and payments" },
  { id: "exchange", title: "Exchange" },
  { id: "hours", title: "Store hours and location" },
  { id: "callback", title: "Callback request" },
] as const;

type TopicId = (typeof TOPICS)[number]["id"];

const DESCRIPTION: { topic: TopicId; text: string }[] = [
  { topic: "availability", text: "We sell iPhones and Samsung phones. Current stock and prices are in our price sheet. " },
  { topic: "offers", text: "Selected bank cards get an instant discount. EMI is available on selected cards. " },
  { topic: "exchange", text: "Customers can exchange an old phone; the final value is decided after inspection in the store. " },
  { topic: "hours", text: "We are open 10 am to 9 pm, every day, near the main market. " },
  { topic: "callback", text: "If you cannot answer a question, take the caller's name and number and say the team will call back." },
];

export function PlanDemo() {
  const [active, setActive] = useState<TopicId>("offers");
  const activeTitle = TOPICS.find((topic) => topic.id === active)?.title;

  return (
    <div className="grid gap-5 lg:grid-cols-[1.15fr_1fr]">
      <div className="rounded-2xl border border-rs-border bg-rs-surface p-5 sm:p-6">
        <MonoLabel>Example business description</MonoLabel>
        <p className="mt-4 text-[15.5px] leading-[1.85] text-rs-text-2">
          {DESCRIPTION.map((part) => (
            <Fragment key={part.topic}>
              <span
                className={cn(
                  "rounded-sm px-0.5 transition-colors duration-150",
                  part.topic === active ? "bg-rs-accent/20 text-rs-text" : "",
                )}
              >
                {part.text}
              </span>
            </Fragment>
          ))}
        </p>
        <p className="mt-5 border-t border-rs-border pt-4 text-[13px] leading-relaxed text-rs-muted">
          Written for this page as an example. Plan My Agent works from your own description, up to 30,000
          characters.
        </p>
      </div>

      <div className="rounded-2xl border border-rs-border bg-rs-surface p-5 sm:p-6">
        <MonoLabel>Topics in the draft call flow</MonoLabel>
        <ul className="mt-4 space-y-2">
          {TOPICS.map((topic) => {
            const selected = topic.id === active;
            return (
              <li key={topic.id}>
                <button
                  type="button"
                  aria-pressed={selected}
                  onClick={() => setActive(topic.id)}
                  className={cn(
                    "flex min-h-11 w-full items-center justify-between gap-3 rounded-lg border px-4 text-left text-[14.5px] transition-colors",
                    selected
                      ? "border-rs-accent/50 bg-rs-accent/10 font-medium text-rs-text"
                      : "border-rs-border-strong bg-rs-elevated text-rs-text-2 hover:text-rs-text",
                  )}
                >
                  {topic.title}
                  <span
                    className={cn(
                      "font-mono text-[12px] uppercase tracking-[0.1em]",
                      // muted text on the amber-tinted selected row is only ~4.1:1
                      selected ? "text-rs-text-2" : "text-rs-muted",
                    )}
                  >
                    On
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
        <p className="mt-5 text-[13.5px] leading-relaxed text-rs-text-2" role="status" aria-live="polite">
          <span className="font-medium text-rs-text">{activeTitle}</span> is built from the highlighted words in your
          description. You can rename it, edit its facts or switch it off before the agent goes live.
        </p>
      </div>
    </div>
  );
}
