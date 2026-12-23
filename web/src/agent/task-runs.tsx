import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AppPageHeader, AppPageSection, AppPageTitle } from "@kit/layouts/app";
import { Task01Icon } from "@kit/icons";
import type { AppArea } from "../app/area";
import { useAreaApi, useWhoami } from "../app/services";
import { TaskRuns, taskRunsApi, taskRunsQuery } from "../blocks/task-runs";
import { SeriesPauseButton, TaskSeriesList, taskSeriesApi, taskSeriesKey, taskSeriesQuery } from "../blocks/task-series";

/**
 * THE AGENT'S OWN. Task runs: the Agent's recurring work, from `GET /app/task-series`, and its
 * Cayu tasks, one row per run of its work, from `GET /app/task-runs`. Say what each run did in
 * `summary`, or name the runs of one task type with `taskRunsQuery(api, { type })`; how tasks
 * group into runs is `run_key` in integrations/http/__init__.py. A role that may change things
 * pauses and resumes a series here, as `cayu task series pause` and `resume` do.
 */
export const taskRunsArea: AppArea = {
  id: "task-runs",
  label: "Task runs",
  icon: Task01Icon,
  path: "/task-runs",
  routes: () => [{ path: "task-runs", Component: TaskRunsPage }],
};

function TaskRunsPage() {
  const api = useAreaApi(taskRunsApi);
  const runs = useQuery(taskRunsQuery(api));
  return (
    <div className="flex flex-col gap-page-section" data-origin="own">
      <AppPageHeader description="When the agent hunts, and every hunt so far, newest first.">
        <AppPageTitle>Task runs</AppPageTitle>
      </AppPageHeader>
      <Schedules />
      <AppPageSection title="Runs">
        <TaskRuns label="Task runs" query={runs} itemLabel={{ singular: "run", plural: "runs" }} emptyDescription="A hunt shows here once it is queued." />
      </AppPageSection>
    </div>
  );
}

function Schedules() {
  const api = useAreaApi(taskSeriesApi);
  const series = useQuery(taskSeriesQuery(api));
  const queryClient = useQueryClient();
  const { mayChange } = useWhoami();
  // Resuming a series may queue its next occurrence, which is a run too.
  const refresh = () => Promise.all([queryClient.invalidateQueries({ queryKey: taskSeriesKey }), queryClient.invalidateQueries({ queryKey: ["task-runs"] })]);
  return (
    <AppPageSection title="Schedules" description="When the next hunt starts by itself.">
      <TaskSeriesList
        label="Schedules"
        query={series}
        actions={mayChange ? (row) => <SeriesPauseButton api={api} row={row} onChanged={refresh} /> : undefined}
        emptyDescription="The schedule shows here once the worker has been started."
      />
    </AppPageSection>
  );
}
