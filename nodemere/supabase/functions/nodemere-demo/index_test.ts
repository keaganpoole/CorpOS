import { handle } from './handler.ts'

Deno.test('loopback streamable HTTP handshake and authenticated readiness', async () => {
  const server = Deno.serve(
    { hostname: '127.0.0.1', port: 0, onListen() {} },
    (request) =>
      handle(request, (_path, init) => {
        check(new Headers(init?.headers).get('Authorization') === 'Bearer local-only')
        return Promise.resolve(Response.json({ stage: 'blocked' }))
      }),
  )
  try {
    const call = async (method: string, params: object) => {
      const response = await fetch(
        'http://127.0.0.1:' + server.addr.port + '/functions/v1/nodemere-demo',
        {
          method: 'POST',
          headers: {
            Authorization: 'Bearer local-only',
            'Content-Type': 'application/json',
            Accept: 'application/json, text/event-stream',
          },
          body: JSON.stringify({ jsonrpc: '2.0', id: 1, method, params }),
        },
      )
      const body = await response.text()
      check(response.ok, body)
      return JSON.parse(body.match(/^data: (.+)$/m)?.[1] ?? body).result
    }
    const init = await call('initialize', {
      protocolVersion: '2025-11-25',
      capabilities: {},
      clientInfo: { name: 'local', version: '1' },
    })
    check(init.serverInfo.name === 'nodemere-demo')
    const output = await call('tools/call', { name: 'demo_readiness', arguments: {} })
    check(JSON.parse(output.content[0].text).stage === 'blocked')
  } finally {
    await server.shutdown()
  }
})

function check(value: unknown, message = 'unexpected value'): asserts value {
  if (!value) throw new Error(message)
}

const url = 'https://grpgmhhtmfiwukncucaq.supabase.co/functions/v1/nodemere-demo'
const revision = '17e9fb66-3b02-407b-897c-fcc84f8448dd'
const rejectNetwork = () => {
  throw new Error('unexpected network call')
}

async function rpc(method: string, params: object, send: typeof fetch = rejectNetwork, auth = true) {
  const response = await handle(
    new Request(url, {
      method: 'POST',
      headers: {
        Accept: 'application/json, text/event-stream',
        'Content-Type': 'application/json',
        ...(auth ? { Authorization: 'Bearer synthetic' } : {}),
      },
      body: JSON.stringify({ jsonrpc: '2.0', id: 1, method, params }),
    }),
    send,
  )
  const text = await response.text()
  check(response.status === 200, text.slice(0, 320))
  check(response.headers.get('cache-control') === 'private, no-store')
  const data = JSON.parse(text.match(/^data: (.+)$/m)?.[1] ?? text)
  check(data.result || data.error, text.slice(0, 240))
  return data
}

Deno.test('OAuth discovery and CORS preflight', async () => {
  const metadata = await handle(new Request(url + '/oauth-protected-resource'), rejectNetwork)
  const body = await metadata.json()
  check(
    body.resource === url && body.authorization_servers[0] === url.split('/functions/')[0] + '/auth/v1',
  )
  check((await handle(new Request(url, { method: 'OPTIONS' }))).status === 204)
  check((await handle(new Request(url, { method: 'PUT' }))).status === 405)
})

Deno.test('only ten preparation tools, all advertise OAuth', async () => {
  const { result } = await rpc('tools/list', {}, rejectNetwork, false)
  check(result.tools.length === 10)
  for (const tool of result.tools) {
    check(
      tool.securitySchemes[0].type === 'oauth2' && tool._meta.securitySchemes[0].scopes[0] === 'email',
    )
    check(
      /^demo_(readiness|contacts|research|inspect|mini_preview|preview|apply|receptionists_catalog|receptionists_status|receptionists_prepare)$/
        .test(tool.name),
    )
    check(tool.inputSchema.additionalProperties === false)
  }
})

