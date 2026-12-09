import z from "zod";

export const MessageSchema = z.object({
  role: z.enum(["user", "assistant"]),
  content: z.string(),
});

export const ChatRequestSchema = z.object({
  question: z.string().trim().min(1).max(2000),
  history: z.array(MessageSchema).max(10),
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

export const ChatResponseSchema = z.object({
  answer: z.string(),
  evidence: z.array(EvidenceSchema),
  steps: z.number(),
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

export const ChatStreamEventSchema = z.discriminatedUnion("type", [
  StepEventSchema,
  ToolCallEventSchema,
  ToolResultEventSchema,
  TextDeltaEventSchema,
  FinalEventSchema,
  ErrorEventSchema,
]);

export type ChatRequest = z.infer<typeof ChatRequestSchema>;
export type ChatResponse = z.infer<typeof ChatResponseSchema>;
export type ToolResult = z.infer<typeof ToolResultSchema>;
export type Evidence = z.infer<typeof EvidenceSchema>;
export type Message = z.infer<typeof MessageSchema>;
export type ChatStreamEvent = z.infer<typeof ChatStreamEventSchema>;
