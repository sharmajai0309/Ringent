"use client";

import { ArrowLeft, Bot, Database, Phone, Plug, Plus, X } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { assignResourceApiV1BusinessesBusinessIdResourcesPost, businessConnectionsApiV1BusinessesBusinessIdConnectionsGet, connectAgentResourceApiV1BusinessesBusinessIdAgentsAgentIdConnectPost, unassignedResourcesApiV1BusinessesBusinessIdUnassignedGet } from "@/client/sdk.gen";
import { BusinessHoursCard } from "@/components/business/BusinessHoursCard";
import { NativeSelect } from "@/components/crm/fields";
import { DataTable, SectionCard, State, unwrap, useLoad } from "@/components/crm/kit";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { PageHeader } from "@/components/ui/page-header";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import { templateName } from "@/lib/business";

type Link2 = { status: string; detail?: string | null; provider?: string | null; template?: string | null; mode?: string };
type AgentCard = {
    id: number; name: string; status: string; direction: string;
    numbers: { id: number; address: string; label: string | null; active: boolean }[];
    crm: { native: Link2; external: Link2 | null; disabled_tools: string[] };
    knowledge: { id: number; collection_uuid: string; name: string; documents: number }[];
    other_knowledge_items: number; runs: number; last_activity: string | null;
};
type Connections = {
    business: { id: number; name: string; template_key: string | null };
    crm: { native: Link2; external: Link2 };
    agents: AgentCard[];
    numbers: { id: number; address: string; label: string | null; provider: string | null; active: boolean; inbound_agent: string | null; inbound_agent_id: number | null; caller_id: boolean; status: string }[];
    knowledge: { id: number; name: string; documents: number; agents: string[] }[];
    unassigned: { agents: number; phone_numbers: number; knowledge_collections: number };
};
type Pool = Record<"agent" | "phone_number" | "knowledge_collection", { id: number; name: string }[]>;
const KIND_WORDS = { agent: "AI agent", phone_number: "Phone number", knowledge_collection: "Knowledge collection" } as const;

