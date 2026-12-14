import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { promisify } from "node:util";

const execFileAsync = promisify(execFile);

export interface WorkOSPrefs {
  pluginRoot?: string;
  openMode?: "auto" | "app" | "orca" | "browser";
  useHub?: boolean;
  orcaPath?: string;
}

export interface WaitingItem {
  id: string;
  status: string;
  station: string;
  mission_id: string;
  ticket: string;
  title: string;
  question: string;
  created_at: string;
}

export interface OpenMission {
  id: string;
  repo_slug: string;
  ticket: string;
  title: string;
  stage: string;
  attention: string;
  worker_terminal: string | null;
}

export interface FactoryStatus {
  ok: boolean;
  pipeline_home: string;
  waiting_count: number;
  waiting: WaitingItem[];
  open_missions_count: number;
  missions: OpenMission[];
  coordinator: {
    status: string;
    age_sec: number | null;
    terminal: string | null;
    paused: boolean;
  };
  inbox: {
    alive: boolean;
    port: number;
    url: string | null;
  };
  hub_url: string | null;
}

export interface DoctorCheck {
  name: string;
  status: "ok" | "warn" | "error" | string;
  message: string;
}

export interface DoctorReport {
  ok: boolean;
  safe_to_restart: boolean;
  checks: DoctorCheck[];
}

export function expandHome(p: string): string {
  if (!p) return p;
  if (p === "~") return homedir();
  if (p.startsWith("~/")) return join(homedir(), p.slice(2));
  return p;
}

export function resolveWorkosCommand(prefs: WorkOSPrefs): { cmd: string; baseArgs: string[] } {
  const root = expandHome(prefs.pluginRoot || "~/orca/mission_pipeline");
  const script = join(root, "scripts", "workos.py");
  if (existsSync(script)) {
    return { cmd: "/usr/bin/python3", baseArgs: ["-I", script] };
  }
  const bin = join(root, "bin", "factory");
  if (existsSync(bin)) {
    return { cmd: bin, baseArgs: [] };
  }
  return { cmd: "factory", baseArgs: [] };
}

export async function runWorkosJson<T>(prefs: WorkOSPrefs, args: string[]): Promise<T> {
  const { cmd, baseArgs } = resolveWorkosCommand(prefs);
  const env = {
    ...process.env,
    PATH: `/Applications/Orca.app/Contents/Resources/bin:/opt/homebrew/bin:/usr/local/bin:${process.env.PATH || "/usr/bin:/bin"}`,
  };
  try {
    const { stdout } = await execFileAsync(cmd, [...baseArgs, ...args, "--json"], { env, timeout: 20_000 });
    return JSON.parse(stdout) as T;
  } catch (err: unknown) {
    const e = err as { stdout?: string; stderr?: string; message?: string };
    if (e.stdout) {
      try {
        return JSON.parse(e.stdout) as T;
      } catch {
        // fall through
      }
    }
    throw new Error((e.stderr || e.message || "workos command failed").trim());
  }
}

export async function openFactoryWindow(prefs: WorkOSPrefs, overrideHub?: boolean): Promise<{ ok: boolean; error?: string; mode?: string }> {
  const args = ["open", "--mode", prefs.openMode || "auto"];
  if (overrideHub ?? prefs.useHub) args.push("--hub");
  return runWorkosJson(prefs, args);
}

export async function focusOrcaApp(): Promise<void> {
  await execFileAsync("/usr/bin/open", ["-a", "Orca"], { timeout: 10_000 });
}

export async function focusOrcaTerminal(prefs: WorkOSPrefs, handle: string): Promise<void> {
  const orcaBin = expandHome(prefs.orcaPath || "/Applications/Orca.app/Contents/Resources/bin/orca");
  await execFileAsync(orcaBin, ["terminal", "switch", "--terminal", handle, "--json"], { timeout: 10_000 });
}

export function formatMenuBarTitle(st: FactoryStatus | null): { title: string; tooltip: string } {
  if (!st) return { title: "○", tooltip: "Factory WorkOS" };
  if (st.coordinator.paused) {
    return { title: "⚠ paused", tooltip: "Coordinator watchdog is paused" };
  }
  if (st.waiting_count > 0) {
    return {
      title: `⚡ ${st.waiting_count}`,
      tooltip: `${st.waiting_count} waiting for you · ${st.open_missions_count} open mission(s)`,
    };
  }
  if (st.open_missions_count > 0) {
    return {
      title: `● ${st.open_missions_count}`,
      tooltip: `${st.open_missions_count} open mission(s) · coordinator ${st.coordinator.status}`,
    };
  }
  return {
    title: st.coordinator.status === "stale" ? "○ stale" : "○",
    tooltip: `No active missions · coordinator ${st.coordinator.status}`,
  };
}
