export const historyObjects = [
  ["availabilityslot", "Availability"], ["appointment", "Appointment"],
  ["consultation", "Consultation"], ["availabilityrule", "Weekly rule"],
  ["availabilityexception", "Availability exception"],
];
export const historyLabels = {
  starts_at: "Start", ends_at: "End", slot_id: "Availability ID", status: "Status",
  rule_id: "Weekly rule ID", date: "Local date", generated_count: "Generated slots",
  is_active: "Active", changed_fields: "Changed fields", min_level: "Minimum expert level",
};
export function historyPath({ appointment_id, expert_id, object_type } = {}) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries({ appointment_id, expert_id, object_type })) {
    if (value !== undefined && value !== null && value !== "") query.set(key, value);
  }
  return `agenda-history/${query.size ? `?${query}` : ""}`;
}
export const visibleHistoryMetadata = (metadata = {}) => Object.entries(metadata).filter(([key]) => Object.hasOwn(historyLabels, key));
export function historyValue(value) {
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (Array.isArray(value)) return value.map((field) => field === "manual_blocked" ? "Availability blocking" : field.replaceAll("_", " ")).join(", ");
  return String(value);
}
