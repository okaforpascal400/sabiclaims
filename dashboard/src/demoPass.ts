// The demo pass the backend issues a visitor to the live site, which signs them in
// as the view-only Guest Reviewer until it expires, with no Supabase session. It
// is kept in this browser, and dropped when it expires, which signs the visitor
// out.

export interface DemoPass {
  token: string;
  expires_at: string;
}

export const STORED_AS = "undercover-demo-pass";
const listeners = new Set<() => void>();
let expiry: ReturnType<typeof setTimeout> | undefined;

function stored(): DemoPass | undefined {
  const text = localStorage.getItem(STORED_AS);
  if (text === null) return undefined;
  try {
    const pass = JSON.parse(text) as Partial<DemoPass>;
    if (typeof pass.token === "string" && typeof pass.expires_at === "string")
      return { token: pass.token, expires_at: pass.expires_at };
  } catch (error) {
    // A pass that can't be read is no pass: the visitor signs in again.
    console.warn("The stored demo pass can't be read", error);
  }
  localStorage.removeItem(STORED_AS);
  return undefined;
}

function tell() {
  for (const listener of listeners) listener();
}

// Drops the pass when it expires, while anything follows it.
function watchExpiry() {
  clearTimeout(expiry);
  const pass = stored();
  if (!pass || listeners.size === 0) return;
  const left = Date.parse(pass.expires_at) - Date.now();
  expiry = setTimeout(dropPass, Math.max(0, left));
}

// The pass's token while it lasts, or nothing.
export function currentPass(): string | undefined {
  const pass = stored();
  if (!pass) return undefined;
  // A pass whose expiry can't be read has expired.
  const ends = Date.parse(pass.expires_at);
  if (Number.isNaN(ends) || ends <= Date.now()) {
    dropPass();
    return undefined;
  }
  return pass.token;
}

export function savePass(pass: DemoPass): void {
  localStorage.setItem(STORED_AS, JSON.stringify(pass));
  watchExpiry();
  tell();
}

export function dropPass(): void {
  clearTimeout(expiry);
  if (localStorage.getItem(STORED_AS) === null) return;
  localStorage.removeItem(STORED_AS);
  tell();
}

// A pass saved or dropped in another tab of this browser.
function changedElsewhere(event: StorageEvent) {
  if (event.key !== STORED_AS && event.key !== null) return;
  watchExpiry();
  tell();
}

// Calls the listener each time a pass is saved, dropped or expires, here or in
// another tab, until the function it returns is called.
export function followPass(listener: () => void): () => void {
  if (listeners.size === 0)
    window.addEventListener("storage", changedElsewhere);
  listeners.add(listener);
  watchExpiry();
  return () => {
    listeners.delete(listener);
    if (listeners.size > 0) return;
    clearTimeout(expiry);
    window.removeEventListener("storage", changedElsewhere);
  };
}
