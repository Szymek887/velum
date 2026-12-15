import { axe } from 'vitest-axe'
import { expect } from 'vitest'

/** Naruszenia WCAG 2.1 A i AA w drzewie DOM (NF-16). Kontrast sprawdzają testy w przeglądarce. */
export async function expectNoAxeViolations(container: Element) {
  const results = await axe(container, {
    runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] },
    rules: { 'color-contrast': { enabled: false } },
  })
  const found = results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)
  expect(found).toEqual([])
}
