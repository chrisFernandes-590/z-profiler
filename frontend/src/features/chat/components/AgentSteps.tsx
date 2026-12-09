import { useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Loader2,
  Wrench,
} from "lucide-react";
import type { AgentStepEntry } from "../hooks/useChat";

interface AgentStepsProps {
  stepsLog: AgentStepEntry[];
  isStreaming: boolean;
  isError: boolean;
  debugMode: boolean;
}

const THINKING_WORDS = [
  "Fathoming",
  "Mulling",
  "Pondering",
  "Ruminating",
  "Deliberating",
  "Synthesizing",
  "Weighing",
];

const DONE_WORDS = [
  "Fathomed",
  "Mulled",
  "Pondered",
  "Ruminated",
  "Deliberated",
  "Synthesized",
  "Weighed",
];

const TOOL_LABELS: Record<string, string> = {
  get_portfolio: "Reading portfolio",
  get_portfolio_summary: "Analyzing portfolio",
  get_stock_price: "Checking market price",
  calculate: "Running numbers",
  report_gap: "Noting missing data",
};

function formatToolArgs(args?: Record<string, unknown>): string {
  if (!args || Object.keys(args).length === 0) return "";
  try {
    return JSON.stringify(args);
  } catch {
    return "";
  }
}

function getFriendlyToolLabel(tool?: string): string {
  if (!tool) return "Working";
  return TOOL_LABELS[tool] ?? tool.replaceAll("_", " ");
}

function getDebugSummaryLabel(
  stepsLog: AgentStepEntry[],
  isStreaming: boolean,
  isError: boolean,
): string {
  const stepEntries = stepsLog.filter((entry) => entry.kind === "step");
  const toolEntries = stepsLog.filter((entry) => entry.kind === "tool");

  if (isStreaming) {
    const latestRunning = [...stepsLog]
      .reverse()
      .find((entry) => entry.status === "running");
    if (latestRunning?.kind === "tool" && latestRunning.tool) {
      return `Calling ${latestRunning.tool}...`;
    }
    if (latestRunning) {
      return latestRunning.label;
    }
    return "Thinking...";
  }

  const stepCount = stepEntries.length || 1;
  const toolCount = toolEntries.length;
  const stepWord = stepCount === 1 ? "step" : "steps";
  const toolWord = toolCount === 1 ? "tool" : "tools";

  if (isError) {
    return `Stopped after ${stepCount} ${stepWord}`;
  }
  if (toolCount === 0) {
    return `${stepCount} ${stepWord}`;
  }
  return `${stepCount} ${stepWord} · Used ${toolCount} ${toolWord}`;
}

function getClaudeSummaryLabel(
  stepsLog: AgentStepEntry[],
  isStreaming: boolean,
  isError: boolean,
  tick: number,
): string {
  if (isStreaming) {
    const stepCount = stepsLog.filter((e) => e.kind === "step").length;
    const idx = (tick + stepCount) % THINKING_WORDS.length;
    return `${THINKING_WORDS[idx]}...`;
  }

  if (isError) {
    return "Interrupted";
  }

  const idx = stepsLog.length % DONE_WORDS.length;
  return DONE_WORDS[idx];
}

