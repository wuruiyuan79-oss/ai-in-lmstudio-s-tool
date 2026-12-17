import { type PluginContext } from "@lmstudio/sdk";
import { configSchematics } from "./config";
import { toolsProvider } from "./toolsProvider";

export async function main(context: PluginContext) {
  // Show the workspace policy fields in LM Studio's plugin configuration UI.
  context.withConfigSchematics(configSchematics);
  // Provide the workspace-scoped file and PowerShell tools.
  context.withToolsProvider(toolsProvider);
}
