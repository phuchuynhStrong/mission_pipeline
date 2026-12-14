import { showHUD } from "@raycast/api";
import { focusOrcaApp } from "./factory";

export default async function Command() {
  try {
    await focusOrcaApp();
  } catch (err) {
    await showHUD(`Orca error: ${err instanceof Error ? err.message : String(err)}`);
  }
}
