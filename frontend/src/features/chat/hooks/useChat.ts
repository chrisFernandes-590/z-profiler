import { useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { uploadArtifact } from "../api/artifacts";
import { streamChat } from "../api/send-chat";
import {
  MAX_ARTIFACT_BYTES,
  MAX_CHAT_ATTACHMENTS,
  type Artifact,
} from "../schemas/artifact-schema";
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
  files?: Artifact[];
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
  chatId?: string;
  attachmentIds?: string[];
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

export function useChat(attachmentsEnabled = false) {
  const queryClient = useQueryClient();
  const [chatId, setChatId] = useState(() =>
    attachmentsEnabled ? crypto.randomUUID() : undefined,
  );
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [pendingFiles, setPendingFiles] = useState<Artifact[]>([]);
  const [isUploading, setIsUploading] = useState(false);
  const [uploadError, setUploadError] = useState("");
  const abortRef = useRef<AbortController | null>(null);
  const uploadRef = useRef<AbortController | null>(null);

  useEffect(() => () => {
    abortRef.current?.abort();
    uploadRef.current?.abort();
  }, []);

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
    mutationFn: ({ assistantId, question, history, signal, chatId, attachmentIds }) =>
      streamChat(
        { question, history, chat_id: chatId, attachment_ids: attachmentIds },
        {
          signal,
          onEvent: (event) => {
            if (event.type === "artifact" && !signal.aborted) {
              void queryClient.invalidateQueries({ queryKey: ["files"] });
            }
            updateAssistantMessage(assistantId, (msg) => {
              if (event.type === "delta") {
                return { ...msg, content: msg.content + event.text };
              }
              if (event.type === "artifact") {
                const files = msg.files ?? [];
                return files.some((file) => file.id === event.file.id)
                  ? msg
                  : { ...msg, files: [...files, event.file] };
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

  const attachFiles = async (incoming: File[]) => {
    if (!chatId || !incoming.length || uploadRef.current || mutation.isPending) return;
    const errors: string[] = [];
    const candidates = incoming.filter((file) => {
      if (file.size <= MAX_ARTIFACT_BYTES) return true;
      errors.push(`${file.name} exceeds the 10 MiB limit.`);
      return false;
    });
    const remaining = MAX_CHAT_ATTACHMENTS - pendingFiles.length;
    if (candidates.length > remaining) {
      errors.push(`Attach up to ${MAX_CHAT_ATTACHMENTS} files per message.`);
    }
    const files = candidates.slice(0, remaining);
    setUploadError(errors.join(" "));
    if (!files.length) return;

    const controller = new AbortController();
    uploadRef.current = controller;
    setIsUploading(true);
    try {
      for (const file of files) {
        try {
          const saved = await uploadArtifact(file, controller.signal);
          if (controller.signal.aborted) return;
          setPendingFiles((current) => [...current, saved]);
          void queryClient.invalidateQueries({ queryKey: ["files"] });
        } catch (error) {
          if (controller.signal.aborted) return;
          const detail = error instanceof Error ? error.message : "Could not upload this file.";
          errors.push(`${file.name}: ${detail}`);
        }
      }
      setUploadError(errors.join(" "));
    } finally {
      if (uploadRef.current === controller) {
        uploadRef.current = null;
        setIsUploading(false);
      }
    }
  };

  const removePendingFile = (id: string) => {
    setPendingFiles((files) => files.filter((file) => file.id !== id));
  };

  const submit = (rawQuestion: string) => {
    const question = rawQuestion.trim();
    if (!question || mutation.isPending || uploadRef.current) return;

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
        files: pendingFiles,
      },
      {
        id: assistantId,
        role: "assistant",
        content: "",
        status: "streaming",
        stepsLog: [],
      },
    ]);
    setPendingFiles([]);
    setUploadError("");

    mutation.mutate({
      assistantId,
      question,
      history,
      signal: controller.signal,
      chatId,
      attachmentIds: pendingFiles.length ? pendingFiles.map((file) => file.id) : undefined,
    });
  };

  const reset = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    uploadRef.current?.abort();
    uploadRef.current = null;
    setChatId(attachmentsEnabled ? crypto.randomUUID() : undefined);
    setPendingFiles([]);
    setIsUploading(false);
    setUploadError("");
    setMessages([]);
    mutation.reset();
  };

  return {
    messages,
    chatId,
    pendingFiles,
    attachFiles,
    removePendingFile,
    isUploading,
    uploadError,
    submit,
    reset,
    isPending: mutation.isPending,
    error: mutation.error,
  };
}
