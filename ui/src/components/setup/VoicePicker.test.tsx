import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { VoicePicker } from "./VoicePicker";

const play = vi.fn(() => Promise.resolve());
const pause = vi.fn();
const urls: string[] = [];

beforeEach(() => {
    play.mockClear();
    pause.mockClear();
    urls.length = 0;
    vi.stubGlobal(
        "Audio",
        class {
            onended: (() => void) | null = null;
            onerror: (() => void) | null = null;
            constructor(url: string) {
                urls.push(url);
            }
            play = play;
            pause = pause;
        },
    );
});

describe("VoicePicker", () => {
    it("lists only the voices that fit the chosen gender", () => {
        const { rerender } = render(<VoicePicker gender="male" value={null} onChange={() => {}} />);
        expect(screen.getByRole("radio", { name: /Amit/ })).toBeTruthy();
        expect(screen.queryByRole("radio", { name: /Priya/ })).toBeNull();
        rerender(<VoicePicker gender="female" value={null} onChange={() => {}} />);
        expect(screen.getByRole("radio", { name: /Priya/ })).toBeTruthy();
        expect(screen.queryByRole("radio", { name: /Amit/ })).toBeNull();
    });

    it("picking a voice reports its lower-case name, and picking it again clears it", () => {
        const onChange = vi.fn();
        const { rerender } = render(<VoicePicker gender="male" value={null} onChange={onChange} />);
        fireEvent.click(screen.getByRole("radio", { name: /Amit/ }));
        expect(onChange).toHaveBeenLastCalledWith("amit");
        rerender(<VoicePicker gender="male" value="amit" onChange={onChange} />);
        expect(screen.getByRole("radio", { name: /Amit/ }).getAttribute("aria-checked")).toBe("true");
        fireEvent.click(screen.getByRole("radio", { name: /Amit/ }));
        expect(onChange).toHaveBeenLastCalledWith(null);
    });

    it("play starts that sample and a second press pauses it; playing does not pick the voice", () => {
        const onChange = vi.fn();
        render(<VoicePicker gender="male" value={null} onChange={onChange} />);
        fireEvent.click(screen.getByRole("button", { name: "Play Amit sample" }));
        expect(urls).toEqual(["/demo-voices/hinglish-male-2.mp3"]);
        expect(play).toHaveBeenCalledTimes(1);
        fireEvent.click(screen.getByRole("button", { name: "Pause Amit sample" }));
        expect(pause).toHaveBeenCalled();
        expect(onChange).not.toHaveBeenCalled();
    });
});
