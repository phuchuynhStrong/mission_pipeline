import { Action, ActionPanel, Color, getPreferenceValues, Icon, List, showToast, Toast } from "@raycast/api";
import { useEffect, useState } from "react";
import { FactoryStatus, focusOrcaApp, focusOrcaTerminal, openFactoryWindow, runWorkosJson, WorkOSPrefs } from "./factory";

export default function Command() {
  const prefs = getPreferenceValues<WorkOSPrefs>();
  const [status, setStatus] = useState<FactoryStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    setLoading(true);
    setError(null);
    try {
      const data = await runWorkosJson<FactoryStatus>(prefs, ["status"]);
      setStatus(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    refresh();
  }, []);

  async function handleOpen(hub = false) {
    const res = await openFactoryWindow(prefs, hub);
    if (!res.ok) {
      await showToast({ style: Toast.Style.Failure, title: "Could not open Factory", message: res.error });
    }
  }

  async function handleFocusTerminal(handle: string) {
    try {
      await focusOrcaTerminal(prefs, handle);
      await focusOrcaApp();
    } catch (err) {
      await showToast({
        style: Toast.Style.Failure,
        title: "Could not focus terminal",
        message: err instanceof Error ? err.message : String(err),
      });
    }
  }

  return (
    <List isLoading={loading} searchBarPlaceholder="Filter waiting stops and active missions…">
      {error ? (
        <List.EmptyView title="Could not read Factory status" description={error} icon={Icon.ExclamationMark} />
      ) : null}

      <List.Section title={`Waiting for you (${status?.waiting_count ?? 0})`}>
        {(status?.waiting ?? []).map((item) => (
          <List.Item
            key={item.id}
            icon={{ source: Icon.Bell, tintColor: Color.Orange }}
            title={item.ticket || item.mission_id || item.id}
            subtitle={item.question}
            accessories={[{ tag: { value: item.station || "stop", color: Color.Orange } }]}
            actions={
              <ActionPanel>
                <Action title="Open Factory" icon={Icon.Globe} onAction={() => handleOpen(false)} />
                {status?.hub_url ? (
                  <Action title="Open Cloud Fleet Hub" icon={Icon.Cloud} onAction={() => handleOpen(true)} />
                ) : null}
                <Action.CopyToClipboard title="Copy Ticket / Mission ID" content={item.ticket || item.mission_id || item.id} />
                <Action title="Refresh" icon={Icon.ArrowClockwise} onAction={refresh} />
              </ActionPanel>
            }
          />
        ))}
      </List.Section>

      <List.Section title={`Open Missions (${status?.open_missions_count ?? 0})`}>
        {(status?.missions ?? []).map((m) => (
          <List.Item
            key={`${m.repo_slug}:${m.id}`}
            icon={{ source: Icon.CircleProgress, tintColor: Color.Blue }}
            title={m.ticket || m.id}
            subtitle={m.title || m.repo_slug}
            accessories={[
              ...(m.attention ? [{ tag: { value: m.attention, color: Color.Red } }] : []),
              { tag: m.stage || "open" },
            ]}
            actions={
              <ActionPanel>
                {m.worker_terminal ? (
                  <Action
                    title="Focus Worker Terminal in Orca"
                    icon={Icon.Terminal}
                    onAction={() => handleFocusTerminal(m.worker_terminal!)}
                  />
                ) : null}
                <Action title="Open Factory" icon={Icon.Globe} onAction={() => handleOpen(false)} />
                <Action.CopyToClipboard title="Copy Mission ID" content={m.ticket || m.id} />
                <Action title="Refresh" icon={Icon.ArrowClockwise} onAction={refresh} />
              </ActionPanel>
            }
          />
        ))}
      </List.Section>
    </List>
  );
}
