import { describe, expect, it } from "vitest";

import { withDemoPreviews } from "./demoVoices";

const voices = [
  { voice_id: "priya", name: "Priya" },
  { voice_id: "anushka", name: "Anushka" },
  { voice_id: "ritu", name: "Ritu", preview_url: "https://x/y.mp3" },
];

describe("withDemoPreviews", () => {
  it("adds our clip to Sarvam voices that have one and no preview", () => {
    const out = withDemoPreviews("sarvam", voices);
    expect(out[0].preview_url).toBe("/demo-voices/hi-female-1.mp3");
    expect(out[1].preview_url).toBeUndefined();
    expect(out[2].preview_url).toBe("https://x/y.mp3");
  });

  it("leaves other providers alone", () => {
    expect(withDemoPreviews("elevenlabs", voices)).toBe(voices);
  });
});
