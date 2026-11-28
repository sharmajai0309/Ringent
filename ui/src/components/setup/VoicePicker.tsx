"use client";

import { Pause, Play } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { DEMO_VOICES } from "@/components/marketing/voice-demos";
import { cn } from "@/lib/utils";

type Gender = "female" | "male";

/** The voice name the backend knows (Sarvam speaker), lower case. */
export const voiceIdOf = (name: string) => name.toLowerCase();

/**
 * Setup step: hear the voices and pick one. The clips are the recorded homepage
 * samples (public/demo-voices), so listening costs no provider call. Leaving it
 * empty keeps the default voice for the agent's gender.
 */
export function VoicePicker({ gender, value, onChange }: { gender: Gender; value: string | null; onChange: (voice: string | null) => void }) {
    const voices = DEMO_VOICES.filter((v) => v.gender.toLowerCase() === gender);
    const audio = useRef<HTMLAudioElement | null>(null);
    const [playing, setPlaying] = useState<string | null>(null);
    const [missing, setMissing] = useState<string | null>(null);

    useEffect(() => {
        const element = audio.current;
        return () => element?.pause();
    }, []);

    // A different gender means a different list: stop whatever is playing.
    useEffect(() => {
        audio.current?.pause();
        setPlaying(null);
    }, [gender]);

    const toggle = (id: string) => {
        if (playing === id) {
            audio.current?.pause();
            setPlaying(null);
            return;
        }
        audio.current?.pause();
        const element = new Audio(`/demo-voices/${id}.mp3`);
        audio.current = element;
        setMissing(null);
        element.onended = () => setPlaying((current) => (current === id ? null : current));
        element.onerror = () => {
            setPlaying(null);
            setMissing(id);
        };
        setPlaying(id);
        void element.play().catch(() => {
            setPlaying(null);
            setMissing(id);
        });
    };

    return (
        <fieldset className="space-y-2">
            <legend className="text-sm font-medium">Pick a voice</legend>
            <p className="text-xs text-muted-foreground">Press play to listen, then choose one. Not sure? Leave it and we use a good default.</p>
            <div role="radiogroup" aria-label="Agent voice" className="grid gap-2 sm:grid-cols-2">
                {voices.map((voice) => {
                    const id = voiceIdOf(voice.name);
                    const selected = value === id;
                    return (
                        <div
                            key={voice.id}
                            className={cn(
                                "flex items-center gap-3 rounded-lg border bg-card p-3 transition-colors",
                                selected ? "border-primary ring-1 ring-primary" : "hover:bg-muted/50",
                            )}
                        >
                            <button
                                type="button"
                                onClick={() => toggle(voice.id)}
                                aria-label={`${playing === voice.id ? "Pause" : "Play"} ${voice.name} sample`}
                                className="flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-full border transition-colors hover:bg-muted"
                            >
                                {playing === voice.id ? <Pause className="size-4" aria-hidden /> : <Play className="size-4" aria-hidden />}
                            </button>
                            <button
                                type="button"
                                role="radio"
                                aria-checked={selected}
                                onClick={() => onChange(selected ? null : id)}
                                className="min-h-11 flex-1 cursor-pointer text-left"
                            >
                                <span className="block text-sm font-medium">{voice.name}</span>
                                <span className="block text-xs text-muted-foreground">
                                    {missing === voice.id ? "Sample not available" : `${voice.language} sample${selected ? " · selected" : ""}`}
                                </span>
                            </button>
                        </div>
                    );
                })}
            </div>
        </fieldset>
    );
}
