import { DEMO_VOICES } from "@/components/marketing/voice-demos";

const CLIP_BY_VOICE = new Map(DEMO_VOICES.map((v) => [v.name.toLowerCase(), v.id]));

/**
 * Sarvam's catalog has no sample audio. Where we recorded one (the homepage demo
 * voices, public/demo-voices), give the picker that clip as the preview.
 */
export function withDemoPreviews<T extends { voice_id: string; preview_url?: string | null }>(
  provider: string,
  voices: T[],
): T[] {
  if (provider.toLowerCase() !== "sarvam") return voices;
  return voices.map((v) => {
    const clip = CLIP_BY_VOICE.get(v.voice_id.toLowerCase());
    return v.preview_url || !clip ? v : { ...v, preview_url: `/demo-voices/${clip}.mp3` };
  });
}
