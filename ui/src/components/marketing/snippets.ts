import type { CodeLanguage } from "./CodeBlock";

// Code samples shown on the marketing pages. Each is taken from, or is a direct
// restatement of, something that exists in the repository:
//   python / typescript  -> sdk/python/README.md, sdk/typescript/README.md
//   rest                 -> POST /api/v1/telephony/initiate-call in
//                           docs/api-reference/openapi.json (X-API-Key header)
//   mcp                  -> docs/integrations/mcp.mdx
// Keep them in sync with those sources; do not invent endpoints or signatures.

export interface Snippet {
  id: string;
  label: string;
  language: CodeLanguage;
  caption: string;
  code: string;
}

export const DEVELOPER_SNIPPETS: Snippet[] = [
  {
    id: "python",
    label: "Python SDK",
    language: "python",
    caption: "Build a workflow in Python",
    code: `from ringent_sdk import RingentClient, Workflow

with RingentClient(base_url="https://app.ringent.in", api_key="YOUR_API_KEY") as client:
    wf = Workflow(client=client, name="loan_qualification")

    start = wf.add(
        type="startCall",
        name="greeting",
        prompt="You are Sarah from Acme Loans. Greet the caller warmly.",
        greeting_type="text",
        greeting="Hi {{first_name}}, this is Sarah.",
    )
    qualify = wf.add(
        type="agentNode",
        name="qualify",
        prompt="Ask about loan amount and timeline.",
    )
    done = wf.add(type="endCall", name="done", prompt="Thank the caller.")

    wf.edge(start, qualify, label="interested", condition="Caller expressed interest.")
    wf.edge(qualify, done, label="done", condition="Qualification complete.")

    client.save_workflow(workflow_id=123, workflow=wf)`,
  },
  {
    id: "typescript",
    label: "TypeScript SDK",
    language: "typescript",
    caption: "Build a workflow in TypeScript",
    code: `import { RingentClient, Workflow } from "@ringent/sdk";

const client = new RingentClient({
  baseUrl: "https://app.ringent.in",
  apiKey: process.env.RINGENT_API_KEY,
});

const wf = new Workflow({ client, name: "loan_qualification" });

const start = await wf.add({
  type: "startCall",
  name: "greeting",
  prompt: "You are Sarah from Acme Loans. Greet the caller warmly.",
  greeting_type: "text",
  greeting: "Hi {{first_name}}, this is Sarah.",
});
const qualify = await wf.add({
  type: "agentNode",
  name: "qualify",
  prompt: "Ask about loan amount and timeline.",
});
const done = await wf.add({ type: "endCall", name: "done", prompt: "Thank them." });

wf.edge(start, qualify, { label: "interested", condition: "Caller expressed interest." });
wf.edge(qualify, done, { label: "done", condition: "Qualification complete." });

await client.saveWorkflow(123, wf);`,
  },
  {
    id: "rest",
    label: "REST API",
    language: "bash",
    caption: "Place a test call from an agent",
    code: `curl -X POST https://app.ringent.in/api/v1/telephony/initiate-call \\
  -H "X-API-Key: $RINGENT_API_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{"workflow_id": 123, "phone_number": "+14155551234"}'`,
  },
  {
    id: "mcp",
    label: "MCP server",
    language: "bash",
    caption: "Connect Claude Code to your workspace",
    code: `claude mcp add --transport http ringent https://app.ringent.in/api/v1/mcp/ \\
  --header "X-API-Key: YOUR_API_KEY"

claude mcp list`,
  },
];
