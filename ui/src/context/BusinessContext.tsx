'use client';

import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useState } from 'react';

import { createBusinessApiV1BusinessesPost, listBusinessesApiV1BusinessesGet, updateBusinessApiV1BusinessesBusinessIdPatch } from '@/client/sdk.gen';
import { detailFromError } from '@/lib/apiError';
import { useAuth } from '@/lib/auth';
import { type Business, setActiveBusinessId, storedBusinessId } from '@/lib/business';
import { resetCrmMetaCache } from '@/lib/crm';

interface BusinessContextType {
    businesses: Business[];
    current: Business | null;
    /** False until the list has loaded, so business pages don't fetch with no business chosen. */
    ready: boolean;
    error: string | null;
    select: (id: number) => void;
    reload: () => Promise<void>;
    create: (name: string, templateKey: 'gym' | 'real_estate' | null) => Promise<Business>;
    update: (id: number, changes: { name?: string; status?: 'active' | 'archived' }) => Promise<void>;
}

const BusinessContext = createContext<BusinessContextType | null>(null);

export function BusinessProvider({ children }: { children: ReactNode }) {
    const { isAuthenticated, loading: authLoading } = useAuth();
    const [businesses, setBusinesses] = useState<Business[]>([]);
    const [currentId, setCurrentId] = useState<number | null>(null);
    const [ready, setReady] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const choose = useCallback((list: Business[], preferred: number | null) => {
        const next = list.find((b) => b.id === preferred) ?? list[0] ?? null;
        setActiveBusinessId(next?.id ?? null);
        setCurrentId(next?.id ?? null);
    }, []);

    const reload = useCallback(async () => {
        const response = await listBusinessesApiV1BusinessesGet();
        if (response.error || !response.data) {
            setError(detailFromError(response.error, 'Could not load your businesses'));
            setReady(true);
            return;
        }
        setError(null);
        const list = response.data as Business[];
        setBusinesses(list);
        choose(list, storedBusinessId() ?? currentId);
        setReady(true);
    }, [choose, currentId]);

    useEffect(() => {
        if (authLoading || !isAuthenticated) return;
        void reload();
        // Only the first load: later reloads are explicit.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [authLoading, isAuthenticated]);

    const select = useCallback(
        (id: number) => {
            if (id === currentId) return;
            setActiveBusinessId(id);
            resetCrmMetaCache();
            setCurrentId(id);
        },
        [currentId],
    );

    const create = useCallback(
        async (name: string, templateKey: 'gym' | 'real_estate' | null) => {
            const response = await createBusinessApiV1BusinessesPost({ body: { name, template_key: templateKey } });
            if (response.error || !response.data) {
                throw new Error(detailFromError(response.error, 'Could not create the business'));
            }
            const made = response.data as Business;
            setBusinesses((list) => [...list, made]);
            setActiveBusinessId(made.id);
            resetCrmMetaCache();
            setCurrentId(made.id);
            return made;
        },
        [],
    );

    const update = useCallback(
        async (id: number, changes: { name?: string; status?: 'active' | 'archived' }) => {
            const response = await updateBusinessApiV1BusinessesBusinessIdPatch({ path: { business_id: id }, body: changes });
            if (response.error || !response.data) {
                throw new Error(detailFromError(response.error, 'Could not save the change'));
            }
            await reload();
        },
        [reload],
    );

    const value = useMemo<BusinessContextType>(
        () => ({
            businesses,
            current: businesses.find((b) => b.id === currentId) ?? null,
            ready,
            error,
            select,
            reload,
            create,
            update,
        }),
        [businesses, currentId, ready, error, select, reload, create, update],
    );

    return <BusinessContext.Provider value={value}>{children}</BusinessContext.Provider>;
}

export function useBusiness() {
    const context = useContext(BusinessContext);
    if (!context) throw new Error('useBusiness must be used within a BusinessProvider');
    return context;
}
