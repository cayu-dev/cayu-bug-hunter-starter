import type { AgentIdentity, AppArea, ShellParts } from "../app/area";
import { bugsArea } from "./bugs";
import { taskRunsArea } from "./task-runs";

/**
 * THE AGENT'S OWN. What the generated shell shows for this Agent: its name, its areas in
 * navigation order, the first one at `/`, and what it adds to the shell. An area is an `AppArea`
 * in this folder, its navigation entry and its routes; listing it here adds it. The shell adds the
 * links to Cayu's Inbox and Developer dashboard, and, with no sign-in page in `shell`, asks a person
 * whose sign-in ended to reload and sign in again.
 */
export const identity: AgentIdentity = {
  name: "Bug hunter",
  group: "Agent",
  description: "Hunts for real bugs, and asks before it reports one",
};

export const areas: AppArea[] = [bugsArea, taskRunsArea];

export const shell: ShellParts = {};
