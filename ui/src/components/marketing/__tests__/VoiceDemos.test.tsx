import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { VoiceDemos } from "../sections/VoiceDemos";
import { DEMO_VOICES } from "../voice-demos";

let made: { src: string; pause: ReturnType<typeof vi.fn>; onerror?: () => void }[] = [];

beforeEach(() => {
  made = [];
  vi.stubGlobal(
    "Audio",
    class {
      src: string;
      pause = vi.fn();
      onended?: () => void;
      onerror?: () => void;
      constructor(src: string) {
        this.src = src;
        made.push(this);
      }
      play() {
        return Promise.resolve();
      }
    },
  );
});
afterEach(() => vi.unstubAllGlobals());

describe("VoiceDemos", () => {
  it("lists every voice and filters by language", () => {
    render(<VoiceDemos />);
    expect(screen.getAllByRole("listitem")).toHaveLength(DEMO_VOICES.length);
    fireEvent.click(screen.getByRole("button", { name: "Hindi" }));
    expect(screen.getAllByRole("listitem")).toHaveLength(DEMO_VOICES.filter((v) => v.language === "Hindi").length);
  });

  it("plays one clip at a time and pauses on a second click", () => {
    render(<VoiceDemos />);
    fireEvent.click(screen.getByRole("button", { name: /Play Priya/ }));
    expect(made[0].src).toBe("/demo-voices/hi-female-1.mp3");
    fireEvent.click(screen.getByRole("button", { name: /Play Aditya/ }));
    expect(made[0].pause).toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /Pause Aditya/ }));
    expect(screen.getByRole("button", { name: /Play Aditya/ })).toBeTruthy();
  });

  it("shows a calm message when a clip file is missing", () => {
    render(<VoiceDemos />);
    fireEvent.click(screen.getByRole("button", { name: /Play Priya/ }));
    act(() => made[0].onerror?.());
    expect(screen.getAllByText("Sample not added yet.")).toHaveLength(1);
  });
});
