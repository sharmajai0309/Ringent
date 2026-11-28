"use client";

import { Info, Loader2, Sparkles } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import type {
    ModelConfigurationMetricPrice,
    ModelConfigurationPricingResponse,
    OrganizationAiModelConfigurationV2,
} from "@/client/types.gen";
import {
    type ProviderSchema,
    type ServiceConfigurationDefaults,
    ServiceConfigurationForm,
    type ServiceSegment,
} from "@/components/ServiceConfigurationForm";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { LANGUAGE_DISPLAY_NAMES } from "@/constants/languages";
import { formatRoundingPolicy } from "@/lib/billingDisplay";
import { BRAND_NAME } from "@/lib/brand";

type ModelMode = "managed" | "realtime" | "byok";

export interface ManagedModelChoices {
    llm_model: string;
    voice: string;
    language: string;
    speed: number;
    /** Voice variation; null/undefined keeps the provider's default. */
    temperature?: number | null;
}

export interface ManagedModelOptions {
    available: boolean;
    knowledge_base_available: boolean;
    llm_models: string[];
    voices: string[];
    languages: string[];
    defaults: ManagedModelChoices;
}

export interface ModelConfigurationDefaultsV2 {
    managed?: ManagedModelOptions;
    byok: {
        pipeline: ServiceConfigurationDefaults;
        realtime: {
            realtime: Record<string, ProviderSchema>;
            llm: Record<string, ProviderSchema>;
            embeddings: Record<string, ProviderSchema>;
            default_providers: ServiceConfigurationDefaults["default_providers"];
        };
    };
}

interface AIModelConfigurationV2EditorProps {
    defaults: ModelConfigurationDefaultsV2;
    configuration?: OrganizationAiModelConfigurationV2 | Record<string, unknown> | null;
    effectiveConfiguration?: Record<string, unknown> | null;
    pricing?: ModelConfigurationPricingResponse | null;
    onSave: (configuration: OrganizationAiModelConfigurationV2) => Promise<void>;
    submitLabel?: string;
}

function asRecord(value: unknown): Record<string, unknown> | null {
    return value && typeof value === "object" && !Array.isArray(value)
        ? value as Record<string, unknown>
        : null;
}

function byokDefaults(defaults: ModelConfigurationDefaultsV2): ServiceConfigurationDefaults {
    return {
        llm: defaults.byok.pipeline.llm,
        tts: defaults.byok.pipeline.tts,
        stt: defaults.byok.pipeline.stt,
        embeddings: defaults.byok.pipeline.embeddings,
        realtime: defaults.byok.realtime.realtime,
        default_providers: defaults.byok.pipeline.default_providers,
    };
}

function byokConfigToLegacyShape(config: Record<string, unknown> | null): Record<string, unknown> | null {
    if (!config || config.mode !== "byok") return null;
    const byok = asRecord(config.byok);
    if (!byok) return null;

    if (byok.mode === "realtime") {
        const realtime = asRecord(byok.realtime);
        return {
            is_realtime: true,
            realtime: realtime?.realtime,
            llm: realtime?.llm,
            embeddings: realtime?.embeddings,
        };
    }

    const pipeline = asRecord(byok.pipeline);
    return {
        is_realtime: false,
        llm: pipeline?.llm,
        tts: pipeline?.tts,
        stt: pipeline?.stt,
        embeddings: pipeline?.embeddings,
    };
}

function effectiveConfigToLegacyShape(config: Record<string, unknown> | null): Record<string, unknown> | null {
    // A managed effective configuration has no usable keys to pre-fill BYOK with.
    if (!config || config.is_managed) return null;
    return {
        is_realtime: Boolean(config.is_realtime),
        llm: config.llm,
        tts: config.tts,
        stt: config.stt,
        realtime: config.realtime,
        embeddings: config.embeddings,
    };
}

function emptyByokInitialConfig(isRealtime: boolean): Record<string, unknown> {
    return {
        is_realtime: isRealtime,
    };
}

