import { useCallback, useEffect, useRef, useState } from "react"
import {
  Alert, AlertDescription, AlertTitle, Badge, Button, Card, CardContent, CardDescription, CardFooter,
  CardHeader, CardTitle, Checkbox, CodeBlock, Empty, EmptyDescription, EmptyHeader, EmptyTitle, Field, FieldDescription,
  FieldGroup, FieldLabel, Grid, GridItem, Input, Page, PageHeader, Progress, Section, Select, SelectContent,
  SelectItem, SelectTrigger, SelectValue, Sheet, SheetBody, SheetContent, SheetDescription, SheetHeader,
  SheetTitle, Stack, Switch, Table, TableBody, TableCell, TableHead, TableHeader, TableRow, Textarea,
} from "@coditas-ai/sunset-ui"

const ANSI = /\x1b\[[0-9;]*m/g

async function api(path, options) {
  const res = await fetch(`/api${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  })
  const body = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${res.status})`)
  return body
}

// Polls a log endpoint and appends new text
function useLog(path) {
  const [text, setText] = useState("")
  const [info, setInfo] = useState(null)
  const offset = useRef(0)
  useEffect(() => {
    setText("")
    offset.current = 0
    if (!path) return
    let stop = false
    const tick = async () => {
      try {
        const r = await api(`${path}?offset=${offset.current}`)
        offset.current = r.offset
        if (r.text) setText((t) => (t + r.text.replace(ANSI, "")).slice(-60000))
        setInfo(r)
        if (!r.running) stop = true
      } catch {
        stop = true
      }
      if (!stop) timer = setTimeout(tick, 2000)
    }
    let timer = setTimeout(tick, 0)
    return () => { stop = true; clearTimeout(timer) }
  }, [path])
  return { text, info }
}

function statusBadge(status) {
  const variant = status === "delivered" || status === "completed" || status === "complete"
    ? "default" : status === "failed" || status === "blocked" ? "destructive" : "secondary"
  return <Badge variant={variant}>{status || "unknown"}</Badge>
}

function Settings({ models, model, setModel, apiKey, setApiKey, serverKeySet, push, setPush, existing, setExisting, target }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Settings</CardTitle>
        <CardDescription>Model and key used for the next build.</CardDescription>
      </CardHeader>
      <CardContent>
        <FieldGroup>
          <Field>
            <FieldLabel htmlFor="model">Model</FieldLabel>
            <Select value={model} onValueChange={setModel}>
              <SelectTrigger id="model" fullWidth aria-label="Model">
                <SelectValue placeholder="Choose a model" />
              </SelectTrigger>
              <SelectContent>
                {models.map((m) => <SelectItem key={m} value={m}>{m}</SelectItem>)}
              </SelectContent>
            </Select>
          </Field>
          <Field>
            <FieldLabel htmlFor="api-key">API key</FieldLabel>
            <Input id="api-key" type="password" autoComplete="off" value={apiKey}
              onChange={(e) => setApiKey(e.target.value)} placeholder="nvapi-..." />
            <FieldDescription>
              {serverKeySet[model] ? "Leave empty to use the key saved on the server for this provider." : "Required: no key for this provider is saved on the server."}
            </FieldDescription>
          </Field>
          <Field orientation="horizontal">
            <Checkbox id="existing" checked={existing} disabled={!target.configured}
              onCheckedChange={(v) => setExisting(v === true)} />
            <FieldLabel htmlFor="existing">
              Build on the existing repo{target.configured ? ` (${target.name})` : ""}
            </FieldLabel>
          </Field>
          <FieldDescription>
            {target.configured
              ? `Builds the feature inside ${target.path} and pushes to ${target.origin} (${target.branch}).`
              : "No existing repo configured (FACTORY_TARGET_REPO in .env)."}
          </FieldDescription>
          {!existing && (
            <Field orientation="horizontal">
              <Switch id="push" checked={push} onCheckedChange={setPush} />
              <FieldLabel htmlFor="push">Create GitHub repo and push</FieldLabel>
            </Field>
          )}
        </FieldGroup>
      </CardContent>
    </Card>
  )
}

