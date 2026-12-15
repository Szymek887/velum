import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { ApiError, apiFetch, UNAUTHORIZED_EVENT } from '../api/client'
import type { Me } from '../api/types'
import { AuthContext, ME_KEY, type AuthState, type AuthStatus } from './context'

async function fetchMe(): Promise<Me | null> {
  try {
    return await apiFetch<Me>('/api/auth/me')
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) return null
    throw error
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const client = useQueryClient()
  const query = useQuery({ queryKey: ME_KEY, queryFn: fetchMe, staleTime: Infinity })
  const [expired, setExpired] = useState(false)

  const forget = useCallback(() => {
    // Dane zadań i przeglądu nie mogą zostać w pamięci karty po końcu sesji.
    client.removeQueries({ predicate: (q) => q.queryKey[0] !== ME_KEY[0] })
    client.setQueryData(ME_KEY, null)
  }, [client])

  useEffect(() => {
    const onUnauthorized = () => {
      if (client.getQueryData(ME_KEY)) setExpired(true)
      forget()
    }
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
  }, [client, forget])

  const refresh = useCallback(async () => {
    const me = await client.fetchQuery({ queryKey: ME_KEY, queryFn: fetchMe, staleTime: 0 })
    if (me) setExpired(false)
  }, [client])

  const logout = useCallback(async () => {
    try {
      await apiFetch('/api/auth/logout', { method: 'POST' })
    } catch {
      // Sesja i tak jest porzucana po stronie przeglądarki; serwer wygasi ją sam.
    } finally {
      setExpired(false)
      forget()
    }
  }, [forget])

  const value = useMemo<AuthState>(() => {
    let status: AuthStatus = 'anonymous'
    if (query.isPending) status = 'loading'
    else if (query.isError) status = 'error'
    else if (query.data) status = 'authenticated'
    return { me: query.data ?? null, status, expired, refresh, logout }
  }, [query.isPending, query.isError, query.data, expired, refresh, logout])

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

