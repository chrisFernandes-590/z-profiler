import { Activity, AlertCircle } from "lucide-react";
import type { ChatMessage } from "../hooks/useChat";
import { AgentSteps } from "./AgentSteps";
import { ArtifactList } from "./ArtifactList";
import { MessageAnswer } from "./MessageAnswer";

interface MessageListProps {
  messages: ChatMessage[];
  debugMode: boolean;
}

export function MessageList({ messages, debugMode }: MessageListProps) {
  return (
    <div className="space-y-8">
      {messages.map((message) => {
        if (message.role === "user") {
          return (
            <div key={message.id} className="flex justify-end">
              <div className="min-w-0 max-w-[min(92%,36rem)] space-y-2 rounded-bubble rounded-br-sm border border-edge bg-surface-subtle px-4 py-3 text-sm leading-relaxed text-ink">
                <p className="whitespace-pre-wrap [overflow-wrap:anywhere]">{message.content}</p>
                {message.files?.length ? <ArtifactList files={message.files} layout="cards" sent /> : null}
              </div>
            </div>
          );
        }

        const isStreaming = message.status === "streaming";
        const isError = message.status === "error";
        const stepsLog = message.stepsLog ?? [];

        return (
          <article key={message.id} aria-label="Z-Profiler reply" className="space-y-3">
            <div className="flex items-center gap-2 text-xs font-semibold text-ink-secondary">
              <span className="grid size-6 place-items-center rounded-md bg-accent-bg text-accent">
                <Activity className="size-3.5" aria-hidden="true" />
              </span>
              Z-Profiler
            </div>
            <AgentSteps
              stepsLog={stepsLog}
              isStreaming={isStreaming}
              isError={isError}
              debugMode={debugMode}
            />

            {isError && message.errorMessage && (
              <div className="flex items-start gap-2.5 rounded-panel border border-edge bg-danger-bg px-4 py-3 text-sm text-danger">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{message.errorMessage}</span>
              </div>
            )}

            {message.content && (
              <MessageAnswer
                messageId={message.id}
                content={message.content}
                citations={message.citations}
              />
            )}

            {message.files?.length ? <ArtifactList files={message.files} layout="cards" sent /> : null}
          </article>
        );
      })}
    </div>
  );
}
