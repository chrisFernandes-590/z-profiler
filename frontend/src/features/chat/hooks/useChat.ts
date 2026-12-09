import { useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { streamChat } from "../api/send-chat";
import {
  type ChatResponse,
  type ChatStreamEvent,
  type Evidence,
  type Message,
  type ToolResult,
} from "../schemas/chat-schema";

export type StepStatus = "running" | "done" | "error";

export interface AgentStepEntry {
  id: string;
  kind: "step" | "tool";
  step: number;
  maxSteps?: number;
  label: string;
  tool?: string;
  callId?: string;
  arguments?: Record<string, unknown>;
  result?: ToolResult;
  status: StepStatus;
}

export interface ChatMessage extends Message {
  id: string;
  status?: "streaming" | "done" | "error";
  stepsLog?: AgentStepEntry[];
  evidence?: Evidence[];
  steps?: number;
  errorMessage?: string;
}

interface SendVariables {
  assistantId: string;
  question: string;
  history: Message[];
  signal: AbortSignal;
}

function applyStreamEvent(
  logs: AgentStepEntry[],
  event: ChatStreamEvent,
): AgentStepEntry[] {
  if (event.type === "step") {
    const settled = logs.map((entry) =>
      entry.kind === "step" && entry.status === "running"
        ? { ...entry, status: "done" as const }
        : entry,
    );
    return [
      ...settled,
      {
        id: crypto.randomUUID(),
        kind: "step",
        step: event.step,
        maxSteps: event.max_steps,
        label: event.message,
        status: "running",
      },
    ];
  }

  if (event.type === "tool_call") {
    return [
      ...logs,
      {
        id: `${event.step}-${event.call_id}-${logs.length}`,
        kind: "tool",
        step: event.step,
        callId: event.call_id,
        label: event.message,
        tool: event.tool,
        arguments: event.arguments,
        status: "running",
      },
    ];
  }

  if (event.type === "tool_result") {
    let matched = false;
    const updated = logs.map((entry) => {
      if (
        !matched &&
        entry.kind === "tool" &&
        entry.status === "running" &&
        entry.step === event.step &&
        entry.callId === event.call_id
      ) {
        matched = true;
        return {
          ...entry,
          result: event.result,
          status: event.result.ok ? ("done" as const) : ("error" as const),
        };
      }
      return entry;
    });
    return updated;
  }

  if (event.type === "final") {
    return logs.map((entry) =>
      entry.status === "running" ? { ...entry, status: "done" as const } : entry,
    );
  }

  if (event.type === "error") {
    return logs.map((entry) =>
      entry.status === "running" ? { ...entry, status: "error" as const } : entry,
    );
  }

  return logs;
}

export function useChat() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const abortRef = useRef<AbortController | null>(null);

  const updateAssistantMessage = (
    assistantId: string,
    updater: (msg: ChatMessage) => ChatMessage,
  ) => {
    setMessages((prev) =>
      prev.map((msg) => (msg.id === assistantId ? updater(msg) : msg)),
    );
  };

  const mutation = useMutation<ChatResponse, Error, SendVariables>({
    retry: false,
    mutationFn: ({ assistantId, question, history, signal }) =>
      streamChat(
        { question, history },
        {
          signal,
          onEvent: (event) => {
            updateAssistantMessage(assistantId, (msg) => {
              if (event.type === "delta") {
                return { ...msg, content: msg.content + event.text };
              }
              const nextLogs = applyStreamEvent(msg.stepsLog ?? [], event);
              if (event.type === "final") {
                return {
                  ...msg,
                  content: event.answer,
                  evidence: event.evidence,
                  steps: event.steps,
                  stepsLog: nextLogs,
                  status: "done",
                };
              }
              if (event.type === "error") {
                return {
                  ...msg,
                  stepsLog: nextLogs,
                  status: "error",
                  errorMessage: event.detail,
                };
              }
              return {
                ...msg,
                // Text from a turn that calls tools is superseded by the next answer.
                content: event.type === "tool_call" ? "" : msg.content,
                stepsLog: nextLogs,
              };
            });
          },
        },
      ),
    onError: (err, variables) => {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      updateAssistantMessage(variables.assistantId, (msg) => ({
        ...msg,
        status: "error",
        errorMessage: err.message,
        stepsLog: (msg.stepsLog ?? []).map((entry) =>
          entry.status === "running" ? { ...entry, status: "error" } : entry,
        ),
      }));
    },
  });

  const submit = (rawQuestion: string) => {
    const question = rawQuestion.trim();
    if (!question || mutation.isPending) return;

    // Strip UI-only fields and cap at the last 10 completed messages
    const history: Message[] = messages
      .filter((msg) => msg.status !== "streaming" && msg.status !== "error" && msg.content)
      .slice(-10)
      .map(({ role, content }) => ({ role, content }));

    const userId = crypto.randomUUID();
    const assistantId = crypto.randomUUID();
    const controller = new AbortController();
    abortRef.current = controller;

    setMessages((prev) => [
      ...prev,
      {
        id: userId,
        role: "user",
        content: question,
      },
      {
        id: assistantId,
        role: "assistant",
        content: "",
        status: "streaming",
        stepsLog: [],
      },
    ]);

    mutation.mutate({
      assistantId,
      question,
      history,
      signal: controller.signal,
    });
  };

  const reset = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setMessages([]);
    mutation.reset();
  };

  return {
    messages,
    submit,
    reset,
    isPending: mutation.isPending,
    error: mutation.error,
  };
}
