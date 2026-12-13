import { lazy } from 'react'
import type { RouteObject } from 'react-router'
import { T } from '../teksty'

const UiGallery = lazy(() => import('../features/dev/UiGallery'))

function Placeholder({ title }: { title: string }) {
  return (
    <main id="tresc">
      <h1>{title}</h1>
    </main>
  )
}

const devRoutes: RouteObject[] = import.meta.env.DEV ? [{ path: '/_ui', element: <UiGallery /> }] : []

export const routes: RouteObject[] = [
  { path: '/', element: <Placeholder title="Velum" /> },
  ...devRoutes,
  { path: '*', element: <Placeholder title={T.notFound} /> },
]
