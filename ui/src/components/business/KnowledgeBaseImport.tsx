"use client";

import { AlertTriangle, Info, Loader2, Upload } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import {
    checkFactConflictsApiV1KnowledgeBaseCheckConflictsPost,
    listDocumentsApiV1KnowledgeBaseDocumentsGet,
    prepareKnowledgeTextApiV1KnowledgeBasePrepareTextPost,
} from "@/client/sdk.gen";
import type { DocumentResponseSchema, FactCheckRequest, FactConflict, PreparedTextResponse } from "@/client/types.gen";
import { DetailsCount, MAX_DETAILS } from "@/components/business/DetailsCount";
import { DocumentSelector } from "@/components/flow/DocumentSelector";
import { Button } from "@/components/ui/button";
import { detailFromError } from "@/lib/apiError";

export const KNOWLEDGE_FILE_TYPES = [".pdf", ".docx", ".txt", ".md", ".json", ".csv", ".pptx", ".xlsx", ".html"];
const MAX_FILE_BYTES = 5 * 1024 * 1024;
// Below this there is no room for a useful file (the server's lower limit).
const MIN_ROOM = 1000;

const fmt = (n: number) => n.toLocaleString("en-IN");

export function KnowledgeLimitNotice() {
    return (
        <p className="flex gap-2 rounded-md border bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
            <Info className="mt-0.5 h-3.5 w-3.5 flex-shrink-0" aria-hidden />
            <span>
                A knowledge base can be up to {fmt(MAX_DETAILS)} characters. If your file is longer, we shorten it
                for you. You can then read and edit the text before you save it.
            </span>
        </p>
    );
}

/** Reads the file on the server (shortened when over ``maxChars``). Nothing is saved. */
export async function prepareKnowledgeFile(file: File, maxChars: number = MAX_DETAILS): Promise<PreparedTextResponse> {
    if (file.size > MAX_FILE_BYTES) throw new Error("The file must be under 5MB.");
    const res = await prepareKnowledgeTextApiV1KnowledgeBasePrepareTextPost({
        body: { file, max_chars: maxChars },
    });
    if (res.error || !res.data) throw new Error(detailFromError(res.error, "Couldn't read this file."));
    return res.data;
}

