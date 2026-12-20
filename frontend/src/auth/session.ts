// The console authenticates with a tenant API key. It lives in sessionStorage only
// (gone when the tab closes) and is never written to localStorage or cookies.

export interface Session {
  apiKey: string;
  operator: string;
}

const KEY = "edudesk.session";

export function loadSession(): Session | null {
  try {
    const raw = sessionStorage.getItem(KEY);
    if (!raw) return null;
    const s = JSON.parse(raw) as Partial<Session>;
    return s.apiKey && s.operator ? { apiKey: s.apiKey, operator: s.operator } : null;
  } catch {
    return null;
  }
}

export function saveSession(s: Session): void {
  sessionStorage.setItem(KEY, JSON.stringify(s));
}

export function clearSession(): void {
  sessionStorage.removeItem(KEY);
}
