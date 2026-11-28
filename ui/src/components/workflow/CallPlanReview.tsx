"use client";

import { ArrowDown, ArrowUp, Loader2, Plus, Trash2 } from "lucide-react";
import { useState } from "react";

import type { CallPlan, CallPlanTopic } from "@/client/types.gen";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { AGENT_LANGUAGES, type AgentLanguage } from "@/lib/agentLanguages";

const MAX_TOPICS = 10;

const PLAYBOOK_LABELS: Record<string, string> = {
    discover: "Understand needs",
    recommend: "Recommend",
    compare: "Compare",
    offers: "Offers",
    payments: "Payment and EMI",
    pricing: "Price and stock",
    exchange: "Exchange",
    support: "Warranty and support",
    booking: "Booking",
    callback: "Callback",
    handoff: "Hand off to a person",
    product_info: "Product information",
    info: "About the business",
    custom: "Custom",
};

interface Props {
    plan: CallPlan;
    source: "ai" | "headings";
    creating: boolean;
    error: string | null;
    onChange: (plan: CallPlan) => void;
    onBack: () => void;
    onCreate: () => void;
}

export function CallPlanReview({ plan, source, creating, error, onChange, onBack, onCreate }: Props) {
    const topics = plan.topics ?? [];
    const [open, setOpen] = useState<number | null>(null);
    const enabled = topics.filter((t) => t.enabled !== false);

    const setTopics = (next: CallPlanTopic[]) => onChange({ ...plan, topics: next });
    const update = (index: number, patch: Partial<CallPlanTopic>) =>
        setTopics(topics.map((t, i) => (i === index ? { ...t, ...patch } : t)));
    const move = (index: number, delta: number) => {
        const target = index + delta;
        if (target < 0 || target >= topics.length) return;
        const next = [...topics];
        [next[index], next[target]] = [next[target], next[index]];
        setTopics(next);
        setOpen(open === index ? target : open);
    };
    const remove = (index: number) => {
        setTopics(topics.filter((_, i) => i !== index));
        setOpen(null);
    };
    const addTopic = () => {
        setTopics([
            ...topics,
            { playbook: "custom", title: "New topic", purpose: "Answer questions about this topic.", facts: "", enabled: true },
        ]);
        setOpen(topics.length);
    };

    const titles = enabled.map((t) => (t.title ?? "").trim().toLowerCase());
    const duplicate = new Set(titles).size !== titles.length;
    const blank = enabled.some((t) => !(t.title ?? "").trim());
    const tooMany = enabled.length > MAX_TOPICS;
    const canCreate = !creating && enabled.length > 0 && !duplicate && !blank && !tooMany;

    return (
        <div className="space-y-6">
            <Card>
                <CardHeader>
                    <CardTitle>Your call plan</CardTitle>
                    <CardDescription>
                        {source === "ai"
                            ? "An AI grouped your description into the topics below. Your own text is copied into each topic unchanged. Check it, change anything, then create the agent."
                            : "These topics come from the headings in your description. Your own text is copied into each topic unchanged. Check it, change anything, then create the agent."}
                    </CardDescription>
                </CardHeader>
                <CardContent className="space-y-4">
                    {(plan.warnings ?? []).length > 0 && (
                        <ul className="list-disc space-y-1 rounded-md border border-amber-500/40 bg-amber-500/10 px-6 py-3 text-sm">
                            {(plan.warnings ?? []).map((w) => (
                                <li key={w}>{w}</li>
                            ))}
                        </ul>
                    )}
                    <div className="grid gap-4 sm:grid-cols-2">
                        <div className="space-y-2">
                            <Label htmlFor="plan-business">Business name</Label>
                            <Input
                                id="plan-business"
                                value={plan.business_name}
                                onChange={(e) => onChange({ ...plan, business_name: e.target.value })}
                            />
                        </div>
                        <div className="space-y-2">
                            <Label htmlFor="plan-role">What the agent is</Label>
                            <Input
                                id="plan-role"
                                value={plan.role ?? ""}
                                onChange={(e) => onChange({ ...plan, role: e.target.value })}
                            />
                        </div>
                        <div className="space-y-2">
                            <Label htmlFor="plan-name">Agent name</Label>
                            <Input
                                id="plan-name"
                                value={plan.agent_name ?? ""}
                                onChange={(e) => onChange({ ...plan, agent_name: e.target.value })}
                            />
                        </div>
                        <div className="space-y-2">
                            <Label htmlFor="plan-language">Language</Label>
                            <Select
                                value={plan.language ?? "hi"}
                                onValueChange={(v) => onChange({ ...plan, language: v as AgentLanguage })}
                            >
                                <SelectTrigger id="plan-language" className="w-full">
                                    <SelectValue />
                                </SelectTrigger>
                                <SelectContent>
                                    {AGENT_LANGUAGES.map((l) => (
                                        <SelectItem key={l.value} value={l.value}>{l.label}</SelectItem>
                                    ))}
                                </SelectContent>
                            </Select>
                        </div>
                        <div className="space-y-2">
                            <Label htmlFor="plan-gender">Agent sounds like</Label>
                            <Select
                                value={plan.agent_gender ?? "female"}
                                onValueChange={(v) => onChange({ ...plan, agent_gender: v as "female" | "male" })}
                            >
                                <SelectTrigger id="plan-gender" className="w-full">
                                    <SelectValue />
                                </SelectTrigger>
                                <SelectContent>
                                    <SelectItem value="female">A woman</SelectItem>
                                    <SelectItem value="male">A man</SelectItem>
                                </SelectContent>
                            </Select>
                        </div>
                        <div className="flex items-center justify-between gap-4 rounded-md border px-4 py-3">
                            <div>
                                <p className="text-sm font-medium">Ask the caller&apos;s name</p>
                                <p className="text-xs text-muted-foreground">Right after the greeting.</p>
                            </div>
                            <Switch
                                checked={plan.collect_name !== false}
                                onCheckedChange={(v) => onChange({ ...plan, collect_name: v })}
                            />
                        </div>
                    </div>
                </CardContent>
            </Card>

            <Card>
                <CardHeader>
                    <CardTitle>
                        Topics ({enabled.length})
                    </CardTitle>
                    <CardDescription>
                        The agent first finds out what the caller needs, then moves to the matching topic. A caller can jump from one topic to another.
                    </CardDescription>
                </CardHeader>
                <CardContent className="space-y-3">
                    {topics.map((topic, index) => (
                        <div key={index} className="rounded-md border">
                            <div className="flex items-center gap-3 px-4 py-3">
                                <Switch
                                    checked={topic.enabled !== false}
                                    onCheckedChange={(v) => update(index, { enabled: v })}
                                    aria-label={`Use ${topic.title}`}
                                />
                                <button
                                    type="button"
                                    className="min-w-0 flex-1 text-left"
                                    onClick={() => setOpen(open === index ? null : index)}
                                >
                                    <span className="block truncate font-medium">{topic.title || "Untitled topic"}</span>
                                    <span className="text-xs text-muted-foreground">
                                        {(topic.facts ?? "").length.toLocaleString()} characters of your text
                                    </span>
                                </button>
                                <Badge variant="outline">{PLAYBOOK_LABELS[topic.playbook ?? "custom"] ?? "Custom"}</Badge>
                                <Button type="button" size="icon" variant="ghost" onClick={() => move(index, -1)} disabled={index === 0}>
                                    <ArrowUp className="h-4 w-4" />
                                    <span className="sr-only">Move up</span>
                                </Button>
                                <Button
                                    type="button"
                                    size="icon"
                                    variant="ghost"
                                    onClick={() => move(index, 1)}
                                    disabled={index === topics.length - 1}
                                >
                                    <ArrowDown className="h-4 w-4" />
                                    <span className="sr-only">Move down</span>
                                </Button>
                                <Button type="button" size="icon" variant="ghost" onClick={() => remove(index)}>
                                    <Trash2 className="h-4 w-4" />
                                    <span className="sr-only">Remove topic</span>
                                </Button>
                            </div>
                            {open === index && (
                                <div className="space-y-3 border-t px-4 py-4">
                                    <div className="space-y-2">
                                        <Label htmlFor={`topic-title-${index}`}>Topic name</Label>
                                        <Input
                                            id={`topic-title-${index}`}
                                            value={topic.title ?? ""}
                                            onChange={(e) => update(index, { title: e.target.value })}
                                        />
                                    </div>
                                    {topic.playbook === "custom" && (
                                        <div className="space-y-2">
                                            <Label htmlFor={`topic-purpose-${index}`}>What the agent does here</Label>
                                            <Input
                                                id={`topic-purpose-${index}`}
                                                value={topic.purpose ?? ""}
                                                onChange={(e) => update(index, { purpose: e.target.value })}
                                            />
                                        </div>
                                    )}
                                    <div className="space-y-2">
                                        <Label htmlFor={`topic-facts-${index}`}>What the agent may say about this topic</Label>
                                        <Textarea
                                            id={`topic-facts-${index}`}
                                            className="min-h-[160px] font-mono text-xs"
                                            value={topic.facts ?? ""}
                                            maxLength={6000}
                                            onChange={(e) => update(index, { facts: e.target.value })}
                                        />
                                        <p className="text-xs text-muted-foreground">
                                            The agent uses only this text. If a caller asks for something that is not here, it says the team will confirm.
                                        </p>
                                    </div>
                                </div>
                            )}
                        </div>
                    ))}
                    <Button type="button" variant="outline" onClick={addTopic} disabled={topics.length >= MAX_TOPICS + 2}>
                        <Plus className="mr-2 h-4 w-4" />
                        Add a topic
                    </Button>
                    {duplicate && <p className="text-sm text-destructive">Two topics have the same name.</p>}
                    {blank && <p className="text-sm text-destructive">Every topic needs a name.</p>}
                    {tooMany && <p className="text-sm text-destructive">Use at most {MAX_TOPICS} topics; merge related ones.</p>}
                </CardContent>
            </Card>

            <Card>
                <CardHeader>
                    <CardTitle>Your rules for every call</CardTitle>
                    <CardDescription>Tone, privacy and anything the agent must always follow.</CardDescription>
                </CardHeader>
                <CardContent>
                    <Textarea
                        className="min-h-[140px] font-mono text-xs"
                        value={plan.general_rules ?? ""}
                        maxLength={4000}
                        onChange={(e) => onChange({ ...plan, general_rules: e.target.value })}
                    />
                </CardContent>
            </Card>

            {error && <p className="text-sm text-destructive">{error}</p>}
            <div className="flex gap-3">
                <Button type="button" variant="outline" onClick={onBack} disabled={creating}>
                    Back
                </Button>
                <Button type="button" className="flex-1" onClick={onCreate} disabled={!canCreate}>
                    {creating && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                    Create agent
                </Button>
            </div>
        </div>
    );
}
