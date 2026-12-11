import { useEffect, useId, useState, type ReactNode } from "react";
import { Check, ChevronDown, ExternalLink, FileText, Globe2, PenLine, Plug, Search, Wrench, X } from "lucide-react";
import type { AgentStepEntry, StepStatus } from "../hooks/useChat";
import { describeTool, type ActivityChip, type ActivityKind } from "./agent-activity";
import "./agent-steps.css";

interface AgentStepsProps {
  stepsLog: AgentStepEntry[];
  isStreaming: boolean;
  isError: boolean;
  isWriting: boolean;
  debugMode: boolean;
  startedAt?: number;
  finishedAt?: number;
}

const icons = { tool: Wrench, file: FileText, search: Search, app: Plug, reply: PenLine };

function formatDuration(seconds: number) {
  const minutes = Math.floor(seconds / 60);
  return minutes ? `${minutes}m ${seconds % 60}s` : `${seconds}s`;
}

function ElapsedTime({ startedAt, finishedAt }: { startedAt: number; finishedAt?: number }) {
  const [elapsed, setElapsed] = useState(() => Math.max(0, Math.floor((Date.now() - startedAt) / 1000)));

  useEffect(() => {
    if (finishedAt !== undefined) return;
    const timer = window.setInterval(() => {
      setElapsed(Math.max(0, Math.floor((Date.now() - startedAt) / 1000)));
    }, 250);
    return () => window.clearInterval(timer);
  }, [startedAt, finishedAt]);

  const seconds = finishedAt === undefined ? elapsed : Math.max(0, Math.floor((finishedAt - startedAt) / 1000));
  return <span className="agent-activity-time">{formatDuration(seconds)}</span>;
}

function ActivityChips({ items }: { items: ActivityChip[] }) {
  const [showAll, setShowAll] = useState(false);
  const id = useId();
  const visibleCount = 4;
  const hiddenCount = items.length - visibleCount;

  return (
    <div className="agent-activity-chips">
      <ul id={id} aria-label="Resources" className="agent-activity-resources">
        {(showAll ? items : items.slice(0, visibleCount)).map((item) => {
          const Icon = item.href ? Globe2 : icons[item.kind];
          const content = (
            <>
              <Icon size={13} aria-hidden="true" />
              <span>{item.label}</span>
              {item.href && <ExternalLink size={11} className="agent-activity-external" aria-hidden="true" />}
            </>
          );
          return (
            <li key={`${item.kind}-${item.id}`} className="agent-activity-resource">
              {item.href ? (
                <a className="agent-activity-chip" href={item.href} target="_blank" rel="noopener noreferrer" title={item.label}>
                  {content}
                </a>
              ) : (
                <span className="agent-activity-chip" title={item.label}>{content}</span>
              )}
            </li>
          );
        })}
      </ul>
      {hiddenCount > 0 && (
        <button
          type="button"
          className="agent-activity-more"
          aria-expanded={showAll}
          aria-controls={id}
          onClick={() => setShowAll(!showAll)}
        >
          {showAll ? "Show fewer" : `+${hiddenCount} more`}
        </button>
      )}
    </div>
  );
}

function TimelineRow({ label, status, kind, chips, query, detail }: {
  label: string;
  status: StepStatus;
  kind?: ActivityKind;
  chips?: ActivityChip[];
  query?: string;
  detail?: ReactNode;
}) {
  const complete = status === "done" && kind === "reply";
  const Icon = status === "error" ? X : complete ? Check : kind ? icons[kind] : null;
  return (
    <li className="agent-activity-row" data-status={status} data-complete={complete}>
      <span className="agent-activity-node" aria-hidden="true">
        {Icon ? <Icon size={13} strokeWidth={1.8} /> : <span className="agent-activity-dot" />}
      </span>
      <div className="agent-activity-row-content">
        <span className="agent-activity-label">{label}</span>
        {query && <p className="agent-activity-query">{query}</p>}
        {chips && chips.length > 0 && <ActivityChips items={chips} />}
        {detail && <div className="agent-activity-detail">{detail}</div>}
      </div>
    </li>
  );
}

export function AgentSteps({
  stepsLog, isStreaming, isError, isWriting, debugMode, startedAt, finishedAt,
}: AgentStepsProps) {
  const panelId = useId();
  const [isExpanded, setIsExpanded] = useState(true);

  if (!isStreaming && !isError && stepsLog.length === 0) return null;

  const title = isStreaming ? "Thinking" : isError ? "Interrupted" : startedAt === undefined ? "Activity" : "Thought for";
  const entries = debugMode ? stepsLog : stepsLog.filter((entry) => entry.kind === "tool");
  const latest = entries.at(-1);
  const running = latest?.status === "running" ? latest : undefined;
  const writing = isStreaming && isWriting;
  const currentLabel = writing ? "Writing the reply" : stepsLog.length ? "Preparing the next step" : "Starting up";
  const announcedLabel = !isStreaming
    ? isError ? "Reply interrupted" : "Finished thinking"
    : !writing && running?.kind === "tool" ? describeTool(running).label : currentLabel;

  return (
    <section className="agent-activity" aria-label="Agent activity">
      <button
        type="button"
        className="agent-activity-toggle"
        aria-expanded={isExpanded}
        aria-controls={panelId}
        onClick={() => setIsExpanded(!isExpanded)}
      >
        <ChevronDown size={14} className="agent-activity-chevron" aria-hidden="true" />
        <span>{title}</span>
        {startedAt !== undefined && <ElapsedTime startedAt={startedAt} finishedAt={finishedAt} />}
      </button>
      <span role="status" className="sr-only">{announcedLabel}</span>
      <div id={panelId} className="agent-activity-disclosure" data-expanded={isExpanded} inert={!isExpanded}>
        <div className="agent-activity-clip">
          <ol className="agent-activity-timeline">
            {entries.map((entry) => {
              if (entry.kind === "step") {
                return <TimelineRow key={entry.id} label={entry.label} status={entry.status} />;
              }

              const activity = describeTool(entry);
              const detail = entry.result && !entry.result.ok
                ? entry.result.error || (entry.status === "error" ? "Tool failed" : "Unavailable")
                : entry.status === "error" ? "Tool interrupted"
                  : entry.tool === "web_search" && entry.result?.ok && !activity.chips.length
                    ? "No web results found" : null;
              return (
                <TimelineRow
                  key={entry.id}
                  {...activity}
                  status={entry.status}
                  detail={debugMode ? (
                    <>
                      <code>{entry.tool}({JSON.stringify(entry.arguments ?? {})})</code>
                      {detail || entry.result?.source ? <div>{detail || entry.result?.source}</div> : null}
                    </>
                  ) : detail}
                />
              );
            })}
            {isStreaming && (writing || !running) && (
              <TimelineRow key="current" label={currentLabel} kind={writing ? "reply" : undefined} status="running" />
            )}
            {!isStreaming && (
              <TimelineRow
                key="current"
                label={isError ? "Reply interrupted" : "Finished thinking"}
                kind="reply"
                status={isError ? "error" : "done"}
              />
            )}
          </ol>
        </div>
      </div>
    </section>
  );
}