export function AgentSteps({
  stepsLog,
  isStreaming,
  isError,
  debugMode,
}: AgentStepsProps) {
  const [manualExpanded, setManualExpanded] = useState<boolean | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    if (!isStreaming || debugMode) return;
    const timer = window.setInterval(() => {
      setTick((prev) => prev + 1);
    }, 2200);
    return () => window.clearInterval(timer);
  }, [isStreaming, debugMode]);

  const isExpanded = manualExpanded ?? (isStreaming || isError);

  if (!isStreaming && stepsLog.length === 0) {
    return null;
  }

  const summary = debugMode
    ? getDebugSummaryLabel(stepsLog, isStreaming, isError)
    : getClaudeSummaryLabel(stepsLog, isStreaming, isError, tick);

  return (
    <div className="overflow-hidden rounded-panel border border-edge bg-step-card">
      <button
        type="button"
        onClick={() => setManualExpanded(!isExpanded)}
        className="flex w-full cursor-pointer items-center justify-between gap-3 px-3.5 py-2.5 text-left text-xs font-medium text-ink-secondary transition-colors hover:bg-surface-subtle"
      >
        <span className="flex items-center gap-2">
          {isStreaming ? (
            <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-accent" />
          ) : isError ? (
            <AlertCircle className="h-3.5 w-3.5 shrink-0 text-danger" />
          ) : (
            <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-success" />
          )}
          <span className="truncate">{summary}</span>
        </span>
        {isExpanded ? (
          <ChevronDown className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
        ) : (
          <ChevronRight className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
        )}
      </button>

      {isExpanded && (
        <div className="border-t border-edge px-3.5 py-2.5">
          {stepsLog.length === 0 ? (
            <div className="flex items-center gap-2 text-xs text-ink-muted">
              <span className="h-step-dot w-step-dot rounded-full bg-accent animate-pulse" />
              <span>
                {debugMode
                  ? "Starting agent loop..."
                  : `${THINKING_WORDS[0]}...`}
              </span>
            </div>
          ) : (
            <ol className="space-y-2 border-l border-edge pl-3">
              {stepsLog.map((entry) => {
                if (entry.kind === "step") {
                  const wordIdx = Math.max(entry.step - 1, 0);
                  const stepLabel = debugMode
                    ? entry.label
                    : entry.status === "running"
                      ? `${THINKING_WORDS[wordIdx % THINKING_WORDS.length]}...`
                      : DONE_WORDS[wordIdx % DONE_WORDS.length];

                  return (
                    <li
                      key={entry.id}
                      className="flex items-center gap-2 text-xs text-ink-secondary"
                    >
                      <span
                        className={`h-step-dot w-step-dot shrink-0 rounded-full ${
                          entry.status === "running"
                            ? "bg-accent animate-pulse"
                            : entry.status === "error"
                              ? "bg-danger"
                              : "bg-ink-muted"
                        }`}
                      />
                      <span className="font-medium text-ink">{stepLabel}</span>
                    </li>
                  );
                }

                const formattedArgs = formatToolArgs(entry.arguments);
                const resultOk = entry.result?.ok;

                if (!debugMode) {
                  return (
                    <li
                      key={entry.id}
                      className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs"
                    >
                      <Wrench className="h-3 w-3 shrink-0 text-ink-muted" />
                      <span className="text-ink-secondary">
                        {getFriendlyToolLabel(entry.tool)}
                      </span>
                      {entry.status === "running" && (
                        <Loader2 className="h-3 w-3 animate-spin text-accent" />
                      )}
                      {entry.result && !resultOk && (
                        <span className="rounded-badge bg-danger-bg px-1.5 py-0.5 text-danger">
                          {entry.result.error || "Unavailable"}
                        </span>
                      )}
                    </li>
                  );
                }

                return (
                  <li
                    key={entry.id}
                    className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs"
                  >
                    <Wrench className="h-3 w-3 shrink-0 text-ink-muted" />
                    <span className="text-ink-secondary">Calling tool</span>
                    <code className="rounded-badge bg-code px-1.5 py-0.5 font-mono text-ink">
                      {entry.tool}
                      {formattedArgs ? `(${formattedArgs})` : "()"}
                    </code>

                    {entry.status === "running" && (
                      <span className="inline-flex items-center gap-1 rounded-badge bg-accent-bg px-1.5 py-0.5 text-accent">
                        <Loader2 className="h-3 w-3 animate-spin" />
                        <span>Running</span>
                      </span>
                    )}

                    {entry.result && resultOk && (
                      <span className="rounded-badge bg-success-bg px-1.5 py-0.5 text-success">
                        {entry.result.source || "Done"}
                      </span>
                    )}

                    {entry.result && !resultOk && (
                      <span className="rounded-badge bg-danger-bg px-1.5 py-0.5 text-danger">
                        {entry.result.error || "Failed"}
                      </span>
                    )}
                  </li>
                );
              })}
            </ol>
          )}
        </div>
      )}
    </div>
  );
}
