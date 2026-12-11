import { ApiError } from "@/lib/api-error";
import { apiHeaders } from "@/lib/auth";
import { API_URL } from "@/lib/config";
import {
  ChatRequestSchema,
  ChatResponseSchema,
  ChatStreamEventSchema,
  type ChatRequest,
  type ChatResponse,
  type ChatStreamEvent,
} from "../schemas/chat-schema";

async function requireChatSuccess(response: Response): Promise<void> {
  if (response.status === 401) throw new ApiError("Your session expired. Sign in and try again.");
  if (response.ok) return;

  const error = await response.json().catch(() => null);
  throw new ApiError(typeof error?.detail === "string" ? error.detail : `Server error ${response.status}`);
}

export async function sendChat(
  req: ChatRequest,
  signal?: AbortSignal,
): Promise<ChatResponse> {
  const body = ChatRequestSchema.parse(req);
  const headers = await apiHeaders("application/json");

  let res: Response;
  try {
    res = await fetch(`${API_URL}/chat`, {
      method: "POST",
      headers,
      body: JSON.stringify(body),
      signal: signal ?? AbortSignal.timeout(120_000),
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "TimeoutError") {
      throw new ApiError("Request timed out waiting for the backend.");
    }
    throw new ApiError("Cannot reach the backend. Is it running on port 8000?");
  }

  await requireChatSuccess(res);

  const parsed = ChatResponseSchema.safeParse(await res.json());

  if (!parsed.success) {
    throw new ApiError("Backend returned an unexpected response shape");
  }

  return parsed.data;
}

export interface StreamChatOptions {
  onEvent: (event: ChatStreamEvent) => void;
  signal?: AbortSignal;
}

export async function streamChat(
  req: ChatRequest,
  { onEvent, signal }: StreamChatOptions,
): Promise<ChatResponse> {
  const body = ChatRequestSchema.parse(req);
  const headers = await apiHeaders("application/json");

  let res: Response;
  try {
    res = await fetch(`${API_URL}/chat/stream`, {
      method: "POST",
      headers,
      body: JSON.stringify(body),
      signal: signal ?? AbortSignal.timeout(120_000),
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    if (err instanceof DOMException && err.name === "TimeoutError") {
      throw new ApiError("Request timed out waiting for the backend.");
    }
    throw new ApiError("Cannot reach the backend. Is it running on port 8000?");
  }

  await requireChatSuccess(res);
  if (!res.body) throw new ApiError("Backend did not return a response stream");

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let finalResponse: ChatResponse | null = null;

  const processLine = (rawLine: string) => {
    const line = rawLine.trim();
    if (!line) return;

    let json: unknown;
    try {
      json = JSON.parse(line);
    } catch {
      throw new ApiError("Backend returned malformed stream data");
    }

    const parsed = ChatStreamEventSchema.safeParse(json);
    if (!parsed.success) {
      throw new ApiError("Backend returned an unexpected stream event");
    }

    const event = parsed.data;
    onEvent(event);

    if (event.type === "error") {
      throw new ApiError(event.detail);
    }
    if (event.type === "final") {
      finalResponse = {
        answer: event.answer,
        evidence: event.evidence,
        steps: event.steps,
        citations: event.citations,
        save_warning: event.save_warning,
      };
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let newlineIndex = buffer.indexOf("\n");
    while (newlineIndex !== -1) {
      const line = buffer.slice(0, newlineIndex);
      buffer = buffer.slice(newlineIndex + 1);
      processLine(line);
      newlineIndex = buffer.indexOf("\n");
    }
  }

  if (buffer.trim()) {
    processLine(buffer);
  }

  if (!finalResponse) {
    throw new ApiError("Stream ended before returning a final answer");
  }

  return finalResponse;
}
