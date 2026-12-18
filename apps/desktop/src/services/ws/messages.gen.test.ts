// @vitest-environment node
import { readFile } from 'node:fs/promises'
import { expect, it } from 'vitest'
// @ts-expect-error -- plain JS build script, no type declarations
import { outPath, renderTypes } from '../../../scripts/gen-types.mjs'

it('messages.gen.ts matches shared/schemas (run `npm run gen:schemas` if this fails)', async () => {
  const committed = await readFile(outPath as string, 'utf8')
  expect(committed).toBe(await (renderTypes as () => Promise<string>)())
})
