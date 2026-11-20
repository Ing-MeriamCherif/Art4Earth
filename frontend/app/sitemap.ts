import type { MetadataRoute } from "next";

const BASE = process.env.PUBLIC_URL ?? "http://localhost:3000";
export default function sitemap(): MetadataRoute.Sitemap {
  return ["", "/carte", "/top", "/memoire", "/circuit", "/analyse", "/methode"].map((p) => ({ url: `${BASE}${p}`, changeFrequency: "weekly" }));
}
