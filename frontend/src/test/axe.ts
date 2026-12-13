import axe from 'axe-core'
import { expect } from 'vitest'

/**
 * Sprawdza fragment strony regułami WCAG 2.1 A i AA (NF-16).
 * Kontrast kolorów sprawdza Playwright w prawdziwej przeglądarce (jsdom nie liczy stylów),
 * a pary kolorów z ``tokens.css`` są policzone w planie M6.
 */
export async function expectNoAxeViolations(container: Element): Promise<void> {
  const results = await axe.run(container, {
    runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] },
    rules: { 'color-contrast': { enabled: false } },
  })
  const summary = results.violations.map(
    (v) => `${v.id}: ${v.help} → ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`,
  )
  expect(summary).toEqual([])
}
