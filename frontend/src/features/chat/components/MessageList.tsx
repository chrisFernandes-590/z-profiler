import { AlertCircle } from "lucide-react";
import type { ChatMessage } from "../hooks/useChat";
import { AgentSteps } from "./AgentSteps";
import { ArtifactList } from "./ArtifactList";
import { MessageAnswer } from "./MessageAnswer";
import { ReplyFooter } from "./ReplyFooter";

interface MessageListProps {
  messages: ChatMessage[];
  debugMode: boolean;
  onRedo: (assistantId: string) => void;
  isPending: boolean;
}

export function MessageList({ messages, debugMode, onRedo, isPending }: MessageListProps) {
  return (
    <div className="space-y-8">
      {messages.map((message, index) => {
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
          <article key={message.id} aria-label="Assistant reply" className="space-y-3">
            <AgentSteps
              stepsLog={stepsLog}
              isStreaming={isStreaming}
              isError={isError}
              isWriting={isStreaming && Boolean(message.isWriting)}
              debugMode={debugMode}
              startedAt={message.startedAt}
              finishedAt={message.finishedAt}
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

            {message.saveWarning && (
              <p role="status" className="text-xs text-ink-secondary">{message.saveWarning}</p>
            )}
            {!isStreaming && (
              <ReplyFooter
                reply={message}
                onRedo={() => onRedo(message.id)}
                redoDisabled={isPending || index !== messages.length - 1
                  || /^\s*(?:\/remember(?:\s|$)|remember that\s)/i.test(messages[index - 1]?.content ?? "")}
              />
            )}
          </article>
        );
      })}
    </div>
  );
}