/** The owner's last look at the text: edit it, then save. Over the limit it cannot be saved. */
export function KnowledgeTextEditor({
    prepared,
    used = 0,
    saving = false,
    onSave,
    onCancel,
}: {
    prepared: PreparedTextResponse;
    /** Characters already taken by text this one will be added to. */
    used?: number;
    saving?: boolean;
    onSave: (text: string) => void;
    onCancel: () => void;
}) {
    const [text, setText] = useState(prepared.text);
    const total = used + text.length;
    const lost = prepared.lost_numbers ?? [];
    return (
        <div className="space-y-2 rounded-md border p-3">
            {prepared.condensed && (
                <p role="status" className="text-sm">
                    We shortened your file from {fmt(prepared.original_chars)} to {fmt(prepared.text.length)} characters.
                    Please read it before you save.
                </p>
            )}
            {prepared.note && (
                <p role="alert" className="text-sm text-amber-600 dark:text-amber-400">{prepared.note}</p>
            )}
            {lost.length > 0 && (
                <p role="alert" className="text-sm text-amber-600 dark:text-amber-400">
                    These numbers from your file are not in the short version: {lost.join(", ")}. Add them back if the
                    agent needs them.
                </p>
            )}
            <textarea
                aria-label="Knowledge base text"
                value={text}
                onChange={(e) => setText(e.target.value)}
                rows={14}
                className="w-full rounded-md border bg-transparent px-3 py-2 font-mono text-xs"
            />
            <DetailsCount length={total} />
            <div className="flex justify-end gap-2">
                <Button type="button" variant="outline" size="sm" onClick={onCancel} disabled={saving}>
                    Cancel
                </Button>
                <Button
                    type="button"
                    size="sm"
                    onClick={() => onSave(text.trim())}
                    disabled={saving || !text.trim() || total > MAX_DETAILS}
                >
                    {saving && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                    Save
                </Button>
            </div>
        </div>
    );
}

/** Upload a file into the "what the agent may tell callers" box. */
export function KnowledgeBaseImport({ current, onChange }: { current: string; onChange: (text: string) => void }) {
    const input = useRef<HTMLInputElement>(null);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [prepared, setPrepared] = useState<PreparedTextResponse | null>(null);
    const existing = current.trim();
    // A file is added after what is already written, so it gets the room that is left.
    const used = existing ? existing.length + 2 : 0;
    const room = MAX_DETAILS - used;

    const choose = async (file: File | undefined) => {
        if (input.current) input.current.value = "";
        if (!file) return;
        setBusy(true);
        setError(null);
        try {
            setPrepared(await prepareKnowledgeFile(file, room));
        } catch (e) {
            setError(e instanceof Error ? e.message : "Couldn't read this file.");
        } finally {
            setBusy(false);
        }
    };

    return (
        <div className="space-y-2">
            <KnowledgeLimitNotice />
            {prepared ? (
                <KnowledgeTextEditor
                    prepared={prepared}
                    used={used}
                    onCancel={() => setPrepared(null)}
                    onSave={(text) => {
                        onChange(existing ? `${existing}\n\n${text}` : text);
                        setPrepared(null);
                    }}
                />
            ) : (
                <div className="flex flex-wrap items-center gap-2">
                    <input
                        ref={input}
                        type="file"
                        aria-label="Knowledge base file"
                        accept={KNOWLEDGE_FILE_TYPES.join(",")}
                        className="hidden"
                        onChange={(e) => void choose(e.target.files?.[0])}
                    />
                    <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={busy || room < MIN_ROOM}
                        onClick={() => input.current?.click()}
                    >
                        {busy ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Upload className="mr-2 h-4 w-4" />}
                        {busy ? "Reading your file..." : "Upload a file"}
                    </Button>
                    <span className="text-xs text-muted-foreground">PDF, Word, text and more, up to 5MB</span>
                </div>
            )}
            {room < MIN_ROOM && !prepared && (
                <p className="text-xs text-muted-foreground">The box is almost full. Remove some text to add a file.</p>
            )}
            {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        </div>
    );
}

/** Saved knowledge-base documents the agent may look things up in during a call. */
export function AgentDocuments({ value, onChange }: { value: string[]; onChange: (uuids: string[]) => void }) {
    const [documents, setDocuments] = useState<DocumentResponseSchema[]>([]);
    useEffect(() => {
        void listDocumentsApiV1KnowledgeBaseDocumentsGet({ query: { limit: 100 } }).then((res) => {
            if (res.data) setDocuments(res.data.documents);
        });
    }, []);
    return (
        <DocumentSelector
            value={value}
            onChange={onChange}
            documents={documents}
            label="Saved knowledge base documents"
            description="The agent can look things up in these during a call."
        />
    );
}

/**
 * Before saving, asks whether what the agent will be told disagrees with itself.
 * Only the owner knows which value is true, and their answer is what the agent
 * follows: general rules about which source to trust did not change what it said.
 * A check that cannot run never stops a save. The same text is not checked twice.
 */
export function useFactCheck() {
    const [conflicts, setConflicts] = useState<FactConflict[]>([]);
    const [checking, setChecking] = useState(false);
    const settled = useRef<string | null>(null);
    const pending = useRef<{ key: string; proceed: (confirmed: string[]) => void } | null>(null);

    const checkThen = async (input: FactCheckRequest, proceed: (confirmed: string[]) => void) => {
        const key = JSON.stringify(input);
        const hasText = input.details?.trim() || input.faqs?.length || input.document_uuids?.length || input.workflow_id;
        if (key === settled.current || !hasText) {
            setConflicts([]);
            proceed([]);
            return;
        }
        setChecking(true);
        try {
            const res = await checkFactConflictsApiV1KnowledgeBaseCheckConflictsPost({ body: input });
            const found = res.data?.conflicts ?? [];
            if (found.length > 0) {
                pending.current = { key, proceed };
                setConflicts(found);
                return;
            }
            if (res.data?.checked) settled.current = key;
        } catch {
            // Not checked: saving goes on.
        } finally {
            setChecking(false);
        }
        setConflicts([]);
        proceed([]);
    };

    const answer = (confirmed: string[]) => {
        const next = pending.current;
        setConflicts([]);
        if (next) {
            // With the answers added the text differs, so it stays settled only until it changes.
            settled.current = next.key;
            next.proceed(confirmed);
        }
    };

    return { checkThen, checking, conflicts, answer };
}

const HOURS_FORM = "Opening hours form";

// "Business details: 11 AM" is the source and then the value.
const valueOf = (side: string) => side.slice(side.indexOf(":") + 1).trim();

export function FactConflicts({ conflicts, onAnswer }: { conflicts: FactConflict[]; onAnswer: (confirmed: string[]) => void }) {
    const [choices, setChoices] = useState<Record<number, "first" | "second" | "both">>({});
    const [notes, setNotes] = useState<Record<number, string>>({});
    if (conflicts.length === 0) return null;
    // Bookings follow the hours form, so an answer against it would make the agent say one
    // time and book by another. The form has to change instead.
    const formMustChange = (c: FactConflict, i: number) => {
        const choice = choices[i];
        if (choice !== "first" && choice !== "second") return false;
        const other = choice === "first" ? c.second : c.first;
        return other.startsWith(HOURS_FORM);
    };
    const answered = (c: FactConflict, i: number) =>
        choices[i] === "both" ? (notes[i] ?? "").trim().length >= 3 : Boolean(choices[i]) && !formMustChange(c, i);
    const allAnswered = conflicts.every(answered);
    const confirmed = () =>
        conflicts.map((c, i) => {
            const choice = choices[i];
            if (choice === "both") {
                return `${c.topic}: both are right. ${valueOf(c.first)} and ${valueOf(c.second)}. ${(notes[i] ?? "").trim()}`;
            }
            return `${c.topic}: ${valueOf(c[choice])}`;
        });
    return (
        <div role="alert" className="space-y-3 rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
            <p className="flex items-center gap-2 font-medium">
                <AlertTriangle className="h-4 w-4 flex-shrink-0 text-amber-600" aria-hidden />
                Some details disagree. Which is true?
            </p>
            {conflicts.map((c, i) => (
                <fieldset key={`${c.topic}-${c.first}`} className="space-y-1">
                    <legend className="font-medium">{c.topic}</legend>
                    {(["first", "second", "both"] as const).map((choice) => (
                        <label key={choice} className="flex min-h-11 items-center gap-2">
                            <input
                                type="radio"
                                name={`conflict-${i}`}
                                checked={choices[i] === choice}
                                onChange={() => setChoices({ ...choices, [i]: choice })}
                            />
                            <span>{choice === "both" ? "Both are right" : c[choice]}</span>
                        </label>
                    ))}
                    {choices[i] === "both" && (
                        <input
                            aria-label={`When does each one apply: ${c.topic}`}
                            value={notes[i] ?? ""}
                            maxLength={150}
                            onChange={(e) => setNotes({ ...notes, [i]: e.target.value })}
                            placeholder="When does each one apply? For example: ₹2,000 for students, ₹2,500 for others"
                            className="w-full rounded-md border bg-transparent px-3 py-2 text-sm"
                        />
                    )}
                    {formMustChange(c, i) && (
                        <p className="text-sm text-amber-600 dark:text-amber-400">
                            Bookings follow the opening hours form. Change the form to this time, then press the button again.
                        </p>
                    )}
                </fieldset>
            ))}
            <p className="text-xs text-muted-foreground">
                The agent will tell callers what you choose here. You can also fix the text yourself and press the button again.
            </p>
            <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={!allAnswered}
                onClick={() => {
                    const answers = confirmed();
                    setChoices({});
                    setNotes({});
                    onAnswer(answers);
                }}
            >
                Use my answers
            </Button>
        </div>
    );
}

/** The owner's earlier answers. If the business changes, an old answer must be removable. */
export function ConfirmedFacts({ facts, onChange }: { facts: string[]; onChange: (facts: string[]) => void }) {
    if (facts.length === 0) return null;
    return (
        <div className="space-y-1 rounded-md border p-3 text-sm">
            <p className="font-medium">You confirmed these</p>
            <p className="text-xs text-muted-foreground">The agent follows these over anything else written here.</p>
            <ul>
                {facts.map((fact) => (
                    <li key={fact} className="flex items-center justify-between gap-2">
                        <span>{fact}</span>
                        <Button type="button" variant="ghost" size="sm" aria-label={`Remove ${fact}`} onClick={() => onChange(facts.filter((f) => f !== fact))}>
                            Remove
                        </Button>
                    </li>
                ))}
            </ul>
        </div>
    );
}
