import type { SpringUserProfile } from "./types";

function resolveSpringApiBase() {
  const configured = import.meta.env.VITE_SPRING_API_URL?.trim();
  if (configured) {
    return configured.replace(/\/+$/, "");
  }

  if (typeof window !== "undefined") {
    const protocol = window.location.protocol || "http:";
    const hostname = window.location.hostname || "localhost";
    return `${protocol}//${hostname}:8080/api`;
  }

  return "http://localhost:8080/api";
}

const SPRING_API_BASE = resolveSpringApiBase();

async function readErrorMessage(res: Response) {
  try {
    const text = await res.text();
    return text || `Request failed: ${res.status}`;
  } catch {
    return `Request failed: ${res.status}`;
  }
}

async function requestSpringProfile(): Promise<Response> {
  return fetch(`${SPRING_API_BASE}/auth/me`, {
    credentials: "include",
  });
}

async function refreshSpringSession(): Promise<boolean> {
  const res = await fetch(`${SPRING_API_BASE}/auth/refresh`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({}),
  });

  return res.ok;
}

export async function fetchSpringProfile(): Promise<SpringUserProfile | null> {
  let res = await requestSpringProfile();

  if (res.status === 401 || res.status === 403) {
    const refreshed = await refreshSpringSession().catch(() => false);
    if (!refreshed) {
      return null;
    }
    res = await requestSpringProfile();
  }

  if (res.status === 401 || res.status === 403) {
    return null;
  }

  if (!res.ok) {
    throw new Error(await readErrorMessage(res));
  }

  return res.json();
}

export async function springLogout(): Promise<void> {
  const res = await fetch(`${SPRING_API_BASE}/auth/logout`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({}),
  });

  if (res.status === 401 || res.status === 403) {
    return;
  }

  if (!res.ok) {
    throw new Error(await readErrorMessage(res));
  }
}

export function getSpringRoleLabel(role?: string | null) {
  switch ((role || "").toUpperCase()) {
    case "ADMIN":
      return "Quản trị viên";
    case "DOCTOR":
      return "Bác sĩ";
    case "PATIENT":
      return "Bệnh nhân";
    default:
      return "Khách";
  }
}
