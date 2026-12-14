import { Action, ActionPanel, Color, getPreferenceValues, Icon, List, showToast, Toast } from "@raycast/api";
import { useEffect, useState } from "react";
import { DoctorReport, openFactoryWindow, runWorkosJson, WorkOSPrefs } from "./factory";

export default function Command() {
  const prefs = getPreferenceValues<WorkOSPrefs>();
  const [report, setReport] = useState<DoctorReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    setLoading(true);
    setError(null);
    try {
      const data = await runWorkosJson<DoctorReport>(prefs, ["doctor"]);
      setReport(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }

  async function runSync() {
    const toast = await showToast({ style: Toast.Style.Animated, title: "Syncing WorkOS setup…" });
    try {
      const res = await runWorkosJson<{ ok: boolean; actions?: string[]; error?: string }>(prefs, ["setup"]);
      if (res.ok) {
        toast.style = Toast.Style.Success;
        toast.title = res.actions && res.actions.length ? `Applied ${res.actions.length} action(s)` : "Already up to date";
      } else {
        toast.style = Toast.Style.Failure;
        toast.title = "Setup failed";
        toast.message = res.error;
      }
      await refresh();
    } catch (err) {
      toast.style = Toast.Style.Failure;
      toast.title = "Setup failed";
      toast.message = err instanceof Error ? err.message : String(err);
    }
  }

  useEffect(() => {
    refresh();
  }, []);

  function badgeIcon(status: string) {
    if (status === "ok") return { source: Icon.CheckCircle, tintColor: Color.Green };
    if (status === "warn") return { source: Icon.ExclamationMark, tintColor: Color.Orange };
    return { source: Icon.XMarkCircle, tintColor: Color.Red };
  }

  return (
    <List isLoading={loading} searchBarPlaceholder="Filter WorkOS health checks…">
      {error ? (
        <List.EmptyView title="Doctor failed" description={error} icon={Icon.ExclamationMark} />
      ) : null}
      {(report?.checks ?? []).map((check) => (
        <List.Item
          key={check.name}
          icon={badgeIcon(check.status)}
          title={check.name}
          subtitle={check.message}
          accessories={[{ tag: check.status.toUpperCase() }]}
          actions={
            <ActionPanel>
              <Action title="Run WorkOS Setup / Sync" icon={Icon.WrenchScrewdriver} onAction={runSync} />
              <Action title="Open Factory" icon={Icon.Globe} onAction={() => openFactoryWindow(prefs)} />
              <Action title="Re-run Doctor" icon={Icon.ArrowClockwise} onAction={refresh} />
            </ActionPanel>
          }
        />
      ))}
    </List>
  );
}
