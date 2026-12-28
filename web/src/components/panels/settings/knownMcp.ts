import type { McpInput, McpListing } from "../../../types";

/**
 * Servers that many people use, each published by the company it is for. Where a company has none, by a project that
 * is maintained. Checked by connecting to each address. Figma is missing: it only lets in programs it has approved.
 */
type Known = Pick<McpListing, "id" | "title" | "publisher" | "website"> & Partial<McpListing>;

const input = (name: string): McpInput =>
  ({ name, description: "", required: true, secret: true, default: "", choices: [] });

function listing(known: Known): McpListing {
  return { description: "", transport: "http", url: "", command: "", args: [], env: {}, headers: {}, inputs: [], ...known };
}

export const KNOWN_MCP: McpListing[] = [
  {
    id: "github", title: "GitHub", publisher: "GitHub", website: "https://github.com/github/github-mcp-server",
    url: "https://api.githubcopilot.com/mcp/", headers: { Authorization: "Bearer {{0}}" }, inputs: [input("github_token")],
  },
  {
    id: "context7", title: "Context7", publisher: "Upstash", website: "https://github.com/upstash/context7",
    url: "https://mcp.context7.com/mcp",
  },
  {
    id: "playwright", title: "Playwright", publisher: "Microsoft", website: "https://github.com/microsoft/playwright-mcp",
    transport: "stdio" as const, command: "npx", args: [["-y"], ["@playwright/mcp@latest"]],
  },
  {
    id: "chrome-devtools", title: "Chrome DevTools", publisher: "Google",
    website: "https://github.com/ChromeDevTools/chrome-devtools-mcp",
    transport: "stdio" as const, command: "npx", args: [["-y"], ["chrome-devtools-mcp@latest"]],
  },
  {
    id: "sentry", title: "Sentry", publisher: "Sentry", website: "https://github.com/getsentry/sentry-mcp",
    url: "https://mcp.sentry.dev/mcp",
  },
  {
    id: "notion", title: "Notion", publisher: "Notion", website: "https://github.com/makenotion/notion-mcp-server",
    url: "https://mcp.notion.com/mcp",
  },
  {
    id: "linear", title: "Linear", publisher: "Linear", website: "https://linear.app/docs/mcp",
    url: "https://mcp.linear.app/mcp",
  },
  {
    id: "supabase", title: "Supabase", publisher: "Supabase", website: "https://github.com/supabase-community/supabase-mcp",
    url: "https://mcp.supabase.com/mcp",
  },
  {
    id: "postgres", title: "PostgreSQL", publisher: "Crystal DBA", website: "https://github.com/crystaldba/postgres-mcp",
    transport: "stdio" as const, command: "uvx", args: [["postgres-mcp"], ["--access-mode=restricted"]],
    env: { DATABASE_URI: "{{0}}" }, inputs: [input("postgres_uri")],
  },
  {
    id: "deepwiki", title: "DeepWiki", publisher: "Cognition", website: "https://docs.devin.ai/work-with-devin/deepwiki-mcp",
    url: "https://mcp.deepwiki.com/mcp",
  },
].map(listing);
