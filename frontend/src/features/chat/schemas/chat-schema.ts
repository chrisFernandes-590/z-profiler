import z from "zod";
import { ArtifactSchema, MAX_CHAT_ATTACHMENTS } from "./artifact-schema";

export const MessageSchema = z.object({
  role: z.enum(["user", "assistant"]),
  content: z.string(),
});

export const ChatRequestSchema = z.object({
  question: z.string().trim().min(1).max(2000),
  history: z.array(MessageSchema).max(10),
  chat_id: z.uuid().optional(),
  turn_id: z.uuid().optional(),
  redo: z.boolean().optional(),
  attachment_ids: z.array(z.uuid()).max(MAX_CHAT_ATTACHMENTS).optional(),
});

export const ToolResultSchema = z.object({
  ok: z.boolean(),
  data: z.unknown(),
  source: z.string(),
  error: z.string().nullable(),
  failure_type: z.string().nullable(),
});

export const EvidenceSchema = z.object({
  tool: z.string(),
  arguments: z.record(z.string(), z.unknown()),
  result: ToolResultSchema,
});

const DocumentCitationSchema = z.object({
  id: z.string().regex(/^S[1-9]\d*$/),
  file_id: z.uuid(),
  filename: z.string(),
  location: z.string(),
  excerpt: z.string(),
});

export const WebCitationSchema = z.object({
  id: z.string().regex(/^W[1-9]\d*$/),
  title: z.string(),
  url: z.url({ protocol: /^https?$/ }),
  excerpt: z.string(),
});

export const CitationSchema = z.union([DocumentCitationSchema, WebCitationSchema]);

export const ChatResponseSchema = z.object({
  answer: z.string(),
  evidence: z.array(EvidenceSchema),
  steps: z.number(),
  artifacts: z.array(ArtifactSchema).optional(),
  citations: z.array(CitationSchema).optional(),
  save_warning: z.string().nullish(),
});

export const StepEventSchema = z.object({
  type: z.literal("step"),
  step: z.number(),
  max_steps: z.number(),
  message: z.string(),
});

export const ToolCallEventSchema = z.object({
  type: z.literal("tool_call"),
  step: z.number(),
  call_id: z.string(),
  tool: z.string(),
  arguments: z.record(z.string(), z.unknown()),
  message: z.string(),
});

export const ToolResultEventSchema = z.object({
  type: z.literal("tool_result"),
  step: z.number(),
  call_id: z.string(),
  tool: z.string(),
  arguments: z.record(z.string(), z.unknown()),
  result: ToolResultSchema,
});

export const FinalEventSchema = z.object({
  type: z.literal("final"),
  answer: z.string(),
  evidence: z.array(EvidenceSchema),
  steps: z.number(),
  citations: z.array(CitationSchema).optional(),
  save_warning: z.string().optional(),
});

const TextDeltaEventSchema = z.object({
  type: z.literal("delta"),
  text: z.string(),
});

export const ErrorEventSchema = z.object({
  type: z.literal("error"),
  detail: z.string(),
  status_code: z.number().optional(),
});

const ArtifactEventSchema = z.object({
  type: z.literal("artifact"),
  file: ArtifactSchema,
});

export const ChatStreamEventSchema = z.discriminatedUnion("type", [
  StepEventSchema,
  ToolCallEventSchema,
  ToolResultEventSchema,
  TextDeltaEventSchema,
  FinalEventSchema,
  ErrorEventSchema,
  ArtifactEventSchema,
]);

export type ChatRequest = z.infer<typeof ChatRequestSchema>;
export type ChatResponse = z.infer<typeof ChatResponseSchema>;
export type ToolResult = z.infer<typeof ToolResultSchema>;
export type Evidence = z.infer<typeof EvidenceSchema>;
export type Citation = z.infer<typeof CitationSchema>;
export type Message = z.infer<typeof MessageSchema>;
export type ChatStreamEvent = z.infer<typeof ChatStreamEventSchema>;
