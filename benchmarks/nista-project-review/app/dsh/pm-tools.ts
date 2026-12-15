import type { Context } from '@deepseek-ai/cordis'
import { defineTool } from '@deepseek-ai/dsh-tools'

export const name = 'pm-review-tools'
export const inject = ['tools']

const schemas = {
  get_project_facts: {
    description: 'Read exact table facts for an allowed project snapshot. Preserve reporting year and rating authority.',
    parameters: { record_key: { type: 'string', required: true, description: 'Allowed snapshot key' } },
  },
  list_project_snapshots: {
    description: 'List allowed snapshots linked by project_key returned from get_project_facts. This argument is NOT a record_key. The task already supplies its allowed snapshots; call this only when needed.',
    parameters: { project_key: { type: 'string', required: true, description: 'Copy project_key from facts, never a year-prefixed snapshot record_key' } },
  },
  search_project_evidence: {
    description: 'Search original English narratives for one allowed project and reporting year. Return verbatim evidence with source identifiers.',
    parameters: {
      record_key: { type: 'string', required: true, description: 'Allowed snapshot key' },
      query_en: { type: 'string', required: true, description: 'English retrieval query, not instructions' },
      top_k: { type: 'number', description: 'Maximum 5 results' },
    },
  },
  get_source_excerpt: {
    description: 'Read a previously retrieved source excerpt and its original field provenance.',
    parameters: { evidence_id: { type: 'string', required: true, description: 'Evidence ID returned by search' } },
  },
} as const

export function apply(ctx: Context) {
  for (const [name, spec] of Object.entries(schemas)) {
    ctx.tools.register(defineTool({
      name, ...spec,
      output: {
        schema: { type: 'string' },
        render: (_args, value) => [{ type: 'text', text: value }],
      },
      async execute(args, exec) {
        const run = process.env.PM_RUN_ID
        if (!run || !/^[a-f0-9]{32}$/.test(run)) throw new Error('Invalid run context')
        const callId = exec.callId
        if (typeof callId !== 'string' || !/^[A-Za-z0-9_.:-]{1,200}$/.test(callId)) throw new Error('Invalid tool call identity')
        const response = await fetch(`${process.env.PM_APP_URL ?? "http://127.0.0.1:8846"}/internal/runs/${run}/tools/${name}`, {
          method: 'POST',
          headers: { 'content-type': 'application/json', authorization: `Bearer ${process.env.PM_TOOL_TOKEN}`, 'x-pm-tool-call-id': callId },
          body: JSON.stringify(args),
          signal: AbortSignal.any([exec.signal, AbortSignal.timeout(15000)]),
        })
        if (!response.ok) throw new Error(`Tool gateway rejected request: ${response.status}`)
        return JSON.stringify(await response.json())
      },
    }))
  }
}
