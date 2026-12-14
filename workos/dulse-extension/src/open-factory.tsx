import { getPreferenceValues, showHUD } from "@raycast/api";
import { openFactoryWindow, WorkOSPrefs } from "./factory";

export default async function Command() {
  const prefs = getPreferenceValues<WorkOSPrefs>();
  try {
    const res = await openFactoryWindow(prefs);
    if (!res.ok) {
      await showHUD(`Factory: ${res.error || "failed to open"}`);
      return;
    }
    await showHUD(`Opened Factory (${res.mode || "app"})`);
  } catch (err) {
    await showHUD(`Factory error: ${err instanceof Error ? err.message : String(err)}`);
  }
}