Deno.test('all ten routes pass only the validated input and bearer to the fixed backend', async () => {
  for (
    const [name, args] of Object.entries({
      readiness: {},
      contacts: { revision, phone: "(207) 555-0123", email: "rep@example.org", escalation_phone: "2075550199" },
      research: {
        revision,
        target: {
          name: "Judy's",
          supplied: [{ area: 'staff', entity: 'Lee', field: 'name', value: 'Lee' }],
        },
      },
      inspect: { revision, section: 'facts', offset: 12 },
      mini_preview: { revision, review: { choices: [{ fact: 1, option: 0 }], allow_fiction: true },
        crm_overrides: { fields: [{ field_key: 'custom_goal', label: 'Guest goals' }], notes: [{ ref: 'client-1', notes: 'Prefers a quiet visit.' }] } },
      preview: { revision, review: { choices: [{ fact: 1, option: 0 }], allow_fiction: true },
        crm_overrides: { notes: [{ ref: 'client-1', notes: 'Prefers a quiet visit.' }] } },
      apply: { revision, confirm: true },
      receptionists_catalog: { revision, offset: 25 },
      receptionists_status: { revision },
      receptionists_prepare: { revision, confirm: true },
    })
  ) {
    let sent = 0
    const { result } = await rpc(
      'tools/call',
      { name: 'demo_' + name, arguments: args },
      (path, init) => {
        check(path === 'https://nodemere-backend.onrender.com/api/demo/preparation/' + (name === 'mini_preview' ? 'mini-preview' : name))
        check(
          init?.redirect === 'error' && init.method === 'POST' &&
            new Headers(init.headers).get('Authorization') === 'Bearer synthetic',
        )
        const posted = JSON.parse(init.body as string)
        check(Object.keys(posted).length === Object.keys(args).length)
        check(
          Object.entries(args).every(([key, v]) => JSON.stringify(posted[key]) === JSON.stringify(v)),
        )
        sent++
        return Promise.resolve(Response.json({ stage: 'tested' }))
      },
    )
    check(!result.isError && sent === 1 && JSON.parse(result.content[0].text).stage === 'tested', name)
  }
})

Deno.test('missing and expired sessions challenge without leaking upstream details', async () => {
  for (const auth of [false, true]) {
    let sent = 0
    const { result } = await rpc('tools/call', { name: 'demo_readiness', arguments: {} }, () => {
      sent++
      return Promise.resolve(Response.json({ detail: 'sensitive' }, { status: 401 }))
    }, auth)
    check(
      sent === Number(auth) && result.isError && result._meta['mcp/www_authenticate'][0].includes(url),
    )
    check(!JSON.stringify(result).includes('sensitive'))
  }
})

Deno.test('reject injected ownership and unconfirmed writes before fetch', async () => {
  for (
    const [name, args] of [
      ['demo_contacts', { revision, phone: '2075550123' }],
      ['demo_contacts', { revision, phone: '2075550123', email: 'rep@example.org' }],
      ['demo_contacts', { revision, phone: '2075550123', email: 'bad' }],
      ['demo_contacts', { revision, phone: '123', email: 'rep@example.org' }],
      ['demo_apply', { revision, confirm: false }],
      ['demo_apply', { revision, confirm: true, workspace: 2 }],
      ['demo_research', { revision, target: { name: 'A', business_id: 3 } }],
      ['demo_reset', {}],
    ]
  ) {
    let sent = false
    const data = await rpc('tools/call', { name, arguments: args }, () => {
      sent = true
      return rejectNetwork()
    })
    check(!sent && (data.error || data.result.isError))
  }
})

Deno.test('bounded errors and recovery from unavailable responses', async () => {
  for (
    const send of [
      rejectNetwork,
      () => Promise.resolve(Response.json({ detail: 'sensitive' }, { status: 503 })),
    ]
  ) {
    const { result } = await rpc('tools/call', { name: 'demo_readiness', arguments: {} }, send)
    check(result.isError && !JSON.stringify(result).includes('sensitive'))
  }
})
