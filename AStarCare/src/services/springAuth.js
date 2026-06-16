const resolveSpringApiBase = () => {
  const configured = import.meta.env.VITE_SPRING_API_URL?.trim()
  if (configured) return configured.replace(/\/+$/, '')

  if (typeof window !== 'undefined') {
    const protocol = window.location.protocol || 'http:'
    const hostname = window.location.hostname || 'localhost'
    return `${protocol}//${hostname}:8080/api`
  }

  return 'http://localhost:8080/api'
}

const SPRING_API_BASE = resolveSpringApiBase()

const readError = async (response) => {
  const text = await response.text().catch(() => '')
  return text || `Request failed: ${response.status}`
}

const requestProfile = () => fetch(`${SPRING_API_BASE}/auth/me`, {
  credentials: 'include',
})

const refreshSession = async () => {
  const response = await fetch(`${SPRING_API_BASE}/auth/refresh`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({}),
  })

  return response.ok
}

export const fetchSpringProfile = async () => {
  let response = await requestProfile()

  if (response.status === 401 || response.status === 403) {
    const refreshed = await refreshSession().catch(() => false)
    if (!refreshed) return null
    response = await requestProfile()
  }

  if (response.status === 401 || response.status === 403) return null
  if (!response.ok) throw new Error(await readError(response))

  return response.json()
}

export const springLogout = async () => {
  const response = await fetch(`${SPRING_API_BASE}/auth/logout`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({}),
  })

  if (response.status === 401 || response.status === 403) return
  if (!response.ok) throw new Error(await readError(response))
}

export const getSpringRoleLabel = (role) => {
  switch (String(role || '').toUpperCase()) {
    case 'ADMIN':
      return 'Quản trị viên'
    case 'DOCTOR':
      return 'Bác sĩ'
    case 'PATIENT':
      return 'Bệnh nhân'
    default:
      return 'Khách'
  }
}
