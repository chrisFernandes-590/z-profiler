import z from "zod";
import { ApiError } from "@/lib/api-error";
import { apiHeaders } from "@/lib/auth";
import { API_URL } from "@/lib/config";
import { ArtifactSchema } from "../schemas/artifact-schema";
import { CitationSchema, MessageSchema } from "../schemas/chat-schema";

const ChatSchema = z.object({
  id: z.uuid(),
  title: z.string(),
  updated_at: z.string(),
});
const MemorySchema = z.object({
  id: z.uuid(),
  content: z.string(),
  source_chat_id: z.uuid(),
});
const TranscriptSchema = z.object({
  messages: z.array(MessageSchema.extend({
    id: z.string(), citations: z.array(CitationSchema).optional(), files: z.array(ArtifactSchema).optional(),
  })),
  next_before: z.number().int().nullable(),
});

async function request(path: string, init: RequestInit = {}) {
  const timeout = AbortSignal.timeout(30_000);
  const response = await fetch(`${API_URL}${path}`, {
    ...init,
    cache: "no-store",
    signal: init.signal ? AbortSignal.any([init.signal, timeout]) : timeout,
    headers: await apiHeaders(init.body ? "application/json" : undefined),
  });
  if (response.ok) return response;
  const error = await response.json().catch(() => null);
  throw new ApiError(typeof error?.detail === "string" ? error.detail : `Server error ${response.status}`);
}

export async function listChats(limit: number, offset: number, signal: AbortSignal) {
  const response = await request(`/chats?limit=${limit}&offset=${offset}`, { signal });
  return ChatSchema.array().parse(await response.json());
}

export async function loadTranscript(chatId: string, before: number | null, signal: AbortSignal) {
  const query = before === null ? "" : `?before=${before}`;
  const response = await request(`/chats/${chatId}/messages${query}`, { signal });
  return TranscriptSchema.parse(await response.json());
}

export async function listMemories(limit: number, offset: number, signal: AbortSignal) {
  const response = await request(`/memories?limit=${limit}&offset=${offset}`, { signal });
  return MemorySchema.array().parse(await response.json());
}

export async function editMemory(id: string, content: string) {
  await request(`/memories/${id}`, { method: "PUT", body: JSON.stringify({ content }) });
}

export async function forgetMemory(id: string) {
  await request(`/memories/${id}`, { method: "DELETE" });
}
