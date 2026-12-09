import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { AlertCircle } from "lucide-react";
import type { ChatMessage } from "../hooks/useChat";
import { AgentSteps } from "./AgentSteps";
import { ArtifactList } from "./ArtifactList";

interface MessageListProps {
  messages: ChatMessage[];
  debugMode: boolean;
}

export function MessageList({ messages, debugMode }: MessageListProps) {
  return (
    <div className="space-y-6">
      {messages.map((message) => {
        if (message.role === "user") {
          return (
            <div key={message.id} className="flex justify-end">
              <div className="min-w-0 max-w-user-bubble space-y-2 rounded-bubble bg-surface-subtle px-4 py-2.5 text-sm leading-relaxed text-ink">
                <p className="whitespace-pre-wrap">{message.content}</p>
                {message.files?.length ? <ArtifactList files={message.files} /> : null}
              </div>
            </div>
          );
        }

        const isStreaming = message.status === "streaming";
        const isError = message.status === "error";
        const stepsLog = message.stepsLog ?? [];

        return (
          <div key={message.id} className="space-y-3">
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
              <div className="chat-prose">
                <Markdown remarkPlugins={[remarkGfm]}>
                  {message.content}
                </Markdown>
              </div>
            )}

            {message.files?.length ? <ArtifactList files={message.files} /> : null}
          </div>
        );
      })}
    </div>
  );
}