// The v2 editor surfaces realtime ("Speech to Speech") and pipeline (BYOK) as
// separate tabs, so each tab gets its own initial config. A tab is pre-filled
// only when the saved (or effective) configuration matches that tab's mode;
// otherwise it starts empty so the other tab's data does not leak across.
function getByokInitialConfig(
    configuration: Record<string, unknown> | null,
    effectiveConfiguration: Record<string, unknown> | null,
    wantRealtime: boolean,
): Record<string, unknown> {
    const matchesTab = (config: Record<string, unknown> | null) =>
        config ? Boolean(config.is_realtime) === wantRealtime : false;

    const byokConfiguration = byokConfigToLegacyShape(configuration);
    if (byokConfiguration) {
        return matchesTab(byokConfiguration) ? byokConfiguration : emptyByokInitialConfig(wantRealtime);
    }

    const effective = effectiveConfigToLegacyShape(effectiveConfiguration);
    return matchesTab(effective) ? (effective as Record<string, unknown>) : emptyByokInitialConfig(wantRealtime);
}

function preferredMode(
    configuration: Record<string, unknown> | null,
    effectiveConfiguration: Record<string, unknown> | null,
): ModelMode {
    if (configuration?.mode === "managed") return "managed";
    if (!configuration && effectiveConfiguration?.is_managed) return "managed";
    if (configuration?.mode === "byok") {
        return asRecord(configuration.byok)?.mode === "realtime" ? "realtime" : "byok";
    }
    return Boolean(effectiveConfiguration?.is_realtime) ? "realtime" : "byok";
}

function hasRequiredApiKey(
    service: ServiceSegment,
    serviceConfiguration: Record<string, unknown>,
    defaults: ServiceConfigurationDefaults,
): boolean {
    const provider = serviceConfiguration.provider as string | undefined;
    if (!provider) return false;
    const providerSchema = service === "realtime"
        ? defaults.realtime?.[provider]
        : defaults[service as "llm" | "tts" | "stt" | "embeddings"]?.[provider];
    const requiresApiKey = providerSchema?.required?.includes("api_key") ?? false;
    if (!requiresApiKey) return true;

    const apiKey = serviceConfiguration.api_key;
    if (Array.isArray(apiKey)) {
        return apiKey.some((key) => typeof key === "string" && key.trim().length > 0);
    }
    return typeof apiKey === "string" && apiKey.trim().length > 0;
}

function requireByokService(
    config: Record<string, unknown>,
    service: ServiceSegment,
    defaults: ServiceConfigurationDefaults,
): Record<string, unknown> {
    const serviceConfiguration = asRecord(config[service]);
    if (
        !serviceConfiguration
        || !serviceConfiguration.provider
        || !hasRequiredApiKey(service, serviceConfiguration, defaults)
    ) {
        throw new Error(`${service} configuration is required`);
    }
    return serviceConfiguration;
}

function optionalByokService(config: Record<string, unknown>, service: ServiceSegment): Record<string, unknown> | undefined {
    const serviceConfiguration = asRecord(config[service]);
    if (!serviceConfiguration?.provider) return undefined;
    return serviceConfiguration;
}

function ThirdPartyProviderNotice() {
    return (
        <div className="mt-4 flex gap-3 rounded-md border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm text-amber-900 dark:text-amber-200">
            <Info className="mt-0.5 h-4 w-4 shrink-0" />
            <div>
                <p className="font-medium">Third-party provider data notice</p>
                <p className="mt-1 leading-6">
                    {BRAND_NAME} sends data required by the selected model service. This may include prompts,
                    transcripts, audio, generated text, tool data, and request metadata depending on the
                    provider and service type. Review the provider&apos;s data and retention policies before
                    using sensitive data.
                </p>
            </div>
        </div>
    );
}

function formatPricePerMinute(price: ModelConfigurationMetricPrice): string {
    return new Intl.NumberFormat("en-US", {
        style: "currency",
        currency: price.currency,
        minimumFractionDigits: 2,
        maximumFractionDigits: 4,
    }).format(price.price_per_minute);
}

function MetricPrice({
    label,
    price,
}: {
    label: string;
    price: ModelConfigurationMetricPrice;
}) {
    return (
        <div className="space-y-0.5">
            <p className="text-muted-foreground">
                {label}: <span className="font-medium text-foreground">{formatPricePerMinute(price)}/{price.unit}</span>
            </p>
            <p className="text-xs text-muted-foreground">
                {formatRoundingPolicy(price.rounding_policy)}
            </p>
        </div>
    );
}

