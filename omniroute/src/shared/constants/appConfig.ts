import pkg from "../../../package.json" with { type: "json" };

export const APP_CONFIG = {
  name: "NexusRoute",
  description: "NexusCore model gateway powered by NexusRoute",
  version: pkg.version,
};

export const THEME_CONFIG = {
  storageKey: "theme",
  defaultTheme: "system",
};
