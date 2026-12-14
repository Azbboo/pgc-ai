import {
  Atom, Bot, Box, Brain, Building2, Cable, Car, CloudRain, Coins, Compass, Cpu, Flame, FlaskConical, Gem, Glasses, Globe2,
  Landmark, Plane, Rocket, Scale, ShieldCheck, Ship, Zap
} from "lucide-react";
import type { AnatomyTrackKind } from "@/types/terminal";

export const TRACK_ICON_MAP: Record<string, typeof Cpu> = {
  humanoid_robot: Box,
  ai_compute_rack: Cpu,
  commercial_aerospace: Rocket,
  semiconductor_fab: Zap,
  solid_state_battery: Flame,
  low_altitude_evtol: Plane,
  autonomous_driving: Car,
  nuclear_fusion: Atom,
  ai_edge_devices: Glasses,
  bci_med_robot: Brain,
  uhv_smart_grid: Cable,
  el_nino_climate: CloudRain,
  red_sea_geopolitics: Ship,
  global_minerals_map: Gem,
  tariff_substitution_map: Scale,
  fed_rate_cut_cycle: Landmark,
  ai_agent_apps: Bot,
  ma_debt_soe_reform: Building2,
  chemical_price_cycle: FlaskConical,
  stablecoin_crossborder_pay: Coins,
  post_quantum_crypto: ShieldCheck,
};

export const ATLAS_CATEGORY_GROUPS: {
  kind: AnatomyTrackKind;
  label: string;
  icon: typeof Cpu;
  accentClass: string;
}[] = [
  { kind: "hardware_3d", label: "写实实物拆解", icon: Box, accentClass: "text-optic" },
  { kind: "geo_map", label: "地理与地缘地图", icon: Globe2, accentClass: "text-gold" },
  { kind: "macro_flow", label: "宏观与热门题材", icon: Compass, accentClass: "text-purpleWarn" },
];