function PricingSummary({
    pricing,
    thirdPartyModels,
}: {
    pricing?: ModelConfigurationPricingResponse | null;
    thirdPartyModels?: boolean;
}) {
    const platformPrice = pricing?.platform_usage;
    if (!platformPrice) return null;

    return (
        <Card className="mb-4 border-primary/20 bg-primary/[0.03]">
            <CardContent className="space-y-2 pt-5 text-sm">
                <p className="font-medium">Usage pricing</p>
                {platformPrice && (
                    <MetricPrice label="Platform usage" price={platformPrice} />
                )}
                {thirdPartyModels && (
                    <p className="text-muted-foreground">
                        Your selected model provider may charge separately for its usage.
                    </p>
                )}
            </CardContent>
        </Card>
    );
}

function SliderField({
    id,
    label,
    hint,
    value,
    min,
    max,
    step,
    valueLabel,
    onChange,
    onReset,
}: {
    id: string;
    label: string;
    hint: string;
    value: number;
    min: number;
    max: number;
    step: number;
    valueLabel: string;
    onChange: (value: number) => void;
    onReset?: () => void;
}) {
    return (
        <div className="space-y-2">
            <div className="flex items-center justify-between gap-2">
                <Label htmlFor={id}>{label}</Label>
                <span className="flex items-center gap-2 text-sm tabular-nums text-muted-foreground">
                    {valueLabel}
                    {onReset && (
                        <button
                            type="button"
                            className="text-xs underline underline-offset-2 hover:text-foreground"
                            onClick={onReset}
                        >
                            Reset
                        </button>
                    )}
                </span>
            </div>
            <input
                id={id}
                type="range"
                min={min}
                max={max}
                step={step}
                value={value}
                onChange={(event) => onChange(Number(event.target.value))}
                className="w-full accent-primary"
            />
            <p className="text-xs text-muted-foreground">{hint}</p>
        </div>
    );
}

// Where the expressiveness slider rests while no value is set (the provider default applies).
const DEFAULT_TEMPERATURE_SLIDER = 0.6;

function managedChoices(
    configuration: Record<string, unknown> | null,
    options: ManagedModelOptions,
): ManagedModelChoices {
    const saved = configuration?.mode === "managed" ? asRecord(configuration.managed) : null;
    return { ...options.defaults, ...(saved as Partial<ManagedModelChoices> | null) };
}

function capitalize(value: string): string {
    return value.charAt(0).toUpperCase() + value.slice(1);
}

function ChoiceSelect({
    id,
    label,
    value,
    options,
    display,
    onChange,
}: {
    id: string;
    label: string;
    value: string;
    options: string[];
    display?: (value: string) => string;
    onChange: (value: string) => void;
}) {
    const values = options.includes(value) ? options : [value, ...options];
    return (
        <div className="space-y-2">
            <Label htmlFor={id}>{label}</Label>
            <Select value={value} onValueChange={onChange}>
                <SelectTrigger id={id} className="w-full">
                    <SelectValue />
                </SelectTrigger>
                <SelectContent>
                    {values.map((option) => (
                        <SelectItem key={option} value={option}>
                            {display ? display(option) : option}
                        </SelectItem>
                    ))}
                </SelectContent>
            </Select>
        </div>
    );
}

