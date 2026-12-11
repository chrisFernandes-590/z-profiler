import { useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { uploadArtifact } from "../api/artifacts";
import { loadTranscript } from "../api/chat-memory";
import { streamChat } from "../api/send-chat";
import {
  MAX_ARTIFACT_BYTES,
  MAX_CHAT_ATTACHMENTS,
  type Artifact,
} from "../schemas/artifact-schema";
import {
  type Citation,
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
  citations?: Citation[];
  steps?: number;
  errorMessage?: string;
  startedAt?: number;
  finishedAt?: number;
  isWriting?: boolean;
  saveWarning?: string;
  saved?: boolean;
}

interface SendVariables {
  assistantId: string;
  question: string;
  history: Message[];
  signal: AbortSignal;
  chatId?: string;
  turnId?: string;
  attachmentIds?: string[];
  redo?: boolean;
  previous?: ChatMessage;
}

function recentHistory(messages: ChatMessage[]): Message[] {
  return messages
    .filter((message) => message.status !== "streaming" && message.status !== "error" && message.content)
    .slice(-10)
    .map(({ role, content }) => ({ role, content }));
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

export function useChat(ownerId?: string) {
  const queryClient = useQueryClient();
  const storageKey = ownerId ? `z-profiler:active-chat:${ownerId}` : undefined;
  const [restoreTarget, setRestoreTarget] = useState(() => {
    const id = storageKey ? sessionStorage.getItem(storageKey) : null;
    return id ? { id } : null;
  });
  const [chatId, setChatId] = useState(() => restoreTarget?.id ?? (ownerId ? crypto.randomUUID() : undefined));
  const [isRestoring, setIsRestoring] = useState(Boolean(restoreTarget));
  const [historyError, setHistoryError] = useState("");
  const [before, setBefore] = useState<number | null>(null);
  const [isLoadingOlder, setIsLoadingOlder] = useState(false);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [pendingFiles, setPendingFiles] = useState<Artifact[]>([]);
  const [uploadPreviews, setUploadPreviews] = useState<{ id: string; filename: string }[]>([]);
  const [isUploading, setIsUploading] = useState(false);
  const [uploadError, setUploadError] = useState("");
  const abortRef = useRef<AbortController | null>(null);
  const uploadRef = useRef<AbortController | null>(null);
  const restoreRef = useRef<AbortController | null>(null);
  const olderRef = useRef<AbortController | null>(null);
  const deletedFileIds = useRef(new Set<string>());

  useEffect(() => () => {
    abortRef.current?.abort();
    uploadRef.current?.abort();
    olderRef.current?.abort();
  }, []);

  useEffect(() => {
    if (!restoreTarget) return;
    const controller = new AbortController();
    restoreRef.current = controller;
    void loadTranscript(restoreTarget.id, null, controller.signal)
      .then((page) => {
        if (controller.signal.aborted) return;
        setMessages(page.messages);
        setBefore(page.next_before);
      })
      .catch((error: Error) => {
        if (!controller.signal.aborted) setHistoryError(error.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setIsRestoring(false);
      });
    return () => controller.abort();
  }, [restoreTarget]);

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
    mutationFn: ({ assistantId, question, history, signal, chatId, turnId, attachmentIds, redo }) =>
      streamChat(
        { question, history, chat_id: chatId, turn_id: turnId, attachment_ids: attachmentIds, redo },
        {
          signal,
          onEvent: (event) => {
            if (signal.aborted) return;
            if (event.type === "artifact") {
              void queryClient.invalidateQueries({ queryKey: ["files"] });
            }
            if (event.type === "final" && !event.save_warning && storageKey && chatId) {
              sessionStorage.setItem(storageKey, chatId);
              void queryClient.invalidateQueries({ queryKey: ["chats", ownerId] });
              void queryClient.invalidateQueries({ queryKey: ["memories", ownerId] });
            }
            const finishedAt = event.type === "final" || event.type === "error" ? Date.now() : undefined;
            updateAssistantMessage(assistantId, (msg) => {
              if (event.type === "delta") {
                return { ...msg, isWriting: true, content: msg.content + event.text };
              }
              if (event.type === "artifact") {
                const files = msg.files ?? [];
                return deletedFileIds.current.has(event.file.id)
                  || files.some((file) => file.id === event.file.id)
                  ? msg
                  : { ...msg, files: [...files, event.file] };
              }
              const nextLogs = applyStreamEvent(msg.stepsLog ?? [], event);
              if (event.type === "final") {
                return {
                  ...msg,
                  content: event.answer,
                  evidence: event.evidence,
                  citations: event.citations?.filter((citation) =>
                    !("file_id" in citation) || !deletedFileIds.current.has(citation.file_id),
                  ),
                  steps: event.steps,
                  finishedAt,
                  stepsLog: nextLogs,
                  status: "done",
                  saveWarning: event.save_warning,
                  saved: redo || Boolean(turnId && !event.save_warning),
                };
              }
              if (event.type === "error") {
                return {
                  ...msg,
                  stepsLog: nextLogs,
                  status: "error",
                  finishedAt,
                  errorMessage: event.detail,
                };
              }
              return {
                ...msg,
                // Text from a turn that calls tools is superseded by the next answer.
                content: event.type === "tool_call" ? "" : msg.content,
                isWriting: event.type === "tool_call" ? false : msg.isWriting,
                stepsLog: nextLogs,
              };
            });
          },
        },
      ),
    onError: (err, variables) => {
      if (variables.signal.aborted || (err instanceof DOMException && err.name === "AbortError")) {
        return;
      }
      const finishedAt = Date.now();
      updateAssistantMessage(variables.assistantId, (msg) => {
        if (msg.status === "done") return msg;
        if (variables.previous) {
          return { ...variables.previous, saveWarning: `Could not redo the reply. ${err.message}` };
        }
        return {
          ...msg, status: "error", finishedAt: msg.finishedAt ?? finishedAt, errorMessage: err.message,
          stepsLog: (msg.stepsLog ?? []).map((entry) =>
            entry.status === "running" ? { ...entry, status: "error" } : entry,
          ),
        };
      });
    },
  });

  const addPendingFile = (file: Artifact) => {
    setPendingFiles((current) => (
      current.length >= MAX_CHAT_ATTACHMENTS
      || deletedFileIds.current.has(file.id)
      || current.some((entry) => entry.id === file.id)
    ) ? current : [...current, file]);
  };

  const attachSavedFile = (file: Artifact) => {
    if (
      !chatId || isRestoring || uploadRef.current || mutation.isPending
      || pendingFiles.length >= MAX_CHAT_ATTACHMENTS
      || deletedFileIds.current.has(file.id)
      || pendingFiles.some((entry) => entry.id === file.id)
    ) return false;
    addPendingFile(file);
    return true;
  };

  const attachFiles = async (incoming: File[]) => {
    if (!chatId || !incoming.length || isRestoring || uploadRef.current || mutation.isPending) return;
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
    const files = candidates.slice(0, remaining).map((file) => ({
      file, id: crypto.randomUUID(), filename: file.name,
    }));
    setUploadError(errors.join(" "));
    if (!files.length) return;

    const controller = new AbortController();
    uploadRef.current = controller;
    setIsUploading(true);
    setUploadPreviews(files.map(({ id, filename }) => ({ id, filename })));
    try {
      for (const { file, id } of files) {
        try {
          const saved = await uploadArtifact(file, controller.signal);
          if (controller.signal.aborted) return;
          addPendingFile(saved);
          void queryClient.invalidateQueries({ queryKey: ["files"] });
        } catch (error) {
          if (controller.signal.aborted) return;
          const detail = error instanceof Error ? error.message : "Could not upload this file.";
          errors.push(`${file.name}: ${detail}`);
        } finally {
          if (uploadRef.current === controller) {
            setUploadPreviews((previews) => previews.filter((preview) => preview.id !== id));
          }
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

  const removeDeletedFile = (id: string) => {
    deletedFileIds.current.add(id);
    removePendingFile(id);
    setMessages((current) => current.map((message) => {
      const files = message.files?.filter((file) => file.id !== id);
      const citations = message.citations?.filter((citation) => !("file_id" in citation) || citation.file_id !== id);
      return files?.length === message.files?.length && citations?.length === message.citations?.length
        ? message
        : { ...message, files, citations };
    }));
  };

  const submit = (rawQuestion: string) => {
    const question = rawQuestion.trim();
    if (!question || isRestoring || mutation.isPending || uploadRef.current) return;
    const persistent = Boolean(storageKey && chatId);

    const history = persistent ? [] : recentHistory(messages);

    const userId = crypto.randomUUID();
    const assistantId = persistent ? `${userId}:assistant` : crypto.randomUUID();
    const controller = new AbortController();
    abortRef.current = controller;
    const startedAt = Date.now();

    setMessages((prev) => [
      ...prev,
      {
        id: persistent ? `${userId}:user` : userId,
        role: "user",
        content: question,
        files: pendingFiles,
      },
      {
        id: assistantId,
        role: "assistant",
        content: "",
        status: "streaming",
        startedAt,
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
      turnId: persistent ? userId : undefined,
      attachmentIds: pendingFiles.length ? pendingFiles.map((file) => file.id) : undefined,
    });
  };

  const redo = (assistantId: string) => {
    const reply = messages.at(-1);
    const question = messages.at(-2);
    if (
      !reply || reply.id !== assistantId || reply.role !== "assistant" || question?.role !== "user"
      || /^\s*(?:\/remember(?:\s|$)|remember that\s)/i.test(question.content)
      || isRestoring || mutation.isPending || uploadRef.current
    ) return;

    const controller = new AbortController();
    abortRef.current = controller;
    const turnId = storageKey && chatId ? reply.id.split(":")[0] : undefined;
    const startedAt = Date.now();
    updateAssistantMessage(assistantId, () => ({
      id: assistantId, role: "assistant", status: "streaming", content: "", startedAt, stepsLog: [],
    }));
    mutation.mutate({
      assistantId,
      question: question.content,
      history: turnId ? [] : recentHistory(messages.slice(0, -2)),
      signal: controller.signal,
      chatId,
      turnId,
      redo: turnId ? (reply.saved ?? reply.status === undefined) : undefined,
      attachmentIds: question.files?.map((file) => file.id),
      previous: reply.content ? reply : undefined,
    });
  };

  const switchChat = (savedId?: string) => {
    abortRef.current?.abort();
    abortRef.current = null;
    uploadRef.current?.abort();
    uploadRef.current = null;
    restoreRef.current?.abort();
    olderRef.current?.abort();
    olderRef.current = null;
    deletedFileIds.current.clear();
    setRestoreTarget(savedId ? { id: savedId } : null);
    setIsRestoring(Boolean(savedId));
    setHistoryError("");
    setBefore(null);
    setIsLoadingOlder(false);
    setChatId(savedId ?? (ownerId ? crypto.randomUUID() : undefined));
    if (storageKey) {
      if (savedId) sessionStorage.setItem(storageKey, savedId);
      else sessionStorage.removeItem(storageKey);
    }
    setPendingFiles([]);
    setIsUploading(false);
    setUploadPreviews([]);
    setUploadError("");
    setMessages([]);
    mutation.reset();
  };

  const loadOlder = async () => {
    if (!chatId || before === null || olderRef.current) return;
    const controller = new AbortController();
    olderRef.current = controller;
    setIsLoadingOlder(true);
    setHistoryError("");
    try {
      const page = await loadTranscript(chatId, before, controller.signal);
      if (controller.signal.aborted) return;
      setMessages((current) => [...page.messages, ...current]);
      setBefore(page.next_before);
    } catch (error) {
      if (!controller.signal.aborted) {
        setHistoryError(error instanceof Error ? error.message : "Could not load older messages.");
      }
    } finally {
      if (olderRef.current === controller) {
        olderRef.current = null;
        setIsLoadingOlder(false);
      }
    }
  };

  return {
    messages,
    chatId,
    pendingFiles,
    uploadPreviews,
    attachFiles,
    attachSavedFile,
    removePendingFile,
    removeDeletedFile,
    isUploading,
    uploadError,
    submit,
    redo,
    reset: () => switchChat(),
    openChat: switchChat,
    loadOlder,
    hasOlder: before !== null,
    isLoadingOlder,
    isRestoring,
    historyError,
    isPending: mutation.isPending,
    error: mutation.error,
  };
}
