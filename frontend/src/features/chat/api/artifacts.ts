import { ApiError } from "@/lib/api-error";
import { apiHeaders } from "@/lib/auth";
import { API_URL } from "@/lib/config";
import { ArtifactSchema, type Artifact } from "../schemas/artifact-schema";

async function requireSuccess(response: Response, fallback: string): Promise<void> {
  if (response.ok) return;
  if (response.status === 401) {
    throw new ApiError("Your session expired. Sign in and try again.");
  }
  const result = await response.json().catch(() => null);
  throw new ApiError(typeof result?.detail === "string" ? result.detail : fallback);
}

export async function listArtifacts(
  limit: number, offset: number, signal: AbortSignal,
): Promise<Artifact[]> {
  const query = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  const response = await fetch(`${API_URL}/files?${query}`, {
    headers: await apiHeaders(),
    signal: AbortSignal.any([signal, AbortSignal.timeout(120_000)]),
  });
  await requireSuccess(response, "Could not load your files.");
  const files = ArtifactSchema.array().safeParse(await response.json());
  if (!files.success) throw new ApiError("The server returned an invalid file list.");
  return files.data;
}

export async function uploadArtifact(file: File, signal: AbortSignal): Promise<Artifact> {
  const body = new FormData();
  body.append("file", file);
  const response = await fetch(`${API_URL}/files`, {
    method: "POST",
    headers: await apiHeaders(),
    body,
    signal: AbortSignal.any([signal, AbortSignal.timeout(120_000)]),
  });
  await requireSuccess(response, "Could not upload this file.");
  const fileMetadata = ArtifactSchema.safeParse(await response.json());
  if (!fileMetadata.success) throw new ApiError("The server returned an invalid upload response.");
  return fileMetadata.data;
}

export async function getArtifact(id: string, signal: AbortSignal): Promise<Artifact> {
  const response = await fetch(`${API_URL}/files/${id}`, {
    headers: await apiHeaders(),
    signal: AbortSignal.any([signal, AbortSignal.timeout(120_000)]),
  });
  await requireSuccess(response, "Could not refresh this file’s indexing status.");
  const file = ArtifactSchema.safeParse(await response.json());
  if (!file.success) throw new ApiError("The server returned invalid file metadata.");
  return file.data;
}

export async function getArtifactThumbnail(id: string, signal: AbortSignal): Promise<Blob> {
  const response = await fetch(`${API_URL}/files/${id}/thumbnail`, {
    headers: await apiHeaders(),
    signal: AbortSignal.any([signal, AbortSignal.timeout(30_000)]),
  });
  await requireSuccess(response, "Preview unavailable.");
  return response.blob();
}

export async function deleteArtifact(id: string): Promise<boolean> {
  const response = await fetch(`${API_URL}/files/${id}`, {
    method: "DELETE",
    headers: await apiHeaders(),
    signal: AbortSignal.timeout(120_000),
  });
  await requireSuccess(response, "Could not delete this file.");
  return response.status === 202;
}

export async function downloadArtifact(file: Pick<Artifact, "id" | "filename">): Promise<void> {
  const response = await fetch(`${API_URL}/files/${file.id}/content`, {
    headers: await apiHeaders(),
    signal: AbortSignal.timeout(120_000),
  });
  await requireSuccess(response, "Could not download this file.");
  // Serve even active formats as an attachment without opening a browser preview.
  const blob = new Blob([await response.blob()], { type: "application/octet-stream" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = file.filename;
  document.body.appendChild(link);
  try {
    link.click();
  } finally {
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1_000);
  }
}
