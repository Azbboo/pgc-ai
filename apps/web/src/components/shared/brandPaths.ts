export const BRAND_VIEWBOX = "0 0 32 32";
export const BRAND_P_STEM_PATH =
  "M6 9L11 4H17L12 9V22L6 28ZM14 9L19 4H20.5L26 9.5V13.5L21 18.5H13.5V13.5H19L21 11.5V9Z";
export const BRAND_P_FACET_PATH = "M12 18.5H17L12 23.5Z";
export const BRAND_P_APEX_PATH = "M26 4L28 6L26 8L24 6Z";

export const paths = [BRAND_P_STEM_PATH, BRAND_P_FACET_PATH, BRAND_P_APEX_PATH] as const;
export const brandAxis = { gradientUnits: "userSpaceOnUse", x1: 6, y1: 26, x2: 26, y2: 6 } as const;
