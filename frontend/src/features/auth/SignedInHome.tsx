import { useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { apiJsonHeaders, type AuthClient } from "@/lib/auth";
import { API_URL } from "@/lib/config";
import { HomePage } from "@/pages/home-page/HomePage";

const buttonStyle = "cursor-pointer rounded-md px-3 py-2 text-sm font-medium hover:bg-surface-subtle disabled:opacity-50";
const inputStyle = "w-full rounded-md border border-ink-secondary bg-canvas px-3 py-2";

export function SignedInHome({ client }: { client: AuthClient }) {
  const session = client.useSession();

  if (session.data?.user) {
    return <HomePage key={session.data.user.id} account={<AccountActions client={client} />} />;
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-canvas px-4 text-ink">
      {session.isPending ? <p role="status">Checking your session…</p> : <SignInForm client={client} />}
    </main>
  );
}

function SignInForm({ client }: { client: AuthClient }) {
  const [signUp, setSignUp] = useState(false);
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const email = String(fields.get("email")).trim();
    const password = String(fields.get("password"));
    setPending(true);
    setMessage("");
    try {
      const { data, error } = signUp
        ? await client.signUp.email({ name: String(fields.get("name")).trim(), email, password })
        : await client.signIn.email({ email, password });
      if (error) {
        setMessage(error.message ?? "Could not sign in.");
      } else if (signUp && !data?.token) {
        setSignUp(false);
        setMessage("Check your email to verify your account, then sign in.");
      }
    } catch {
      setMessage("Could not reach Neon Auth. Try again.");
    } finally {
      setPending(false);
    }
  }

  return (
    <form className="w-full max-w-sm space-y-4" onSubmit={submit}>
      <h1 className="text-2xl font-medium">{signUp ? "Create a z-profiler account" : "Sign in to z-profiler"}</h1>
      {signUp && (
        <label className="block space-y-1">
          <span>Name</span>
          <input className={inputStyle} name="name" autoComplete="name" required />
        </label>
      )}
      <label className="block space-y-1">
        <span>Email</span>
        <input className={inputStyle} name="email" type="email" autoComplete="email" required />
      </label>
      <label className="block space-y-1">
        <span>Password</span>
        <input className={inputStyle} name="password" type="password" minLength={signUp ? 8 : undefined}
          autoComplete={signUp ? "new-password" : "current-password"} required />
      </label>
      {message && <p role="status" className="text-sm">{message}</p>}
      <div className="flex flex-wrap gap-2">
        <button className={`${buttonStyle} border border-ink-secondary`} disabled={pending}>
          {pending ? "Please wait…" : signUp ? "Create account" : "Sign in"}
        </button>
        <button className={buttonStyle} type="button" disabled={pending} onClick={() => {
          setSignUp(!signUp);
          setMessage("");
        }}>
          {signUp ? "Back to sign in" : "Create an account"}
        </button>
      </div>
    </form>
  );
}

function AccountActions({ client }: { client: AuthClient }) {
  const fileInput = useRef<HTMLInputElement>(null);
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState(false);

  async function importPortfolio(event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = "";
    if (!file) return;
    if (file.size > 256 * 1024) {
      setMessage("Choose a portfolio JSON file up to 256 KiB.");
      return;
    }
    setMessage("");
    setPending(true);
    try {
      const body = await file.text();
      const response = await fetch(`${API_URL}/portfolio`, {
        method: "PUT",
        headers: await apiJsonHeaders(),
        body,
      });
      if (response.status === 422) {
        setMessage("Use a JSON array of up to 500 holdings with ticker, quantity, and buy_price.");
      } else if (response.status === 401) {
        setMessage("Your session expired. Sign in and try again.");
      } else {
        setMessage(response.ok ? "Portfolio imported." : "Could not import your portfolio. Try again.");
      }
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not import your portfolio.");
    } finally {
      setPending(false);
    }
  }

  async function signOut() {
    setPending(true);
    setMessage("");
    try {
      const { error } = await client.signOut();
      if (error) setMessage(error.message ?? "Could not sign out.");
    } catch {
      setMessage("Could not sign out. Try again.");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="flex flex-wrap items-center justify-end gap-2 px-6 text-ink-secondary">
      <input ref={fileInput} type="file" accept=".json,application/json" hidden onChange={importPortfolio} />
      {message && <span role="status" className="text-xs">{message}</span>}
      <button className={buttonStyle} type="button" disabled={pending} onClick={() => fileInput.current?.click()}>
        Import portfolio JSON
      </button>
      <button className={buttonStyle} type="button" disabled={pending} onClick={signOut}>
        Sign out
      </button>
    </div>
  );
}
