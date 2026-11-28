import type { AgentSettings } from "@/client/types.gen";

export type AgentLanguage = NonNullable<AgentSettings["language"]>;

export const AGENT_LANGUAGES: { value: AgentLanguage; label: string }[] = [
    { value: "hi", label: "Hindi" },
    { value: "en", label: "English" },
    { value: "hinglish", label: "Hinglish (Hindi and English mixed)" },
    { value: "mr", label: "Marathi" },
    { value: "ta", label: "Tamil" },
    { value: "te", label: "Telugu" },
    { value: "bn", label: "Bengali" },
    { value: "kn", label: "Kannada" },
];

/** Languages added after Hindi and English: still to be checked by a native speaker. */
const NEW_LANGUAGES: ReadonlySet<AgentLanguage> = new Set(["hinglish", "mr", "ta", "te", "bn", "kn"]);

export const isNewLanguage = (language: AgentLanguage): boolean => NEW_LANGUAGES.has(language);

export const languageLabel = (language: AgentLanguage): string =>
    AGENT_LANGUAGES.find((l) => l.value === language)?.label ?? language;

export const NEW_LANGUAGE_HINT =
    "This language is new. Talk to your agent in the browser with Test my agent before you share your number, and tell us if a sentence sounds wrong.";
