export type LogArea = "all" | "infrastructure" | "security";

export function localLogsHref(incident?: string, area?: LogArea) {
  const params = new URLSearchParams();
  if (area) params.set("area", area);
  if (incident) params.set("incident", incident);
  return params.size ? `/watch/logs?${params}` : "/watch/logs";
}
