import type { AgentStepEntry } from "../hooks/useChat";
import { WebCitationSchema } from "../schemas/chat-schema";

export type ActivityKind = "tool" | "file" | "search" | "app" | "reply";

export interface ActivityChip {
  id: string;
  label: string;
  kind: ActivityKind;
  href?: string;
}

interface ToolActivity {
  kind: ActivityKind;
  label: string;
  complete: string;
  chips: (entry: AgentStepEntry) => ActivityChip[];
}

function field(value: unknown, key: string): unknown {
  return typeof value === "object" && value !== null ? (value as Record<string, unknown>)[key] : undefined;
}

function chip(kind: ActivityKind, label: unknown, id = label): ActivityChip[] {
  return typeof label === "string" && label.trim()
    ? [{ kind, label, id: typeof id === "string" ? id : label }]
    : [];
}

function fileChips(values: unknown) {
  if (!Array.isArray(values)) return [];
  const files = values.flatMap((file: unknown) => chip(
    "file", field(file, "filename"), field(file, "file_id") ?? field(file, "id"),
  ));
  return [...new Map(files.map((file) => [file.id, file])).values()];
}

function fileChip(file: unknown) {
  return chip("file", field(file, "filename"), field(file, "id"));
}

function tool(label: string, complete: string, name: string): ToolActivity {
  return { kind: "tool", label, complete, chips: () => chip("tool", name) };
}

const tools: Partial<Record<string, ToolActivity>> = {
  web_search: {
    kind: "search", label: "Searching the web", complete: "Searched the web",
    chips: (entry) => {
      const results = field(entry.result?.data, "results");
      if (!Array.isArray(results)) return [];
      return results.flatMap((value: unknown) => {
        const source = WebCitationSchema.safeParse(value);
        return source.success ? [{
          id: source.data.id, label: source.data.title, kind: "search", href: source.data.url,
        }] : [];
      });
    },
  },
  search_chat_files: {
    kind: "search", label: "Searching chat files", complete: "Searched chat files",
    chips: (entry) => fileChips(field(entry.result?.data, "passages")),
  },
  list_chat_files: {
    kind: "file", label: "Listing chat files", complete: "Listed chat files",
    chips: (entry) => fileChips(field(entry.result?.data, "files")),
  },
  inspect_chat_file: {
    kind: "file", label: "Inspecting a file", complete: "Inspected a file",
    chips: (entry) => fileChip(field(entry.result?.data, "file")),
  },
  create_chat_file: {
    kind: "file", label: "Creating a file", complete: "Created a file",
    chips: (entry) => fileChip(entry.result?.data),
  },
  get_stock_price: {
    kind: "app", label: "Checking market price", complete: "Checked market price",
    chips: (entry) => [
      ...chip("app", "Yahoo Finance"),
      ...chip("tool", field(entry.result?.data, "ticker") ?? entry.arguments?.ticker),
    ],
  },
  get_portfolio: tool("Reading portfolio", "Read portfolio", "Portfolio"),
  get_portfolio_summary: tool("Analyzing portfolio", "Analyzed portfolio", "Portfolio"),
  calculate: tool("Calculating", "Ran calculation", "Calculator"),
  report_gap: tool("Checking data availability", "Recorded a data gap", "Data availability"),
};

export function describeTool(entry: AgentStepEntry) {
  const name = entry.tool?.replaceAll("_", " ") || "Tool";
  const activity = (entry.tool && Object.hasOwn(tools, entry.tool) ? tools[entry.tool] : undefined)
    ?? tool("Running a tool", "Finished tool call", name);

  return {
    kind: activity.kind,
    label: entry.status === "done" ? activity.complete : activity.label,
    chips: activity.chips(entry),
    query: entry.tool === "web_search" && typeof entry.arguments?.query === "string"
      ? entry.arguments.query : undefined,
  };
}
