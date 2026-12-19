import type { MetadataRoute } from "next";

export const dynamic = "force-static";
const BASE = process.env.NEXT_PUBLIC_BASE_PATH || "";

// Lets the site be added to the iPhone/Android home screen and open full-screen like an app.
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Sports Intelligence",
    short_name: "Sports Intel",
    description: "NBA and European football projections, accuracy tracking and market comparison.",
    start_url: `${BASE}/`,
    scope: `${BASE}/`,
    display: "standalone",
    background_color: "#0b0e12",
    theme_color: "#0b0e12",
    icons: [
      { src: `${BASE}/icon-192.png`, sizes: "192x192", type: "image/png" },
      { src: `${BASE}/icon-512.png`, sizes: "512x512", type: "image/png" },
    ],
  };
}
