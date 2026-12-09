import { createAuthClient } from "@neon/auth";
import { BetterAuthReactAdapter } from "@neon/auth/react/adapters";
import { ApiError } from "./api-error";

const authUrl = import.meta.env.VITE_NEON_AUTH_URL;

export const authClient = authUrl
  ? createAuthClient(authUrl, { adapter: BetterAuthReactAdapter() })
  : null;

export type AuthClient = NonNullable<typeof authClient>;

export async function apiHeaders(contentType?: string): Promise<Headers> {
  const headers = new Headers();
  if (contentType) headers.set("Content-Type", contentType);
  if (authClient) {
    // A cached session can still hold an opaque token just after sign-in.
    const { data, error } = await authClient.getSession({
      fetchOptions: { headers: { "X-Force-Fetch": "true" } },
    });
    const token = data?.session.token;
    if (error || token?.split(".").length !== 3) {
      throw new ApiError("Could not verify your session. Sign in and try again.");
    }
    headers.set("Authorization", `Bearer ${token}`);
  }
  return headers;
}
