// Shared look for the resident app, matching the operator dashboard: navy chrome, white cards,
// and the warning colours used only for risk.
import Ionicons from "@expo/vector-icons/Ionicons";
import type { ComponentProps, ReactNode } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import type { StyleProp, ViewStyle } from "react-native";
import type { Level, Risk } from "./outlook";

export const C = {
  navy: "#0f1b2d",
  navy2: "#1a2c47",
  ink: "#142033",
  ink2: "#3d4b60",
  muted: "#6b7789",
  line: "#e4e8ef",
  line2: "#eef1f6",
  bg: "#f3f5f9",
  card: "#ffffff",
  accent: "#2563eb",
  accentSoft: "#e8f0fe",
  teal: "#3cc8bd",
  ok: "#1f8f5f",
  bad: "#c63737",
};

/** Level colours. Text colour is picked for contrast on each background. */
export const LEVEL: Record<Level, { bg: string; fg: string }> = {
  unknown: { bg: "#e4e8ef", fg: "#4a5568" },
  none: { bg: "#dcf3e6", fg: "#17603f" },
  watch: { bg: "#dfe7f5", fg: "#2b4a85" },
  yellow: { bg: "#f6c445", fg: "#3b2a00" },
  amber: { bg: "#f08a24", fg: "#2b1300" },
  red: { bg: "#d93838", fg: "#ffffff" },
};
/** Risk category colours (D-043). Always shown with the category's name, never colour alone. */
export const RISK: Record<Risk, { bg: string; fg: string }> = {
  none: { bg: "#dcf3e6", fg: "#17603f" },
  low: { bg: "#e3eefc", fg: "#1d4f91" },
  moderate: { bg: "#f6c445", fg: "#3b2a00" },
  high: { bg: "#f08a24", fg: "#2b1300" },
  very_high: { bg: "#d93838", fg: "#ffffff" },
  unavailable: { bg: "#e4e8ef", fg: "#4a5568" },
};
export const SEVERITY = { yellow: LEVEL.yellow, amber: LEVEL.amber, red: LEVEL.red } as const;

export type IconName = ComponentProps<typeof Ionicons>["name"];
export const Icon = ({ name, size = 18, color = C.ink }: { name: IconName; size?: number; color?: string }) =>
  <Ionicons name={name} size={size} color={color} />;
export const hazardIcon = (h: string): IconName => (h === "heat" ? "sunny" : "water");

export function Card({ children, style }: { children: ReactNode; style?: StyleProp<ViewStyle> }) {
  return <View style={[u.card, style]}>{children}</View>;
}

export function SectionTitle({ icon, children, right }: { icon?: IconName; children: ReactNode; right?: ReactNode }) {
  return (
    <View style={u.sectionRow}>
      {icon && <Icon name={icon} size={16} color={C.ink2} />}
      <Text style={u.section} accessibilityRole="header">{children}</Text>
      {right}
    </View>
  );
}

export function Button({ label, onPress, icon, kind = "primary", disabled, busy }: {
  label: string; onPress: () => void; icon?: IconName; kind?: "primary" | "ghost" | "light" | "teal"; disabled?: boolean; busy?: boolean;
}) {
  const k = BTN[kind];
  return (
    <Pressable onPress={onPress} disabled={disabled || busy} accessibilityRole="button" accessibilityState={{ disabled: !!disabled }}
               style={({ pressed }) => [u.btn, k.box, (disabled || busy) && u.btnOff, pressed && u.pressed]}>
      {icon && <Icon name={icon} size={18} color={k.fg} />}
      {/* QA D-16: two lines rather than "Find my ar…" on 320–375 px screens */}
      <Text style={[u.btnText, { color: k.fg }]} numberOfLines={2}>{busy ? "Please wait…" : label}</Text>
    </Pressable>
  );
}
const BTN = {
  primary: { box: { backgroundColor: C.accent }, fg: "#fff" },
  teal: { box: { backgroundColor: C.teal }, fg: C.navy },
  ghost: { box: { backgroundColor: "#fff", borderWidth: 1, borderColor: C.line }, fg: C.ink2 },
  light: { box: { backgroundColor: "rgba(255,255,255,0.1)", borderWidth: 1, borderColor: "rgba(255,255,255,0.25)" }, fg: "#fff" },
};

export function Banner({ kind = "info", icon, children }: { kind?: "info" | "warn" | "error" | "ok" | "danger"; icon?: IconName; children: ReactNode }) {
  const k = BANNER[kind];
  return (
    <View style={[u.banner, { backgroundColor: k.bg, borderColor: k.line }]}>
      <Icon name={icon ?? k.icon} size={18} color={k.fg} />
      <Text style={[u.bannerText, { color: k.fg }]}>{children}</Text>
    </View>
  );
}
const BANNER: Record<string, { bg: string; line: string; fg: string; icon: IconName }> = {
  info: { bg: "#eef4ff", line: "#d6e3fb", fg: "#23406e", icon: "information-circle" },
  warn: { bg: "#fff4e5", line: "#f7d9ab", fg: "#6a4000", icon: "alert-circle" },
  error: { bg: "#fde8e8", line: "#f5c2c2", fg: "#8b1c1c", icon: "cloud-offline" },
  ok: { bg: "#e3f6ea", line: "#bfe7cd", fg: "#14532d", icon: "checkmark-circle" },
  danger: { bg: "#fdecec", line: "#f5c2c2", fg: "#8b1c1c", icon: "call" },
};

export function Empty({ icon, title, children }: { icon: IconName; title: string; children?: ReactNode }) {
  return (
    <Card style={{ alignItems: "center", paddingVertical: 32 }}>
      <View style={u.emptyIcon}><Icon name={icon} size={26} color={C.accent} /></View>
      <Text style={u.emptyTitle}>{title}</Text>
      {children ? <Text style={[u.muted, { textAlign: "center" }]}>{children}</Text> : null}
    </Card>
  );
}

export const u = StyleSheet.create({
  card: {
    backgroundColor: C.card, borderRadius: 18, padding: 16, gap: 8, borderWidth: 1, borderColor: C.line,
    boxShadow: "0 1px 2px rgba(15,27,45,0.05), 0 6px 18px rgba(15,27,45,0.06)",
  },
  sectionRow: { flexDirection: "row", alignItems: "center", gap: 6, marginTop: 6 },
  section: { fontSize: 13, fontWeight: "700", color: C.ink2, letterSpacing: 0.6, textTransform: "uppercase", flex: 1 },
  btn: { flexDirection: "row", gap: 6, alignItems: "center", justifyContent: "center", borderRadius: 14, paddingVertical: 12, paddingHorizontal: 12, minHeight: 48 },
  btnOff: { opacity: 0.45 },
  btnText: { fontSize: 15.5, fontWeight: "700", flexShrink: 1, textAlign: "center" },
  pressed: { opacity: 0.8, transform: [{ scale: 0.99 }] },
  banner: { flexDirection: "row", gap: 10, alignItems: "flex-start", padding: 12, borderRadius: 14, borderWidth: 1 },
  bannerText: { flex: 1, fontSize: 14, lineHeight: 20 },
  emptyIcon: { width: 56, height: 56, borderRadius: 16, backgroundColor: "#e8eef8", alignItems: "center", justifyContent: "center" },
  emptyTitle: { fontSize: 17, fontWeight: "700", color: C.ink, marginTop: 6 },
  muted: { fontSize: 14, color: C.muted, lineHeight: 20 },
});
