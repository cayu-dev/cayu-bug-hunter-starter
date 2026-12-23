import { type InfiniteData, useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import * as React from "react";
import { Navigate } from "react-router";
import { z } from "zod";
import { isApiError, type Requester, queryContentProps, watchInterval } from "@kit/data";
import { Bug01Icon } from "@kit/icons";
import { AppPageHeader, AppPageSection, AppPageTitle } from "@kit/layouts/app";
import { AsyncContent, useAction } from "@kit/patterns";
import { Alert, AlertDescription, AlertTitle, Button, Card, CardContent, CardDescription, CardHeader, CardTitle, defineStatuses } from "@kit/ui";
import type { AppArea } from "../app/area";
import { useAreaApi, useWhoami } from "../app/services";

const step = z.object({ file: z.string(), line: z.number(), code: z.string(), what: z.string() });
const claim = z.object({
  title: z.string(),
  file: z.string(),
  line: z.number(),
  happens: z.string(),
  expected: z.string(),
  status: z.string(),
  reason: z.string(),
  not_proposed: z.string().optional(),
  proof: z
    .object({ ran: z.boolean(), path: z.array(step), script: z.string().optional(), output: z.string().optional(), not_run: z.string().optional() })
    .optional(),
  answer: z.object({ status: z.string(), reason: z.string().nullable(), issue: z.string().nullable(), refusal: z.string().nullable() }).nullish(),
});
type Claim = z.infer<typeof claim>;
const hunt = z.object({
  id: z.string(),
  at: z.string(),
  repository: z.string(),
  commit: z.string(),
  sample: z.boolean(),
  folder: z.string().nullable(),
  no_source: z.boolean(),
  read: z.string().nullable(),
  problem: z.string().nullable(),
  not_asked_again: z.string().nullable(),
  claims: z.array(claim),
  left_out: z.array(z.string()),
  waiting: z.array(z.string()),
  example: z.object({ how: z.string(), folder: z.string(), read: z.string(), claims: z.array(claim) }).nullable(),
});
type Hunt = z.infer<typeof hunt>;
const hunts = z.object({
  hunts: z.array(hunt),
  older: z.number().nullable(),
  hunting: z.boolean(),
  sample: z.boolean(),
  waiting: z.number(),
  last: z.string().nullable(),
  problem: z.string().nullable(),
});
type Hunts = z.infer<typeof hunts>;

function huntsApi(request: Requester) {
  return {
    read: (skip: number, signal?: AbortSignal) => request("hunts", { signal, query: { skip }, schema: hunts }),
    start: (after: string | null) => request("hunts/start", { method: "POST", body: { after } }),
  };
}

const outcomes = defineStatuses<string>({
  proposed: { label: "Proposed", tone: "waiting" },
  survived: { label: "Survived the second look", tone: "success" },
  disproved: { label: "Disproved", tone: "neutral" },
  unsure: { label: "Not certain", tone: "neutral" },
  unproven: { label: "Not proven", tone: "neutral" },
  invalid: { label: "Not about code it hunts in", tone: "neutral" },
  known: { label: "Already asked", tone: "neutral" },
  duplicate: { label: "Already reported", tone: "neutral" },
  unchecked: { label: "Not checked yet", tone: "warning" },
  not_asked: { label: "Not proposed yet", tone: "warning" },
});

const answers = defineStatuses<string>({
  pending_approval: { label: "Waiting for you", tone: "waiting" },
  unsettled: { label: "Approved, being opened", tone: "waiting" },
  completed: { label: "Issue opened", tone: "success" },
  denied: { label: "Declined", tone: "neutral" },
  failed: { label: "The issue couldn't be opened. The next hunt asks again", tone: "danger" },
  expired: { label: "Nobody answered. The next hunt asks again", tone: "warning" },
  closed: { label: "Closed without an answer. The next hunt asks again", tone: "warning" },
  abandoned: { label: "Approved, but not finished. The next hunt asks again", tone: "danger" },
  never_asked: { label: "Nobody could be asked yet, as when the budget is spent. A hunt asks once the budget or the day changes", tone: "warning" },
  let_go: { label: "Not asked again", tone: "neutral" },
  blocked: { label: "Stopped. The next hunt asks again", tone: "danger" },
});

// The claims that need someone first, then what held up, then what didn't.
const order = ["proposed", "survived", "not_asked", "unchecked"];
const place = (item: Claim) => {
  if (item.answer?.status === "pending_approval") return -1;
  const found = order.indexOf(item.status);
  return found === -1 ? order.length : found;
};
const byImportance = (claims: Claim[]) => claims.toSorted((a, b) => place(a) - place(b));

/** THE AGENT'S OWN. Bugs: what each hunt claimed, how each claim ended, and why, from `GET /app/hunts`. */
export const bugsArea: AppArea = {
  id: "bugs",
  label: "Bugs",
  icon: Bug01Icon,
  path: "/",
  routes: () => [
    { index: true, Component: BugsPage },
    { path: "bugs", element: <Navigate to="/" replace /> },
  ],
};

function BugsPage() {
  const api = useAreaApi(huntsApi);
  const query = useInfiniteQuery({
    queryKey: ["hunts"],
    queryFn: ({ pageParam, signal }) => api.read(pageParam, signal),
    initialPageParam: 0,
    getNextPageParam: (page) => page.older,
    refetchInterval: watchInterval<InfiniteData<Hunts>>(),
  });
  const { mayChange } = useWhoami();
  const queryClient = useQueryClient();
  const start = useAction();
  const data = query.data?.pages[0];
  const shown = [...new Map(query.data?.pages.flatMap((page) => page.hunts).map((item) => [item.id, item])).values()];
  const latest = data?.hunts[0];
  const [startedAfter, setStartedAfter] = React.useState<string | null>(null);
  const huntNow = (after: string | null) =>
    start.run(async () => {
      setStartedAfter(after);
      try {
        await api.start(after);
      } catch (error) {
        void queryClient.invalidateQueries({ queryKey: ["hunts"] });
        // Without an answer the hunt may be queued, or even finished, so the person looks before asking again.
        if (!isApiError(error) || error.kind === "unknown-outcome")
          return { status: "error", retryable: false, message: "No answer came back, so a hunt may have started. Check the hunts below before you try again." };
        return { status: "error", retryable: true, message: error.message };
      }
      await queryClient.invalidateQueries({ queryKey: ["hunts"] });
      return { status: "success" };
    });
  // A hunt that is running, or that ended since, settles what happened to a request nobody answered.
  const { blocked, acknowledge } = start;
  const settled = data !== undefined && (data.hunting || data.last !== startedAfter);
  React.useEffect(() => {
    if (blocked && settled) acknowledge();
  }, [blocked, settled, acknowledge]);
  return (
    <div className="flex flex-col gap-page-section" data-origin="own">
      <AppPageHeader
        description={latest ? `${latest.repository}. ${left(latest)}` : "Bugs that survived an attempt to disprove them."}
        actions={
          mayChange ? (
            start.blocked ? (
              <Button variant="outline" onClick={start.acknowledge}>
                I checked, let me try again
              </Button>
            ) : (
              <Button variant="outline" disabled={start.busy || !data || data.hunting} onClick={() => data && void huntNow(data.last)}>
                {data?.hunting ? "Hunting…" : "Hunt now"}
              </Button>
            )
          ) : undefined
        }
      >
        <AppPageTitle>Bugs</AppPageTitle>
      </AppPageHeader>
      {data?.sample ? (
        <Alert variant="info">
          <AlertTitle>This is a template, and this shop is made up</AlertTitle>
          <AlertDescription>
            The agent looks for bugs in your code, has a second session try to prove each one wrong, and asks you before it reports any. To make it yours, paste
            the prompt from the README into your coding agent.
          </AlertDescription>
        </Alert>
      ) : null}
      {data?.waiting ? (
        <Alert variant="warning">
          <AlertTitle>{data.waiting === 1 ? "1 bug waits for your answer" : `${data.waiting} bugs wait for your answer`}</AlertTitle>
          <AlertDescription>
            <a href="/cayu/inbox">Approve or decline in the Inbox</a>
          </AlertDescription>
        </Alert>
      ) : null}
      {start.result?.status === "error" ? <Alert variant="destructive">{start.result.message}</Alert> : null}
      {data?.problem ? <Alert variant="destructive">{data.problem}</Alert> : null}
      <AsyncContent
        {...queryContentProps(query, "Couldn't load the hunts.")}
        {...(data && !latest ? { state: "empty" as const } : {})}
        emptyTitle="No hunt has finished yet"
        emptyDescription="Hunts run in a second process, the worker. Start it as the README says, then choose Hunt now."
      >
        <div className="flex flex-col gap-page-section">
          {latest?.not_asked_again ? <Alert variant="warning">Some bugs wait to be asked about again: {latest.not_asked_again}</Alert> : null}
          {shown.map((item) => (
            <HuntSection key={item.id} item={item} />
          ))}
          {query.hasNextPage ? (
            <Button variant="outline" className="self-start" disabled={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
              Show older hunts
            </Button>
          ) : null}
          {latest?.left_out.length ? (
            <Alert variant="warning">
              <AlertDescription className="break-words">
                Never looked at, because they are links, submodules or too large to read: {latest.left_out.join(", ")}
              </AlertDescription>
            </Alert>
          ) : null}
          <p className="text-sm text-muted-foreground">Hunts that had nothing to look at are left out, except the last.</p>
        </div>
      </AsyncContent>
    </div>
  );
}

function HuntSection({ item }: { item: Hunt }) {
  const when = `${new Date(item.at).toLocaleString()}, at commit ${item.commit.slice(0, 12)}`;
  if (item.no_source)
    return (
      <AppPageSection title="No source files found" description={when}>
        <p className="max-w-prose">
          Nothing was hunted in. The lists in <code>domain/code.py</code> say which files count and which folders are skipped. After you change them, hunt again.
        </p>
      </AppPageSection>
    );
  if (item.folder === null)
    return (
      <AppPageSection title="Nothing changed" description={when}>
        {null}
      </AppPageSection>
    );
  if (item.example)
    return (
      <AppPageSection title="An example of a hunt" description={`In the folder ${item.example.folder}. ${item.example.how}`}>
        <Claims items={item.example.claims} />
        <details className="text-sm text-muted-foreground">
          <summary className="cursor-pointer">The hunt itself got no answer from a model, so it found nothing</summary>
          <p className="pt-2 break-words">
            In {item.folder}, {when}. {item.problem}
          </p>
        </details>
      </AppPageSection>
    );
  return (
    <AppPageSection title={`In ${item.folder === "." ? "the top folder" : item.folder}`} description={when}>
      {item.problem ? (
        <Alert variant="warning">
          <AlertTitle>This hunt has no result, and is tried again</AlertTitle>
          <AlertDescription className="break-words">{item.problem}</AlertDescription>
        </Alert>
      ) : null}
      <Claims items={item.claims} />
      {!item.claims.length && !item.problem ? <p>No bug found.</p> : null}
      {item.read ? <p className="max-w-prose text-sm text-muted-foreground">What it read: {item.read}</p> : null}
    </AppPageSection>
  );
}

const Claims = ({ items }: { items: Claim[] }) => byImportance(items).map((one) => <ClaimCard key={`${one.file}:${one.line} ${one.title}`} item={one} />);

function ClaimCard({ item }: { item: Claim }) {
  const { answer, proof } = item;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="break-words">{item.title}</CardTitle>
        <CardDescription className="break-all">
          {item.file}:{item.line}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3 text-sm">
        <div className="flex flex-wrap items-center gap-3">
          {answer ? <answers.Badge status={answer.status} /> : <outcomes.Badge status={item.status} />}
          {answer?.status === "pending_approval" ? (
            <a className="underline underline-offset-4" href="/cayu/inbox">
              Approve or decline in the Inbox
            </a>
          ) : null}
          {answer?.issue ? (
            <a className="underline underline-offset-4" href={answer.issue}>
              Open the issue
            </a>
          ) : null}
          {answer?.reason ? <span className="text-muted-foreground">{answer.reason}</span> : null}
        </div>
        {answer?.refusal ? <p>It can't be approved since the agent changed, so the next hunt asks again: {answer.refusal}</p> : null}
        <p className="break-words">{place(item) === order.length ? `Claimed: ${item.happens}` : item.happens}</p>
        <p className="break-words text-muted-foreground">Expected: {item.expected}</p>
        <p className="break-words">
          <span className="font-medium">Second look: </span>
          {item.reason}
        </p>
        {item.not_proposed && !answer ? <p className="text-muted-foreground">{item.not_proposed}</p> : null}
        {proof ? (
          <details>
            <summary className="cursor-pointer text-muted-foreground">{proof.ran ? "How it was shown" : "The path through the code"}</summary>
            <div className="flex flex-col gap-3 pt-3">
              {proof.ran ? (
                <>
                  <Code text={proof.script ?? ""} />
                  <p>It printed:</p>
                  <Code text={proof.output ?? ""} />
                </>
              ) : (
                <p>Nobody has run this: {proof.not_run}</p>
              )}
              <ol className="list-decimal pl-5">
                {proof.path.map((one) => (
                  <li key={`${one.file}:${one.line} ${one.what}`} className="break-words">
                    {one.file}:{one.line} <code>{one.code}</code>: {one.what}
                  </li>
                ))}
              </ol>
            </div>
          </details>
        ) : null}
      </CardContent>
    </Card>
  );
}

const Code = ({ text }: { text: string }) => <pre className="overflow-x-auto rounded-md bg-muted p-3 text-xs">{text}</pre>;
const left = ({ waiting, left_out, no_source }: Hunt) => {
  if (no_source) return "It has no source files to hunt in.";
  if (waiting.length) return `${waiting.length} ${waiting.length === 1 ? "folder" : "folders"} still to look at.`;
  return left_out.length ? "Every folder it hunts in has been looked at, but not the files named below." : "Every folder it hunts in has been looked at.";
};
