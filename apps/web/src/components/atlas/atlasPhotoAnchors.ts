import type { AnatomyTrackKey } from "@/types/terminal";

export interface CalibratedAnchor {
  hx: number;
  hy: number;
  side: "left" | "right";
  cy: number;
  haloR?: number; // % radius of thermal halo overlay
}

export interface TrackStudioAssets {
  lightImg: string;
  darkImg: string;
  lightAnchors: Record<string, CalibratedAnchor>;
  darkAnchors: Record<string, CalibratedAnchor>;
}

/**
 * Pixel-calibrated hotspot coordinates for all 22 photorealistic 16:9 studio renders (11 tracks × 2 skins)
 * (`apps/web/public/anatomy/<track>_{light|dark}.jpg`), verified directly against rendered hardware internals.
 */
export const STUDIO_TRACK_ASSETS: Partial<Record<AnatomyTrackKey, TrackStudioAssets>> = {
  humanoid_robot: {
    lightImg: "/anatomy/humanoid_robot_light.jpg",
    darkImg: "/anatomy/humanoid_robot_dark.jpg",
    lightAnchors: {
      robot_head: { hx: 50.0, hy: 14.5, side: "left", cy: 15, haloR: 7.5 },
      robot_shoulder: { hx: 55.2, hy: 26.5, side: "right", cy: 25, haloR: 7.0 },
      robot_torso: { hx: 48.0, hy: 38.5, side: "left", cy: 39, haloR: 8.5 },
      robot_hand: { hx: 57.6, hy: 54.5, side: "right", cy: 54, haloR: 7.0 },
      robot_leg: { hx: 47.0, hy: 58.5, side: "left", cy: 65, haloR: 9.0 },
      robot_ankle: { hx: 53.0, hy: 86.0, side: "right", cy: 84, haloR: 7.5 },
    },
    darkAnchors: {
      robot_head: { hx: 50.0, hy: 12.0, side: "left", cy: 14, haloR: 7.5 },
      robot_shoulder: { hx: 55.4, hy: 24.5, side: "right", cy: 25, haloR: 7.0 },
      robot_torso: { hx: 48.2, hy: 36.5, side: "left", cy: 38, haloR: 8.5 },
      robot_hand: { hx: 57.6, hy: 53.5, side: "right", cy: 54, haloR: 7.0 },
      robot_leg: { hx: 46.8, hy: 58.0, side: "left", cy: 65, haloR: 9.0 },
      robot_ankle: { hx: 53.6, hy: 88.0, side: "right", cy: 85, haloR: 7.5 },
    },
  },
  ai_compute_rack: {
    lightImg: "/anatomy/ai_compute_rack_light.jpg",
    darkImg: "/anatomy/ai_compute_rack_dark.jpg",
    lightAnchors: {
      rack_compute: { hx: 52.5, hy: 22.0, side: "left", cy: 18, haloR: 8.5 },
      rack_optics: { hx: 53.5, hy: 34.5, side: "right", cy: 31, haloR: 7.8 },
      rack_cooling: { hx: 52.5, hy: 45.5, side: "left", cy: 45, haloR: 8.8 },
      rack_pcb: { hx: 51.5, hy: 58.5, side: "right", cy: 58, haloR: 9.0 },
      rack_psu: { hx: 52.5, hy: 72.0, side: "left", cy: 71, haloR: 8.0 },
      rack_diesel: { hx: 53.0, hy: 81.5, side: "right", cy: 84, haloR: 8.0 },
    },
    darkAnchors: {
      rack_compute: { hx: 48.0, hy: 22.5, side: "left", cy: 18, haloR: 8.5 },
      rack_optics: { hx: 51.5, hy: 35.5, side: "right", cy: 31, haloR: 7.8 },
      rack_cooling: { hx: 48.5, hy: 47.0, side: "left", cy: 46, haloR: 8.8 },
      rack_pcb: { hx: 51.5, hy: 59.5, side: "right", cy: 59, haloR: 9.0 },
      rack_psu: { hx: 48.0, hy: 71.5, side: "left", cy: 71, haloR: 8.0 },
      rack_diesel: { hx: 50.0, hy: 80.5, side: "right", cy: 84, haloR: 8.0 },
    },
  },
  commercial_aerospace: {
    lightImg: "/anatomy/commercial_aerospace_light.jpg",
    darkImg: "/anatomy/commercial_aerospace_dark.jpg",
    lightAnchors: {
      aero_payload: { hx: 50.0, hy: 19.5, side: "right", cy: 18, haloR: 8.5 },
      aero_body: { hx: 49.5, hy: 33.5, side: "left", cy: 34, haloR: 7.8 },
      aero_telemetry: { hx: 50.5, hy: 55.0, side: "right", cy: 54, haloR: 9.0 },
      aero_engine: { hx: 49.5, hy: 83.5, side: "left", cy: 78, haloR: 8.8 },
      aero_terminal: { hx: 62.6, hy: 89.5, side: "right", cy: 86, haloR: 6.5 },
    },
    darkAnchors: {
      aero_payload: { hx: 50.0, hy: 20.5, side: "right", cy: 18, haloR: 8.5 },
      aero_telemetry: { hx: 50.0, hy: 51.5, side: "right", cy: 50, haloR: 9.0 },
      aero_body: { hx: 49.5, hy: 72.0, side: "left", cy: 62, haloR: 7.8 },
      aero_engine: { hx: 49.5, hy: 84.5, side: "left", cy: 84, haloR: 8.8 },
      aero_terminal: { hx: 59.0, hy: 89.0, side: "right", cy: 86, haloR: 6.5 },
    },
  },
  semiconductor_fab: {
    lightImg: "/anatomy/semiconductor_fab_light.jpg",
    darkImg: "/anatomy/semiconductor_fab_dark.jpg",
    lightAnchors: {
      semi_material: { hx: 49.5, hy: 22.0, side: "left", cy: 20, haloR: 8.2 },
      semi_equip: { hx: 50.0, hy: 39.0, side: "right", cy: 36, haloR: 8.5 },
      semi_memory: { hx: 49.5, hy: 54.0, side: "left", cy: 53, haloR: 8.8 },
      semi_pack: { hx: 50.5, hy: 68.0, side: "right", cy: 68, haloR: 8.5 },
      semi_metrology: { hx: 49.5, hy: 80.5, side: "left", cy: 83, haloR: 8.2 },
    },
    darkAnchors: {
      semi_material: { hx: 51.5, hy: 24.5, side: "left", cy: 20, haloR: 8.2 },
      semi_equip: { hx: 50.5, hy: 47.0, side: "right", cy: 40, haloR: 8.5 },
      semi_memory: { hx: 50.5, hy: 61.5, side: "left", cy: 58, haloR: 8.8 },
      semi_pack: { hx: 51.0, hy: 74.5, side: "right", cy: 73, haloR: 8.5 },
      semi_metrology: { hx: 49.0, hy: 82.0, side: "left", cy: 85, haloR: 8.2 },
    },
  },
  solid_state_battery: {
    lightImg: "/anatomy/solid_state_battery_light.jpg",
    darkImg: "/anatomy/solid_state_battery_dark.jpg",
    lightAnchors: {
      ssb_electrolyte: { hx: 50.0, hy: 22.0, side: "left", cy: 20, haloR: 9.0 },
      ssb_electrode: { hx: 50.5, hy: 35.5, side: "right", cy: 35, haloR: 9.0 },
      ssb_equip: { hx: 49.5, hy: 49.5, side: "left", cy: 50, haloR: 9.0 },
      ssb_thermal: { hx: 50.5, hy: 63.0, side: "right", cy: 65, haloR: 9.0 },
      ssb_cell: { hx: 49.5, hy: 77.0, side: "left", cy: 80, haloR: 9.0 },
    },
    darkAnchors: {
      ssb_electrolyte: { hx: 50.0, hy: 20.0, side: "left", cy: 19, haloR: 9.0 },
      ssb_electrode: { hx: 50.5, hy: 34.0, side: "right", cy: 34, haloR: 9.0 },
      ssb_equip: { hx: 49.5, hy: 50.0, side: "left", cy: 50, haloR: 9.0 },
      ssb_thermal: { hx: 50.5, hy: 64.5, side: "right", cy: 65, haloR: 9.0 },
      ssb_cell: { hx: 49.5, hy: 79.5, side: "left", cy: 80, haloR: 9.0 },
    },
  },
  low_altitude_evtol: {
    lightImg: "/anatomy/low_altitude_evtol_light.jpg",
    darkImg: "/anatomy/low_altitude_evtol_dark.jpg",
    lightAnchors: {
      evtol_airframe: { hx: 50.0, hy: 39.0, side: "left", cy: 19, haloR: 8.5 },
      evtol_power: { hx: 51.0, hy: 59.0, side: "left", cy: 48, haloR: 9.0 },
      evtol_avionics: { hx: 33.0, hy: 64.0, side: "left", cy: 76, haloR: 7.5 },
      evtol_oem: { hx: 74.0, hy: 48.0, side: "right", cy: 32, haloR: 8.5 },
      evtol_infra: { hx: 63.0, hy: 72.0, side: "right", cy: 72, haloR: 8.0 },
    },
    darkAnchors: {
      evtol_airframe: { hx: 53.0, hy: 35.0, side: "left", cy: 19, haloR: 8.5 },
      evtol_power: { hx: 51.0, hy: 59.0, side: "left", cy: 48, haloR: 9.0 },
      evtol_avionics: { hx: 31.0, hy: 66.0, side: "left", cy: 76, haloR: 7.5 },
      evtol_oem: { hx: 68.0, hy: 52.0, side: "right", cy: 34, haloR: 8.5 },
      evtol_infra: { hx: 63.0, hy: 38.0, side: "right", cy: 70, haloR: 8.0 },
    },
  },
  autonomous_driving: {
    lightImg: "/anatomy/autonomous_driving_light.jpg",
    darkImg: "/anatomy/autonomous_driving_dark.jpg",
    lightAnchors: {
      ad_domain: { hx: 38.0, hy: 53.0, side: "left", cy: 32, haloR: 8.5 },
      ad_fleet: { hx: 46.5, hy: 67.0, side: "left", cy: 72, haloR: 8.2 },
      ad_lidar: { hx: 52.5, hy: 30.0, side: "right", cy: 20, haloR: 7.5 },
      ad_v2x: { hx: 61.5, hy: 30.5, side: "right", cy: 44, haloR: 7.5 },
      ad_chassis: { hx: 60.5, hy: 53.0, side: "right", cy: 74, haloR: 9.0 },
    },
    darkAnchors: {
      ad_domain: { hx: 36.5, hy: 53.0, side: "left", cy: 34, haloR: 8.5 },
      ad_fleet: { hx: 46.0, hy: 68.0, side: "left", cy: 72, haloR: 8.2 },
      ad_lidar: { hx: 50.8, hy: 30.5, side: "right", cy: 20, haloR: 7.5 },
      ad_v2x: { hx: 62.2, hy: 27.0, side: "right", cy: 44, haloR: 7.5 },
      ad_chassis: { hx: 61.0, hy: 49.0, side: "right", cy: 74, haloR: 9.0 },
    },
  },
  nuclear_fusion: {
    lightImg: "/anatomy/nuclear_fusion_light.jpg",
    darkImg: "/anatomy/nuclear_fusion_dark.jpg",
    lightAnchors: {
      fus_magnet: { hx: 42.0, hy: 34.0, side: "left", cy: 20, haloR: 8.5 },
      fus_vessel: { hx: 50.0, hy: 49.0, side: "left", cy: 50, haloR: 9.0 },
      fus_divertor: { hx: 50.0, hy: 65.0, side: "left", cy: 80, haloR: 8.5 },
      fus_power: { hx: 72.0, hy: 47.0, side: "right", cy: 32, haloR: 8.5 },
      fus_nuclear: { hx: 54.0, hy: 82.0, side: "right", cy: 76, haloR: 8.5 },
    },
    darkAnchors: {
      fus_magnet: { hx: 42.0, hy: 36.0, side: "left", cy: 20, haloR: 8.5 },
      fus_vessel: { hx: 50.0, hy: 50.0, side: "left", cy: 50, haloR: 9.0 },
      fus_divertor: { hx: 50.0, hy: 66.0, side: "left", cy: 80, haloR: 8.5 },
      fus_power: { hx: 73.0, hy: 39.0, side: "right", cy: 30, haloR: 8.5 },
      fus_nuclear: { hx: 72.0, hy: 67.0, side: "right", cy: 74, haloR: 8.5 },
    },
  },
  ai_edge_devices: {
    lightImg: "/anatomy/ai_edge_devices_light.jpg",
    darkImg: "/anatomy/ai_edge_devices_dark.jpg",
    lightAnchors: {
      edge_optics: { hx: 48.0, hy: 25.0, side: "left", cy: 20, haloR: 8.5 },
      edge_soc: { hx: 48.0, hy: 59.0, side: "left", cy: 52, haloR: 8.5 },
      edge_oem: { hx: 45.0, hy: 81.0, side: "left", cy: 82, haloR: 8.0 },
      edge_acoustic: { hx: 58.0, hy: 46.0, side: "right", cy: 34, haloR: 8.0 },
      edge_thermal: { hx: 53.0, hy: 71.0, side: "right", cy: 70, haloR: 8.5 },
    },
    darkAnchors: {
      edge_optics: { hx: 47.0, hy: 26.0, side: "left", cy: 20, haloR: 8.5 },
      edge_soc: { hx: 50.0, hy: 61.0, side: "left", cy: 52, haloR: 8.5 },
      edge_oem: { hx: 45.0, hy: 81.0, side: "left", cy: 82, haloR: 8.0 },
      edge_acoustic: { hx: 60.0, hy: 55.0, side: "right", cy: 36, haloR: 8.0 },
      edge_thermal: { hx: 52.0, hy: 70.0, side: "right", cy: 72, haloR: 8.5 },
    },
  },
  bci_med_robot: {
    lightImg: "/anatomy/bci_med_robot_light.jpg",
    darkImg: "/anatomy/bci_med_robot_dark.jpg",
    lightAnchors: {
      bci_chip: { hx: 46.5, hy: 33.0, side: "left", cy: 26, haloR: 8.5 },
      bci_decode: { hx: 43.0, hy: 55.0, side: "left", cy: 66, haloR: 8.5 },
      bci_arm: { hx: 62.5, hy: 45.0, side: "right", cy: 32, haloR: 9.0 },
      bci_imaging: { hx: 54.0, hy: 77.0, side: "right", cy: 74, haloR: 8.5 },
    },
    darkAnchors: {
      bci_chip: { hx: 40.5, hy: 37.5, side: "left", cy: 26, haloR: 8.5 },
      bci_decode: { hx: 40.5, hy: 60.0, side: "left", cy: 66, haloR: 8.5 },
      bci_arm: { hx: 64.5, hy: 43.0, side: "right", cy: 32, haloR: 9.0 },
      bci_imaging: { hx: 62.0, hy: 76.5, side: "right", cy: 74, haloR: 8.5 },
    },
  },
  uhv_smart_grid: {
    lightImg: "/anatomy/uhv_smart_grid_light.jpg",
    darkImg: "/anatomy/uhv_smart_grid_dark.jpg",
    lightAnchors: {
      grid_trans: { hx: 40.5, hy: 36.0, side: "left", cy: 24, haloR: 8.5 },
      grid_gis: { hx: 38.0, hy: 63.0, side: "left", cy: 66, haloR: 8.5 },
      grid_line: { hx: 50.0, hy: 20.0, side: "right", cy: 20, haloR: 8.0 },
      grid_vpp: { hx: 50.0, hy: 49.0, side: "right", cy: 48, haloR: 8.5 },
      grid_storage: { hx: 61.0, hy: 59.0, side: "right", cy: 76, haloR: 8.5 },
    },
    darkAnchors: {
      grid_line: { hx: 36.5, hy: 29.0, side: "left", cy: 22, haloR: 8.5 },
      grid_gis: { hx: 41.5, hy: 47.0, side: "left", cy: 52, haloR: 8.5 },
      grid_trans: { hx: 50.5, hy: 59.5, side: "left", cy: 80, haloR: 9.0 },
      grid_vpp: { hx: 57.5, hy: 34.0, side: "right", cy: 30, haloR: 8.5 },
      grid_storage: { hx: 67.0, hy: 48.0, side: "right", cy: 68, haloR: 8.5 },
    },
  },
};
