import { createContext, useContext } from 'react'
import type { Me } from '../api/types'

export type AuthStatus = 'loading' | 'anonymous' | 'authenticated' | 'error'

export interface AuthState {
  me: Me | null
  status: AuthStatus
  /** Sesja wygasła w trakcie pracy (401 z API), a nie została zakończona przyciskiem. */
  expired: boolean
  /** Ponowne pobranie sesji (np. po zakończeniu logowania). */
  refresh: () => Promise<void>
  logout: () => Promise<void>
}

export const AuthContext = createContext<AuthState | null>(null)
export const ME_KEY = ['me'] as const

export function useAuth(): AuthState {
  const state = useContext(AuthContext)
  if (!state) throw new Error('useAuth poza AuthProvider')
  return state
}
