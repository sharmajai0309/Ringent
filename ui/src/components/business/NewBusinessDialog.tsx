"use client";

import { Dumbbell, Home, LayoutGrid } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useBusiness } from "@/context/BusinessContext";
import { businessHome } from "@/lib/business";
import { cn } from "@/lib/utils";

type Template = "gym" | "real_estate" | null;

const CHOICES: { key: Template; title: string; text: string; icon: typeof Dumbbell }[] = [
    { key: "gym", title: "Gym", text: "Members, plans, memberships, freeze, attendance, trainers, classes, payments.", icon: Dumbbell },
    { key: "real_estate", title: "Real estate", text: "Buyers, sellers, properties, enquiries, site visits, offers, brokers.", icon: Home },
    { key: null, title: "Other business", text: "The shared CRM: contacts, pipeline, tasks and appointments.", icon: LayoutGrid },
];

/** Creates a business inside the account and opens it. Each business has its own CRM,
 * agents, numbers and knowledge. */
export function NewBusinessDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
    const router = useRouter();
    const { create } = useBusiness();
    const [name, setName] = useState("");
    const [template, setTemplate] = useState<Template>("gym");
    const [saving, setSaving] = useState(false);

    const submit = async () => {
        const trimmed = name.trim();
        if (trimmed.length < 2) {
            toast.error("Give the business a name of at least 2 letters");
            return;
        }
        setSaving(true);
        try {
            const made = await create(trimmed, template);
            toast.success(`${made.name} is ready`);
            setName("");
            onOpenChange(false);
            router.push(businessHome(made.template_key));
        } catch (error) {
            toast.error(error instanceof Error ? error.message : "Could not create the business");
        } finally {
            setSaving(false);
        }
    };

    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogContent className="max-w-lg">
                <DialogHeader>
                    <DialogTitle>Add a business</DialogTitle>
                    <DialogDescription>
                        Each business keeps its own customers, agents, phone numbers and knowledge, so they never mix.
                    </DialogDescription>
                </DialogHeader>
                <div className="grid gap-4">
                    <div className="grid gap-1.5">
                        <Label htmlFor="business-name">Business name</Label>
                        <Input
                            id="business-name"
                            value={name}
                            maxLength={120}
                            placeholder="FitZone Gym"
                            onChange={(e) => setName(e.target.value)}
                            onKeyDown={(e) => {
                                if (e.key === "Enter") void submit();
                            }}
                        />
                    </div>
                    <fieldset className="grid gap-2">
                        <legend className="mb-1 text-sm font-medium">What kind of business is it?</legend>
                        {CHOICES.map(({ key, title, text, icon: Icon }) => (
                            <label
                                key={title}
                                className={cn(
                                    "flex cursor-pointer items-start gap-3 rounded-lg border p-3 transition-colors",
                                    template === key ? "border-cta bg-cta/10" : "hover:bg-accent",
                                )}
                            >
                                <input
                                    type="radio"
                                    name="template"
                                    className="mt-1"
                                    checked={template === key}
                                    onChange={() => setTemplate(key)}
                                />
                                <Icon className="mt-0.5 h-5 w-5 shrink-0 text-muted-foreground" aria-hidden />
                                <span>
                                    <span className="block text-sm font-medium">{title}</span>
                                    <span className="block text-xs text-muted-foreground">{text}</span>
                                </span>
                            </label>
                        ))}
                    </fieldset>
                </div>
                <DialogFooter>
                    <Button variant="outline" onClick={() => onOpenChange(false)} disabled={saving}>
                        Cancel
                    </Button>
                    <Button onClick={() => void submit()} disabled={saving}>
                        {saving ? "Creating..." : "Create business"}
                    </Button>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    );
}