function AssignDialog({ businessId, onClose, onDone }: { businessId: number; onClose: () => void; onDone: () => void }) {
    const [kind, setKind] = useState<keyof Pool>("agent");
    const [pick, setPick] = useState("");
    const [problem, setProblem] = useState<string | null>(null);
    const { data } = useLoad<Pool>(async () => unwrap(await unassignedResourcesApiV1BusinessesBusinessIdUnassignedGet({ path: { business_id: businessId } }), "Could not load") as Pool, [businessId]);
    const options = data?.[kind] ?? [];
    const save = async () => {
        const r = await assignResourceApiV1BusinessesBusinessIdResourcesPost({ path: { business_id: businessId }, body: { resource_type: kind, resource_id: Number(pick), assign: true } });
        if (r.error) return setProblem(detailFromError(r.error, "Could not move it here"));
        toast.success("Added to this business");
        onDone();
        onClose();
    };
    return (
        <Dialog open onOpenChange={(v) => !v && onClose()}>
            <DialogContent>
                <DialogHeader><DialogTitle>Add to this business</DialogTitle><DialogDescription>Only items that belong to no business yet are listed. Nothing is moved from another business.</DialogDescription></DialogHeader>
                <NativeSelect aria-label="What to add" value={kind} onChange={(e) => { setKind(e.target.value as keyof Pool); setPick(""); setProblem(null); }}>
                    {(Object.keys(KIND_WORDS) as (keyof Pool)[]).map((k) => <option key={k} value={k}>{KIND_WORDS[k]} ({data?.[k]?.length ?? 0})</option>)}
                </NativeSelect>
                <NativeSelect aria-label="Which one" value={pick} onChange={(e) => setPick(e.target.value)}>
                    <option value="">{options.length ? "Choose…" : "Nothing left to add"}</option>
                    {options.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
                </NativeSelect>
                {problem && <p role="alert" className="text-sm text-destructive">{problem}</p>}
                <DialogFooter><Button variant="outline" onClick={onClose}>Cancel</Button><Button disabled={!pick} onClick={() => void save()}>Add</Button></DialogFooter>
            </DialogContent>
        </Dialog>
    );
}

type ConnectKind = "number" | "knowledge";

/** Picks a phone number or a knowledge collection for one agent: this business's own, plus those in no business
 *  yet (they move into this business when connected). Nothing from another business is offered. */
function ConnectDialog({ businessId, agent, kind, data, onClose, onDone }: { businessId: number; agent: AgentCard; kind: ConnectKind; data: Connections; onClose: () => void; onDone: () => void }) {
    const [pick, setPick] = useState("");
    const [problem, setProblem] = useState<string | null>(null);
    const [saving, setSaving] = useState(false);
    const { data: pool } = useLoad<Pool>(async () => unwrap(await unassignedResourcesApiV1BusinessesBusinessIdUnassignedGet({ path: { business_id: businessId } }), "Could not load") as Pool, [businessId]);
    const options = kind === "number"
        ? [
            ...data.numbers.filter((n) => n.inbound_agent_id !== agent.id).map((n) => ({ id: n.id, label: `${n.address}${n.inbound_agent ? ` (now answers ${n.inbound_agent})` : ""}` })),
            ...(pool?.phone_number ?? []).map((n) => ({ id: n.id, label: `${n.name} (not in a business yet)` })),
        ]
        : [
            ...data.knowledge.filter((k) => !agent.knowledge.some((x) => x.id === k.id)).map((k) => ({ id: k.id, label: `${k.name} (${k.documents} documents)` })),
            ...(pool?.knowledge_collection ?? []).map((k) => ({ id: k.id, label: `${k.name} (not in a business yet)` })),
        ];
    const save = async () => {
        setSaving(true);
        setProblem(null);
        const body = kind === "number" ? { action: "number" as const, phone_number_id: Number(pick) } : { action: "knowledge" as const, collection_id: Number(pick) };
        const r = await connectAgentResourceApiV1BusinessesBusinessIdAgentsAgentIdConnectPost({ path: { business_id: businessId, agent_id: agent.id }, body });
        setSaving(false);
        if (r.error) return setProblem(detailFromError(r.error, "Could not connect it"));
        const sync = (r.data as { provider_sync?: { ok: boolean; message?: string | null } | null }).provider_sync;
        if (sync && !sync.ok) toast.warning(`Saved in Ringent, but the phone provider was not updated: ${sync.message ?? "unknown error"}`);
        else toast.success(kind === "number" ? "The number now answers this agent" : "Knowledge attached and the agent published");
        onDone();
        onClose();
    };
    return (
        <Dialog open onOpenChange={(v) => !v && onClose()}>
            <DialogContent>
                <DialogHeader>
                    <DialogTitle>{kind === "number" ? `Phone number for ${agent.name}` : `Knowledge for ${agent.name}`}</DialogTitle>
                    <DialogDescription>{kind === "number" ? "Calls to this number will be answered by this agent. The phone provider is updated too." : "The agent will use these documents to answer. It is published straight away."}</DialogDescription>
                </DialogHeader>
                <NativeSelect aria-label={kind === "number" ? "Phone number" : "Knowledge collection"} value={pick} onChange={(e) => setPick(e.target.value)}>
                    <option value="">{options.length ? "Choose…" : kind === "number" ? "No number available: add one in Telephony" : "No collection available: create one in Knowledge base"}</option>
                    {options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
                </NativeSelect>
                {problem && <p role="alert" className="text-sm text-destructive">{problem}</p>}
                <DialogFooter>
                    <Button variant="outline" onClick={onClose}>Cancel</Button>
                    <Button disabled={!pick || saving} onClick={() => void save()}>{saving ? "Connecting…" : "Connect"}</Button>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    );
}

export default function BusinessConnectionsPage() {
    const { businessId } = useParams<{ businessId: string }>();
    const id = Number(businessId);
    const { can } = usePermissions();
    const [adding, setAdding] = useState(false);
    const [connecting, setConnecting] = useState<{ agent: AgentCard; kind: ConnectKind } | null>(null);
    const { data, error, loading, reload } = useLoad<Connections>(async () => unwrap(await businessConnectionsApiV1BusinessesBusinessIdConnectionsGet({ path: { business_id: id } }), "Could not load this business") as unknown as Connections, [id]);

    const remove = async (type: "agent" | "phone_number", rid: number) => {
        const r = await assignResourceApiV1BusinessesBusinessIdResourcesPost({ path: { business_id: id }, body: { resource_type: type, resource_id: rid, assign: false } });
        if (r.error) return toast.error(detailFromError(r.error, "Could not remove it"));
        toast.success("Removed from this business");
        await reload();
    };

    const connect = async (agent: AgentCard, body: { action: "crm" | "number" | "knowledge"; connect: boolean; phone_number_id?: number; collection_id?: number }, done: string) => {
        const r = await connectAgentResourceApiV1BusinessesBusinessIdAgentsAgentIdConnectPost({ path: { business_id: id, agent_id: agent.id }, body });
        if (r.error) return toast.error(detailFromError(r.error, "Could not change it"));
        toast.success(done);
        await reload();
    };

    if (error) return <div role="alert" className="container mx-auto p-6 text-sm">{error} <Link className="underline" href="/businesses">Back to businesses</Link></div>;
    if (loading && !data) return <div className="container mx-auto space-y-3 p-6" aria-busy><div className="h-10 w-64 animate-pulse rounded bg-muted" /><div className="h-48 animate-pulse rounded-xl bg-muted" /></div>;
    if (!data) return null;
    const un = data.unassigned;
    const canAssign = can("agents.edit", "telephony.manage", "knowledge.manage");

    return (
        <div className="container mx-auto space-y-6 p-4 md:p-6">
            <Link href="/businesses" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="h-4 w-4" /> Businesses</Link>
            <PageHeader
                title={data.business.name}
                description={`${templateName(data.business.template_key)} · how its CRM, agents, phone numbers and knowledge are connected`}
                actions={canAssign ? <Button size="sm" onClick={() => setAdding(true)}><Plus className="h-4 w-4" /> Add agent, number or knowledge</Button> : undefined}
            />
            {(un.agents + un.phone_numbers + un.knowledge_collections) > 0 && (
                <p className="rounded-lg border bg-muted/40 p-3 text-sm">
                    Not yet in any business: {un.agents} agent(s), {un.phone_numbers} phone number(s), {un.knowledge_collections} knowledge collection(s). Use “Add” to bring them here.
                </p>
            )}

            <SectionCard title="CRM">
                <div className="grid gap-4 sm:grid-cols-2">
                    <div className="rounded-lg border p-3">
                        <p className="mb-1 text-sm font-medium">Ringent CRM <State value={data.crm.native.status} /></p>
                        <p className="text-sm text-muted-foreground">{data.crm.native.template ? `${templateName(data.crm.native.template)} template installed.` : data.crm.native.detail}</p>
                        <Button asChild variant="link" className="px-0"><Link href="/crm">Open the CRM</Link></Button>
                    </div>
                    <div className="rounded-lg border p-3">
                        <p className="mb-1 text-sm font-medium">External CRM <State value={data.crm.external.status} /></p>
                        <p className="text-sm text-muted-foreground">{data.crm.external.provider ? `${data.crm.external.provider} (shared by the whole account, ${data.crm.external.mode})${data.crm.external.detail ? ` · ${data.crm.external.detail}` : ""}` : "None connected."}</p>
                        <Button asChild variant="link" className="px-0"><Link href="/integrations"><Plug className="h-3.5 w-3.5" /> Integrations</Link></Button>
                    </div>
                </div>
            </SectionCard>

            <SectionCard title="AI agents" description="Direction comes from the phone numbers that answer the agent and the campaigns that call with it.">
                {data.agents.length === 0 ? <p className="text-sm text-muted-foreground">No agent in this business yet. Create one from AI agents, or add an existing one.</p> : (
                    <div className="grid gap-4 lg:grid-cols-2">
                        {data.agents.map((a) => (
                            <div key={a.id} className="rounded-lg border p-4">
                                <div className="flex items-start justify-between gap-2">
                                    <div><Link href={`/workflow/${a.id}`} className="font-medium hover:underline"><Bot className="mr-1 inline h-4 w-4" />{a.name}</Link><p className="text-xs text-muted-foreground">{a.runs} call(s){a.last_activity ? ` · last ${new Date(a.last_activity).toLocaleDateString("en-IN")}` : ""}</p></div>
                                    <State value={a.direction} />
                                </div>
                                <dl className="mt-3 grid grid-cols-[7rem_1fr] gap-y-1.5 text-sm">
                                    <dt className="text-muted-foreground">Phone numbers</dt>
                                    <dd className="space-y-1">
                                        {a.numbers.length === 0 && <span className="text-muted-foreground">None</span>}
                                        {a.numbers.map((n) => (
                                            <span key={n.id} className="flex items-center gap-1">{n.address}{can("telephony.manage") && <Button size="icon" variant="ghost" className="h-6 w-6" aria-label={`Stop ${n.address} answering this agent`} onClick={() => void connect(a, { action: "number", connect: false, phone_number_id: n.id }, "The number no longer answers this agent")}><X className="h-3.5 w-3.5" /></Button>}</span>
                                        ))}
                                        {can("telephony.manage") && can("agents.edit") && <Button size="sm" variant="outline" className="h-7" onClick={() => setConnecting({ agent: a, kind: "number" })}><Phone className="h-3.5 w-3.5" /> Connect a number</Button>}
                                    </dd>
                                    <dt className="text-muted-foreground">Ringent CRM</dt>
                                    <dd>
                                        <State value={a.crm.native.status} /><span className="block text-xs text-muted-foreground">{a.crm.native.detail}</span>
                                        {can("agents.edit") && (a.crm.native.status === "not_connected"
                                            ? <Button size="sm" variant="outline" className="mt-1 h-7" onClick={() => void connect(a, { action: "crm", connect: true }, "CRM turned on for this agent and published")}><Database className="h-3.5 w-3.5" /> Turn on CRM for this agent</Button>
                                            : <Button size="sm" variant="ghost" className="mt-1 h-7" onClick={() => void connect(a, { action: "crm", connect: false }, "CRM turned off for this agent")}>Turn off CRM</Button>)}
                                    </dd>
                                    <dt className="text-muted-foreground">External CRM</dt><dd>{a.crm.external ? <State value={a.crm.external.status} /> : "Not connected"}</dd>
                                    <dt className="text-muted-foreground">Knowledge</dt>
                                    <dd className="space-y-1">
                                        {a.knowledge.length === 0 && <span className="text-muted-foreground">None</span>}
                                        {a.knowledge.map((k) => (
                                            <span key={k.id} className="flex items-center gap-1">{k.name} ({k.documents}){can("knowledge.manage") && can("agents.edit") && <Button size="icon" variant="ghost" className="h-6 w-6" aria-label={`Detach ${k.name}`} onClick={() => void connect(a, { action: "knowledge", connect: false, collection_id: k.id }, "Knowledge detached")}><X className="h-3.5 w-3.5" /></Button>}</span>
                                        ))}
                                        {a.other_knowledge_items ? <span className="block text-xs text-muted-foreground">{a.other_knowledge_items} document(s) attached in the agent editor</span> : null}
                                        {can("knowledge.manage") && can("agents.edit") && <Button size="sm" variant="outline" className="h-7" onClick={() => setConnecting({ agent: a, kind: "knowledge" })}><Plus className="h-3.5 w-3.5" /> Attach knowledge</Button>}
                                    </dd>
                                    {a.crm.disabled_tools.length > 0 && (<><dt className="text-muted-foreground">Tools off</dt><dd className="text-xs">{a.crm.disabled_tools.join(", ")}</dd></>)}
                                </dl>
                                {can("agents.edit") && <Button size="sm" variant="ghost" className="mt-2" onClick={() => void remove("agent", a.id)}>Remove from this business</Button>}
                            </div>
                        ))}
                    </div>
                )}
            </SectionCard>

            <SectionCard title="Phone numbers" description="Each number answers one agent of this business.">
                <DataTable
                    caption="Phone numbers"
                    columns={[
                        { key: "n", header: "Number", cell: (n) => <div><span className="font-medium">{n.address}</span>{n.label && <span className="block text-xs text-muted-foreground">{n.label}</span>}</div> },
                        { key: "p", header: "Provider", cell: (n) => n.provider ?? "—", hideBelow: "md" },
                        { key: "a", header: "Answers", cell: (n) => n.inbound_agent ?? <span className="text-muted-foreground">No agent yet</span> },
                        { key: "c", header: "Outbound caller ID", cell: (n) => (n.caller_id ? "Yes" : "—"), hideBelow: "lg" },
                        { key: "s", header: "Status", cell: (n) => <State value={n.status} /> },
                        ...(can("telephony.manage") ? [{ key: "x", header: <span className="sr-only">Actions</span>, cell: (n: Connections["numbers"][number]) => <Button size="sm" variant="ghost" onClick={() => void remove("phone_number", n.id)}>Remove</Button> }] : []),
                    ]}
                    rows={data.numbers}
                    rowKey={(n) => n.id}
                    empty={{ icon: Phone, title: "No phone number in this business", description: "Add a number from Telephony, then add it here.", action: <Button asChild variant="outline"><Link href="/telephony-configurations">Open Telephony</Link></Button> }}
                />
                <p className="mt-3 text-xs text-muted-foreground">“Connected” means the number is active and routes to an agent of this business. Ringent does not check it against the provider here; use a test call to confirm.</p>
            </SectionCard>

            <SectionCard title="Knowledge base" description="Only this business's agents may use these collections.">
                <DataTable
                    caption="Knowledge collections"
                    columns={[
                        { key: "n", header: "Collection", cell: (k) => <span className="font-medium">{k.name}</span> },
                        { key: "d", header: "Documents", cell: (k) => k.documents },
                        { key: "a", header: "Used by", cell: (k) => (k.agents.length ? k.agents.join(", ") : <span className="text-muted-foreground">No agent</span>) },
                    ]}
                    rows={data.knowledge}
                    rowKey={(k) => k.id}
                    empty={{ icon: Database, title: "No collection in this business", action: <Button asChild variant="outline"><Link href="/files">Open Knowledge base</Link></Button> }}
                />
            </SectionCard>
            <BusinessHoursCard businessId={id} />
            {connecting && <ConnectDialog businessId={id} agent={connecting.agent} kind={connecting.kind} data={data} onClose={() => setConnecting(null)} onDone={reload} />}
            {adding && <AssignDialog businessId={id} onClose={() => setAdding(false)} onDone={reload} />}
        </div>
    );
}
