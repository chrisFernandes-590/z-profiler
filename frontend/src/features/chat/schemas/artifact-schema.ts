import z from "zod";

export const MAX_CHAT_ATTACHMENTS = 10;
export const MAX_ARTIFACT_BYTES = 10 * 1024 * 1024;

export const ArtifactSchema = z.object({
  id: z.uuid(),
  filename: z.string(),
  content_type: z.string(),
  size_bytes: z.number().int().nonnegative(),
  origin: z.enum(["upload", "agent"]),
  created_at: z.string(),
  index_status: z.enum(["indexing", "ready", "partial", "unavailable"]).nullish(),
});

export type Artifact = z.infer<typeof ArtifactSchema>;