function ManagedModelsPanel({
    options,
    initialChoices,
    pricing,
    submitLabel,
    onSave,
}: {
    options: ManagedModelOptions;
    initialChoices: ManagedModelChoices;
    pricing?: ModelConfigurationPricingResponse | null;
    submitLabel: string;
    onSave: (choices: ManagedModelChoices) => Promise<void>;
}) {
    const [choices, setChoices] = useState<ManagedModelChoices>(initialChoices);
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => setChoices(initialChoices), [initialChoices]);

    const update = (patch: Partial<ManagedModelChoices>) =>
        setChoices((current) => ({ ...current, ...patch }));

    const save = async () => {
        setSaving(true);
        setError(null);
        try {
            await onSave(choices);
        } catch (err) {
            setError(err instanceof Error ? err.message : "Failed to save model configuration");
        } finally {
            setSaving(false);
        }
    };

    const managedPrice = pricing?.managed_usage;

    return (
        <div className="space-y-4">
            <p className="text-sm text-muted-foreground">
                Start calling right away: {BRAND_NAME} provides the AI model, transcription and voice, so you
                don&apos;t need any provider accounts or API keys. Pick how your agent sounds.
            </p>
            {managedPrice && (
                <Card className="border-primary/20 bg-primary/[0.03]">
                    <CardContent className="space-y-2 pt-5 text-sm">
                        <p className="font-medium">Usage pricing</p>
                        <MetricPrice label="All-inclusive" price={managedPrice} />
                        <p className="text-muted-foreground">
                            Covers the AI model, transcription and voice. No separate provider bills.
                        </p>
                    </CardContent>
                </Card>
            )}
            {!options.available && (
                <div className="rounded-md border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm text-amber-900 dark:text-amber-200">
                    Managed models are not available on this server right now. Calls will fail until the
                    administrator sets them up, or until you switch to your own API keys.
                </div>
            )}
            <Card>
                <CardContent className="grid gap-4 pt-6 sm:grid-cols-2">
                    <ChoiceSelect
                        id="managed-voice"
                        label="Voice"
                        value={choices.voice}
                        options={options.voices}
                        display={capitalize}
                        onChange={(voice) => update({ voice })}
                    />
                    <ChoiceSelect
                        id="managed-language"
                        label="Language"
                        value={choices.language}
                        options={options.languages}
                        display={(code) => LANGUAGE_DISPLAY_NAMES[code] ?? code}
                        onChange={(language) => update({ language })}
                    />
                    <ChoiceSelect
                        id="managed-llm"
                        label="AI model"
                        value={choices.llm_model}
                        options={options.llm_models}
                        onChange={(llm_model) => update({ llm_model })}
                    />
                    <SliderField
                        id="managed-speed"
                        label="Speaking speed"
                        hint="Below 1.0 is slower and calmer, above is faster. 0.9 to 1.0 usually sounds most natural."
                        value={choices.speed}
                        min={0.5}
                        max={2}
                        step={0.05}
                        valueLabel={`${choices.speed.toFixed(2)}×`}
                        onChange={(speed) => update({ speed })}
                    />
                    <SliderField
                        id="managed-temperature"
                        label="Voice expressiveness"
                        hint="Lower is steadier and more even, higher is more varied and lively. Reset uses the voice's own default."
                        value={choices.temperature ?? DEFAULT_TEMPERATURE_SLIDER}
                        min={0.1}
                        max={1}
                        step={0.05}
                        valueLabel={
                            choices.temperature == null ? "Default" : choices.temperature.toFixed(2)
                        }
                        onChange={(temperature) => update({ temperature })}
                        onReset={
                            choices.temperature == null
                                ? undefined
                                : () => update({ temperature: null })
                        }
                    />
                    <p className="text-xs text-muted-foreground sm:col-span-2">
                        Callers are understood in whichever language they speak.
                        {!options.knowledge_base_available
                            && " Knowledge base search needs an embeddings model, which requires your own API key."}
                    </p>
                </CardContent>
            </Card>
            {error && (
                <div className="rounded-md border border-destructive/40 bg-destructive/10 px-4 py-3 text-sm text-destructive">
                    {error}
                </div>
            )}
            <Button className="w-full" onClick={save} disabled={saving}>
                {saving && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                {submitLabel}
            </Button>
        </div>
    );
}

