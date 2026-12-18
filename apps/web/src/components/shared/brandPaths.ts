export const BRAND_VIEWBOX = "0 0 32 32";
export const BRAND_P_STEM_PATH =
  "M7 8.5C7 6.01 9.01 4 11.5 4H13.4V8.6H12.6V23.2L7 28V8.5Z";
export const BRAND_P_FACET_PATH = "M12.6 15.6H16.6L12.6 19.6Z";
export const BRAND_P_LOOP_PATH =
  "M12.2 4H18.4C23.15 4 26.5 7.12 26.5 11.75C26.5 16.38 23.15 19.5 18.4 19.5H14.5L16.7 14.9H18.2C20.25 14.9 21.6 13.65 21.6 11.75C21.6 9.85 20.25 8.6 18.2 8.6H12.2V4Z";
export const BRAND_P_APEX_PATH =
  "M25.8 3.3C26.96 3.3 27.9 4.24 27.9 5.4C27.9 6.56 26.96 7.5 25.8 7.5C24.64 7.5 23.7 6.56 23.7 5.4C23.7 4.24 24.64 3.3 25.8 3.3Z";

export const paths = [
  BRAND_P_STEM_PATH,
  BRAND_P_FACET_PATH,
  BRAND_P_LOOP_PATH,
  BRAND_P_APEX_PATH,
] as const;

export const brandStemAxis = { gradientUnits: "userSpaceOnUse", x1: 7, y1: 28, x2: 14, y2: 4 } as const;
export const brandLoopAxis = { gradientUnits: "userSpaceOnUse", x1: 11, y1: 4, x2: 26.5, y2: 19.5 } as const;
