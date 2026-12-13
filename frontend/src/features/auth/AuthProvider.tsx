import { useQuery, useQueryClient } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { ApiError, UNAUTHORIZED_EVENT } from '../../api/client'
import { auth } from '../../api/endpoints'
import type { Me } from '../../api/types'

export const ME_KEY = ['me'] as const

interface AuthState {
  user: Me | null
  loading: boolean
  /** Sesja skończyła się w trakcie pracy (401 z dowolnego żądania). */
  expired: boolean
  refresh: () => Promise<void>
  logout: () => Promise<void>
}

const AuthContext = createContext<AuthState | null>(null)

async function fetchMe(): Promise<Me | null> {
  try {
    return await auth.me()
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) return null
    throw error
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const [expired, setExpired] = useState(false)
  const me = useQuery({ queryKey: ME_KEY, queryFn: fetchMe, staleTime: Infinity })

  useEffect(() => {
    const onUnauthorized = () => {
      if (queryClient.getQueryData(ME_KEY)) setExpired(true)
      // Dane innych zapytań należą do zakończonej sesji: nie mogą zostać w pamięci.
      queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== ME_KEY[0] })
      queryClient.setQueryData(ME_KEY, null)
    }
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
  }, [queryClient])

  const refresh = useCallback(async () => {
    setExpired(false)
    await queryClient.invalidateQueries({ queryKey: ME_KEY })
  }, [queryClient])

  const logout = useCallback(async () => {
    try {
      await auth.logout()
    } finally {
      // Najpierw sesja w pamięci: ``clear()`` odciąłby obserwatora ``me`` od nowej wartości
      // i ekran dalej pokazywałby zalogowanego użytkownika.
      queryClient.setQueryData(ME_KEY, null)
      queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== ME_KEY[0] })
      setExpired(false)
    }
  }, [queryClient])

  const value = useMemo<AuthState>(
    () => ({ user: me.data ?? null, loading: me.isPending, expired, refresh, logout }),
    [me.data, me.isPending, expired, refresh, logout],
  )
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthState {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth poza AuthProvider')
  return value
}