export function AIModelConfigurationV2Editor({
    defaults,
    configuration,
    effectiveConfiguration,
    pricing,
    onSave,
    submitLabel = "Save Configuration",
}: AIModelConfigurationV2EditorProps) {
    const defaultsForByok = useMemo(() => byokDefaults(defaults), [defaults]);
    const [mode, setMode] = useState<ModelMode>("byok");
    const [realtimeInitialConfig, setRealtimeInitialConfig] = useState<Record<string, unknown> | null>(null);
    const [pipelineInitialConfig, setPipelineInitialConfig] = useState<Record<string, unknown> | null>(null);
    const [error, setError] = useState<string | null>(null);

    const managedOptions = defaults.managed;
    // Offer managed models when the server has them, and keep the tab for an
    // organization already on them so it can still see its settings.
    const showManaged = Boolean(
        managedOptions
        && (managedOptions.available || asRecord(configuration)?.mode === "managed"),
    );
    const initialManagedChoices = useMemo(
        () => (managedOptions ? managedChoices(asRecord(configuration), managedOptions) : null),
        [configuration, managedOptions],
    );

    useEffect(() => {
        const rawConfiguration = asRecord(configuration);
        const rawEffectiveConfiguration = asRecord(effectiveConfiguration);
        const nextMode = preferredMode(rawConfiguration, rawEffectiveConfiguration);
        setMode(nextMode === "managed" && !showManaged ? "byok" : nextMode);
        setRealtimeInitialConfig(getByokInitialConfig(rawConfiguration, rawEffectiveConfiguration, true));
        setPipelineInitialConfig(getByokInitialConfig(rawConfiguration, rawEffectiveConfiguration, false));
    }, [configuration, defaults, effectiveConfiguration, showManaged]);

    const saveManagedConfiguration = async (choices: ManagedModelChoices) => {
        await onSave({ version: 2, mode: "managed", managed: choices });
    };

    const saveByokConfiguration = async (config: Record<string, unknown>) => {
        setError(null);
        const isRealtime = Boolean(config.is_realtime);
        const llm = requireByokService(config, "llm", defaultsForByok);
        const embeddings = optionalByokService(config, "embeddings");
        const body: OrganizationAiModelConfigurationV2 = {
            version: 2,
            mode: "byok",
            byok: isRealtime
                ? {
                    mode: "realtime",
                    realtime: {
                        realtime: requireByokService(config, "realtime", defaultsForByok) as never,
                        llm: llm as never,
                        ...(embeddings ? { embeddings: embeddings as never } : {}),
                    },
                }
                : {
                    mode: "pipeline",
                    pipeline: {
                        llm: llm as never,
                        tts: requireByokService(config, "tts", defaultsForByok) as never,
                        stt: requireByokService(config, "stt", defaultsForByok) as never,
                        ...(embeddings ? { embeddings: embeddings as never } : {}),
                    },
                },
        };

        await onSave(body);
    };

    return (
        <div className="space-y-6">
            {error && (
                <div className="rounded-md border border-destructive/40 bg-destructive/10 px-4 py-3 text-sm text-destructive">
                    {error}
                </div>
            )}

            <Tabs value={mode} onValueChange={(value) => setMode(value as ModelMode)} className="space-y-6">
                <TabsList className={`grid w-full ${showManaged ? "grid-cols-3" : "grid-cols-2"}`}>
                    {showManaged && (
                        <TabsTrigger value="managed" className="gap-1.5">
                            <Sparkles className="h-3.5 w-3.5" />
                            {BRAND_NAME} Managed
                        </TabsTrigger>
                    )}
                    <TabsTrigger value="byok">Voice Pipeline</TabsTrigger>
                    <TabsTrigger value="realtime">Speech to Speech</TabsTrigger>
                </TabsList>

                {showManaged && managedOptions && initialManagedChoices && (
                    <TabsContent value="managed" className="mt-0">
                        <ManagedModelsPanel
                            options={managedOptions}
                            initialChoices={initialManagedChoices}
                            pricing={pricing}
                            submitLabel={submitLabel}
                            onSave={saveManagedConfiguration}
                        />
                    </TabsContent>
                )}

                <TabsContent value="realtime" className="mt-0">
                    <p className="mb-4 text-sm text-muted-foreground">
                        A single speech-to-speech model handles the conversation in realtime (no separate transcriber or voice). An LLM is still required for variable extraction and QA.
                    </p>
                    <PricingSummary pricing={pricing} thirdPartyModels />
                    <ServiceConfigurationForm
                        key={`realtime-${JSON.stringify(realtimeInitialConfig)}`}
                        mode="global"
                        forceRealtime
                        configurationDefaults={defaultsForByok}
                        initialConfig={realtimeInitialConfig}
                        submitLabel={submitLabel}
                        onSave={saveByokConfiguration}
                    />
                    <ThirdPartyProviderNotice />
                </TabsContent>

                <TabsContent value="byok" className="mt-0">
                    <p className="mb-4 text-sm text-muted-foreground">
                        Configure separate transcriber, LLM, and voice providers using your own API keys. An embeddings model can also be configured for knowledge retrieval.
                    </p>
                    <PricingSummary pricing={pricing} thirdPartyModels />
                    <ServiceConfigurationForm
                        key={`byok-${JSON.stringify(pipelineInitialConfig)}`}
                        mode="global"
                        forceRealtime={false}
                        configurationDefaults={defaultsForByok}
                        initialConfig={pipelineInitialConfig}
                        submitLabel={submitLabel}
                        onSave={saveByokConfiguration}
                    />
                    <ThirdPartyProviderNotice />
                </TabsContent>
            </Tabs>
        </div>
    );
}
