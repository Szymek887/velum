import type { RouteObject } from 'react-router'
import { T } from '../teksty'

function Placeholder({ title }: { title: string }) {
  return (
    <main id="tresc">
      <h1>{title}</h1>
    </main>
  )
}

export const routes: RouteObject[] = [
  { path: '/', element: <Placeholder title="Velum" /> },
  { path: '*', element: <Placeholder title={T.notFound} /> },
]