function NewBuild({ onStart, busy, error }) {
  const [problem, setProblem] = useState("")
  return (
    <Card as="form" onSubmit={(e) => { e.preventDefault(); onStart(problem) }}>
      <CardHeader>
        <CardTitle>New build</CardTitle>
        <CardDescription>Describe what to build. The factory runs the whole lifecycle on its own.</CardDescription>
      </CardHeader>
      <CardContent>
        <Stack gap={3}>
          <Field>
            <FieldLabel htmlFor="problem">Problem statement</FieldLabel>
            <Textarea id="problem" value={problem} onChange={(e) => setProblem(e.target.value)}
              placeholder="Build a ..." maxHeight={320} />
          </Field>
          {error && (
            <Alert variant="destructive">
              <AlertTitle>Build not started</AlertTitle>
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}
        </Stack>
      </CardContent>
      <CardFooter>
        <Button type="submit" disabled={busy || problem.trim().length < 5}>
          {busy ? "Starting..." : "Build"}
        </Button>
      </CardFooter>
    </Card>
  )
}

function CurrentBuild({ buildId }) {
  const { text, info } = useLog(buildId ? `/builds/${buildId}/log` : null)
  if (!buildId) return null
  return (
    <Card>
      <CardHeader>
        <CardTitle>Current build</CardTitle>
        <CardDescription>
          {info?.project_id ? `Project ${info.project_id}` : "Waiting for the project id"}
          {" · "}
          {info ? (info.running ? "running" : `finished (exit ${info.exit_code})`) : "starting"}
        </CardDescription>
      </CardHeader>
      <CardContent>
        <CodeBlock maxHeight={360}>{text || "Waiting for output..."}</CodeBlock>
      </CardContent>
    </Card>
  )
}

function Projects({ projects, onOpen }) {
  return (
    <Section title="Projects">
      <Card>
        <CardHeader>
          <CardDescription>
            To give a project a new instruction at any time (while it builds or after delivery),
            click its row and use "New instruction for this project".
          </CardDescription>
        </CardHeader>
        <CardContent>
          {projects.length === 0 ? (
            <Empty>
              <EmptyHeader>
                <EmptyTitle>No projects yet</EmptyTitle>
                <EmptyDescription>Start a build above.</EmptyDescription>
              </EmptyHeader>
            </Empty>
          ) : (
            <Table bleed>
              <TableHeader>
                <TableRow>
                  <TableHead>Project</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Phase</TableHead>
                  <TableHead>Tasks</TableHead>
                  <TableHead>Updated</TableHead>
                  <TableHead />
                </TableRow>
              </TableHeader>
              <TableBody>
                {projects.map((p) => (
                  <TableRow key={p.project_id}>
                    <TableCell>{p.name}<br /><small>{p.project_id}</small></TableCell>
                    <TableCell>{statusBadge(p.status)}</TableCell>
                    <TableCell>{p.current_phase}</TableCell>
                    <TableCell>{p.tasks_done}/{p.tasks_total}</TableCell>
                    <TableCell>{(p.updated_at || "").slice(0, 16).replace("T", " ")}</TableCell>
                    <TableCell>
                      <Button variant="ghost" size="small" onClick={() => onOpen(p.project_id)}>Details</Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </Section>
  )
}

function AppControl({ projectId }) {
  const [state, setState] = useState({ running: false })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  useEffect(() => {
    if (projectId) api(`/projects/${projectId}/app`).then(setState).catch(() => {})
  }, [projectId])
  const call = async (action) => {
    setBusy(true); setError("")
    try { setState(await api(`/projects/${projectId}/app/${action}`, { method: "POST" })) }
    catch (e) { setError(e.message) } finally { setBusy(false) }
  }
  return (
    <Stack gap={2}>
      <strong>App</strong>
      {state.running ? (
        <Stack direction="row" wrap gap={2}>
          <Button href={state.url} target="_blank">Open {state.url}</Button>
          <Button variant="secondary" onClick={() => call("stop")} disabled={busy}>Stop</Button>
        </Stack>
      ) : (
        <div><Button onClick={() => call("start")} disabled={busy}>{busy ? "Starting..." : "Start app"}</Button></div>
      )}
      {error && <Alert variant="destructive"><AlertTitle>App did not start</AlertTitle><AlertDescription>{error}</AlertDescription></Alert>}
    </Stack>
  )
}

function ProjectDetail({ projectId, onClose, onChange }) {
  const [detail, setDetail] = useState(null)
  const [error, setError] = useState("")
  const [change, setChange] = useState("")
  const [changeMsg, setChangeMsg] = useState("")
  const { text } = useLog(projectId ? `/projects/${projectId}/log` : null)

  useEffect(() => {
    if (!projectId) return
    setDetail(null); setError(""); setChangeMsg("")
    api(`/projects/${projectId}`).then(setDetail).catch((e) => setError(e.message))
  }, [projectId])

  const tasks = detail?.tasks || []
  const done = tasks.filter((t) => t.status === "complete").length
  return (
    <Sheet open={!!projectId} onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="right">
        <SheetHeader>
          <SheetTitle>{detail?.project.name || projectId}</SheetTitle>
          <SheetDescription>{detail ? `${detail.project.status} · ${detail.project.current_phase}` : "Loading"}</SheetDescription>
        </SheetHeader>
        <SheetBody>
          <Stack gap={4}>
            {error && <Alert variant="destructive"><AlertTitle>Could not load</AlertTitle><AlertDescription>{error}</AlertDescription></Alert>}
            {detail && (
              <>
                <AppControl projectId={projectId} />
                <form onSubmit={async (e) => {
                  e.preventDefault()
                  try { await onChange(projectId, change); setChange(""); setChangeMsg("Sent. The factory adds it to the requirements and builds it; track it below.") }
                  catch (err) { setChangeMsg(err.message) }
                }}>
                  <Stack gap={2}>
                    <Field>
                      <FieldLabel htmlFor="change">New instruction for this project</FieldLabel>
                      <FieldDescription>
                        Add or change something at any time, even while it is building or after delivery.
                        Finished work is kept; the factory adds requirements and tasks for this instruction,
                        then reviews, tests and validates again. Example: "Add a dark mode toggle in the header".
                      </FieldDescription>
                      <Textarea id="change" value={change} onChange={(e) => setChange(e.target.value)} maxHeight={200} />
                    </Field>
                    {changeMsg && <span>{changeMsg}</span>}
                    <div><Button type="submit" disabled={change.trim().length < 5}>Send instruction</Button></div>
                  </Stack>
                </form>
                <Stack gap={2}>
                  <strong>Tasks: {done}/{tasks.length}</strong>
                  <Progress value={tasks.length ? (done / tasks.length) * 100 : 0} aria-label="Task progress" />
                </Stack>
                <Stack gap={2}>
                  <strong>Phases</strong>
                  <Stack direction="row" wrap gap={2}>
                    {detail.phases.map((ph) => <Badge key={ph.phase} variant={ph.status === "completed" ? "default" : "secondary"}>{ph.phase}: {ph.status}</Badge>)}
                  </Stack>
                </Stack>
                <Stack gap={2}>
                  <strong>Quality gates</strong>
                  {detail.quality_gates.length === 0 ? <span>None recorded</span> : (
                    <Stack direction="row" wrap gap={2}>
                      {detail.quality_gates.map((g, i) => <Badge key={i} variant={g.passed ? "default" : "destructive"}>{g.gate || g.phase}</Badge>)}
                    </Stack>
                  )}
                </Stack>
                <Stack gap={2}>
                  <strong>Tests</strong>
                  {detail.tests.length === 0 ? <span>None recorded</span> : detail.tests.map((t) => (
                    <span key={t.result_id}>{t.suite}: {t.passed} passed, {t.failed} failed</span>
                  ))}
                </Stack>
                {text && <Stack gap={2}><strong>Live log</strong><CodeBlock maxHeight={280}>{text}</CodeBlock></Stack>}
                {detail.delivery && <Stack gap={2}><strong>Final report</strong><CodeBlock maxHeight={280}>{JSON.stringify(detail.delivery, null, 2)}</CodeBlock></Stack>}
                <Stack gap={2}>
                  <strong>Instructions given during the run</strong>
                  {(detail.changes || []).length === 0 ? <span>None yet</span> : detail.changes.map((c) => (
                    <Stack key={c.change_id} direction="row" gap={2}>
                      <Badge variant={c.status === "done" ? "default" : "secondary"}>{c.change_id} · {c.status === "done" ? "done" : "in progress"}</Badge>
                      <span>{c.description.length > 140 ? c.description.slice(0, 140) + "..." : c.description}</span>
                    </Stack>
                  ))}
                </Stack>
              </>
            )}
          </Stack>
        </SheetBody>
      </SheetContent>
    </Sheet>
  )
}

export default function App() {
  const [models, setModels] = useState([])
  const [model, setModel] = useState("")
  const [serverKeySet, setServerKeySet] = useState({})
  const [apiKey, setApiKey] = useState("")
  const [existing, setExisting] = useState(false)
  const [target, setTarget] = useState({ configured: false })
  const [push, setPush] = useState(false)
  const [projects, setProjects] = useState([])
  const [buildId, setBuildId] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [openId, setOpenId] = useState(null)
  const [loadError, setLoadError] = useState("")

  const refresh = useCallback(() => {
    api("/projects").then((p) => { setProjects(p); setLoadError("") }).catch((e) => setLoadError(e.message))
  }, [])

  useEffect(() => {
    api("/models").then((m) => { setModels(m.models); setModel(m.default); setServerKeySet(m.server_key_set) })
    api("/target").then(setTarget).catch(() => {})
      .catch((e) => setLoadError(e.message))
    refresh()
    const t = setInterval(refresh, 5000)
    return () => clearInterval(t)
  }, [refresh])

  const startBuild = async (problem) => {
    setBusy(true); setError("")
    try {
      const r = await api("/builds", { method: "POST", body: JSON.stringify({ problem, model, api_key: apiKey || null, push, existing_repo: existing }) })
      setBuildId(r.build_id)
    } catch (e) { setError(e.message) } finally { setBusy(false) }
  }

  const sendChange = (projectId, request) =>
    api(`/projects/${projectId}/change`, { method: "POST", body: JSON.stringify({ request, model, api_key: apiKey || null, push }) })

  return (
    <Page padded width="wide">
      <PageHeader title="AI Software Factory" description="Give the factory a problem statement; it plans, builds, tests and validates the software." />
      {loadError && (
        <Alert variant="destructive">
          <AlertTitle>API not reachable</AlertTitle>
          <AlertDescription>{loadError}</AlertDescription>
        </Alert>
      )}
      <Grid>
        <GridItem span={4}>
          <Settings models={models} model={model} setModel={setModel} apiKey={apiKey} setApiKey={setApiKey} serverKeySet={serverKeySet} push={push} setPush={setPush} existing={existing} setExisting={setExisting} target={target} />
        </GridItem>
        <GridItem span={8}>
          <NewBuild onStart={startBuild} busy={busy} error={error} />
        </GridItem>
      </Grid>
      <CurrentBuild buildId={buildId} />
      <Projects projects={projects} onOpen={setOpenId} />
      <ProjectDetail projectId={openId} onClose={() => setOpenId(null)} onChange={sendChange} />
    </Page>
  )
}
