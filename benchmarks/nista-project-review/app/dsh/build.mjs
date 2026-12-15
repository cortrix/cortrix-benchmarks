import { readFileSync, writeFileSync } from 'node:fs'
import { stripTypeScriptTypes } from 'node:module'

const source = new URL('./pm-tools.ts', import.meta.url)
const output = new URL('./pm-tools.mjs', import.meta.url)
writeFileSync(output, stripTypeScriptTypes(readFileSync(source, 'utf8'), { mode: 'strip' }))
