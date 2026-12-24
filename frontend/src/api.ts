let sessionToken = localStorage.getItem("tn_token") || "";
let onLockedCallback: (() => void) | null = null;

export function setToken(tok: string) {
  sessionToken = tok;
  if (tok) localStorage.setItem("tn_token", tok);
  else localStorage.removeItem("tn_token");
}

export function getToken(): string {
  return sessionToken;
}

export function setOnLockedHandler(cb: () => void) {
  onLockedCallback = cb;
}

export async function apiFetch<T = any>(path: string, options: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = {
    ...(options.headers as Record<string, string>),
  };
  if (sessionToken) headers["Authorization"] = `Bearer ${sessionToken}`;
  if (!(options.body instanceof FormData) && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }

  const res = await fetch(path, { ...options, headers, credentials: "include" });
  if (res.status === 423) {
    if (onLockedCallback) onLockedCallback();
    throw new Error("Application locked due to inactivity.");
  }
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      if (data?.detail) detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {}
    throw new Error(detail);
  }
  return res.json();
}

export async function downloadWithAuth(path: string, filename: string) {
  const headers: Record<string, string> = {};
  if (sessionToken) headers["Authorization"] = `Bearer ${sessionToken}`;
  const res = await fetch(path, { headers, credentials: "include" });
  if (!res.ok) throw new Error(`Download failed (HTTP ${res.status})`);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
