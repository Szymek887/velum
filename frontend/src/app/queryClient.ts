import { QueryClient } from '@tanstack/react-query'
import { ApiError } from '../api/client'

/** Ponawiamy tylko błędy przejściowe (sieć, brama); 4xx to odpowiedź, którą trzeba pokazać. */
function shouldRetry(failureCount: number, error: unknown): boolean {
  if (!(error instanceof ApiError)) return false
  const transient = error.status === 0 || error.status === 502 || error.status === 503
  return transient && failureCount < 2
}

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: shouldRetry, refetchOnWindowFocus: false, staleTime: 5_000 },
      mutations: { retry: false },
    },
  })
}
