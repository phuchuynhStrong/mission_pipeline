import { getPreferenceValues, Icon, MenuBarExtra } from "@raycast/api";
import { useEffect, useState } from "react";
import {
  FactoryStatus,
  focusOrcaApp,
  focusOrcaTerminal,
  formatMenuBarTitle,
  openFactoryWindow,
  runWorkosJson,
  WorkOSPrefs,
} from "./factory";

export default function Command() {
  const prefs = getPreferenceValues<WorkOSPrefs>();
  const [status, setStatus] = useState<FactoryStatus | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    runWorkosJson<FactoryStatus>(prefs, ["status"])
      .then((data) => {
        if (active) setStatus(data);
      })
      .catch(() => {
        if (active) setStatus(null);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const { title, tooltip } = formatMenuBarTitle(status);

  return (
    <MenuBarExtra icon="factory-icon.png" title={title} tooltip={tooltip} isLoading={loading}>
      <MenuBarExtra.Section>
        <MenuBarExtra.Item title="Open Factory" icon={Icon.Globe} onAction={() => openFactoryWindow(prefs, false)} />
        {status?.hub_url ? (
          <MenuBarExtra.Item title="Open Cloud Fleet Hub" icon={Icon.Cloud} onAction={() => openFactoryWindow(prefs, true)} />
        ) : null}
        <MenuBarExtra.Item title="Focus Orca" icon={Icon.Terminal} onAction={() => focusOrcaApp()} />
      </MenuBarExtra.Section>

      <MenuBarExtra.Section title={`Waiting for you (${status?.waiting_count ?? 0})`}>
        {(status?.waiting ?? []).length === 0 ? (
          <MenuBarExtra.Item title="No pending stops" />
        ) : (
          (status?.waiting ?? []).slice(0, 6).map((item) => (
            <MenuBarExtra.Item
              key={item.id}
              title={`${item.ticket || item.mission_id || item.id} [${item.station || "stop"}]`}
              subtitle={item.question.slice(0, 56)}
              onAction={() => openFactoryWindow(prefs, false)}
            />
          ))
        )}
      </MenuBarExtra.Section>

      <MenuBarExtra.Section title={`Open Missions (${status?.open_missions_count ?? 0})`}>
        {(status?.missions ?? []).length === 0 ? (
          <MenuBarExtra.Item title="No active missions" />
        ) : (
          (status?.missions ?? []).slice(0, 8).map((m) => (
            <MenuBarExtra.Item
              key={`${m.repo_slug}:${m.id}`}
              title={`${m.ticket || m.id} (${m.stage})`}
              subtitle={m.title ? m.title.slice(0, 48) : undefined}
              onAction={async () => {
                if (m.worker_terminal) {
                  await focusOrcaTerminal(prefs, m.worker_terminal);
                  await focusOrcaApp();
                } else {
                  await openFactoryWindow(prefs, false);
                }
              }}
            />
          ))
        )}
      </MenuBarExtra.Section>

      <MenuBarExtra.Section title="System">
        <MenuBarExtra.Item
          title={`Coordinator: ${status?.coordinator.status ?? "unknown"}`}
        />
        <MenuBarExtra.Item
          title={`Inbox: ${status?.inbox.alive ? `running (:${status.inbox.port})` : "stopped"}`}
        />
      </MenuBarExtra.Section>
    </MenuBarExtra>
  );
}
