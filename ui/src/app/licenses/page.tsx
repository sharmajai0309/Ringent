import type { Metadata } from "next";
import Link from "next/link";

import { BRAND_NAME } from "@/lib/brand";

export const metadata: Metadata = {
    title: `Open-source licenses · ${BRAND_NAME}`,
};

// BSD 2-Clause requires binary redistributions to reproduce these notices in
// materials provided with the distribution. Keep in sync with /LICENSE and
// pipecat/LICENSE.
const BSD_2_CLAUSE_TERMS = `Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.`;

const NOTICES = [
    {
        name: BRAND_NAME,
        description: `${BRAND_NAME} is built on the open-source Dograh project.`,
        copyrights: [
            "Copyright (c) 2026, Eryon AI (Ringent)",
            "Copyright (c) 2025, Zansat Technologies Private Limited",
        ],
    },
    {
        name: "Pipecat",
        description: "The real-time voice pipeline framework used for calls.",
        copyrights: ["Copyright (c) 2024–2026, Daily"],
    },
];

export default function LicensesPage() {
    return (
        <div className="min-h-screen bg-background">
            <div className="mx-auto max-w-3xl space-y-8 px-4 py-12">
                <div className="space-y-2">
                    <h1 className="text-3xl font-bold">Open-source licenses</h1>
                    <p className="text-sm text-muted-foreground">
                        {BRAND_NAME} includes the open-source software below, each released under the BSD
                        2-Clause License. Other bundled packages carry their own licenses in the source
                        distribution.
                    </p>
                </div>

                {NOTICES.map((notice) => (
                    <section key={notice.name} className="space-y-3 rounded-xl border border-border/60 bg-card p-6">
                        <div>
                            <h2 className="text-lg font-semibold">{notice.name}</h2>
                            <p className="text-sm text-muted-foreground">{notice.description}</p>
                        </div>
                        <pre className="whitespace-pre-wrap text-xs leading-relaxed text-muted-foreground">
                            {`BSD 2-Clause License\n\n${notice.copyrights.join("\n")}\n\n${BSD_2_CLAUSE_TERMS}`}
                        </pre>
                    </section>
                ))}

                <Link href="/" className="text-sm underline">
                    Back to {BRAND_NAME}
                </Link>
            </div>
        </div>
    );
}
