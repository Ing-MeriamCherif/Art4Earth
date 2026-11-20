import type { Condition } from "@/lib/contracts";

/**
 * Tunisia's water heritage shown on the map next to the AI-detected jessour.
 * Data: public/data/patrimoine_tunisie.geojson, built by vision-model/pipeline/mock_patrimoine_tunisie.py
 * (OSM positions + known monuments + regional placement rules). Each feature states its source in `basis`.
 */
export type HeritageType =
  | "barrage" | "lac" | "seuil" | "jessr_sim" | "tabia" | "meskat" | "majel" | "fesguia" | "citerne"
  | "puits" | "source" | "oasis" | "foggara" | "aqueduc";
export type LayerKey = "jessr" | HeritageType;

export interface HeritageProps {
  id: string;
  type: HeritageType;
  name: string;
  condition: Condition;
  capacity_m3: number | null;
  lat: number;
  lon: number;
  region?: string;
  /** Key facts chosen per type (capacity, silting, year, river, palms...), already formatted in French. */
  facts: [string, string][];
  basis: string;
}

export interface HeritageFeature {
  type: "Feature";
  geometry: { type: "Point"; coordinates: [number, number] } | { type: "LineString"; coordinates: [number, number][] };
  properties: HeritageProps;
}

export interface HeritageCollection {
  type: "FeatureCollection";
  metadata: {
    counts: Partial<Record<HeritageType, number>>;
    by_category?: Record<string, number>;
    official?: { grands_barrages: number; barrages_collinaires: number; lacs_collinaires: number; oasis: number };
  };
  features: HeritageFeature[];
}

/** Letter drawn in each marker; colour stays the condition, like the jessour. */
export const HERITAGE: Record<HeritageType, { label: string; plural: string; glyph: string; about: string }> = {
  barrage: {
    label: "Barrage", plural: "Barrages", glyph: "B",
    about: "Barrage en terre, en enrochement ou en béton qui stocke les crues et alimente l'irrigation, l'eau potable ou la nappe.",
  },
  lac: {
    label: "Lac collinaire", plural: "Lacs collinaires", glyph: "L",
    about: "Petite retenue en tête de bassin : elle capte le ruissellement et protège les barrages en aval de l'envasement.",
  },
  seuil: {
    label: "Seuil de recharge", plural: "Seuils de recharge", glyph: "S",
    about: "Seuil en gabions posé en travers de l'oued : il ralentit la crue pour qu'elle s'infiltre.",
  },
  jessr_sim: {
    label: "Jessour (inventaire)", plural: "Jessour (inventaire)", glyph: "J",
    about: "Chaîne de digues en pierre sèche barrant un talweg des monts du Dahar ; chaque digue retient l'eau et la terre d'une terrasse cultivée.",
  },
  tabia: {
    label: "Tabia", plural: "Tabias", glyph: "T",
    about: "Banquette de terre (50 à 150 m, 1 à 2 m de haut) sur le piémont : le cousin des jessour en zone peu pentue.",
  },
  meskat: {
    label: "Meskat", plural: "Meskat", glyph: "K",
    about: "Système du Sahel : un impluvium nu (le meskat) envoie son ruissellement vers un champ d'oliviers en contrebas (le manga).",
  },
  majel: {
    label: "Majel", plural: "Majels", glyph: "M",
    about: "Citerne enterrée près des maisons, remplie par le ruissellement d'un impluvium. Eau de boisson et du bétail.",
  },
  fesguia: {
    label: "Fesguia", plural: "Fesguias", glyph: "F",
    about: "Grand bassin maçonné, ouvert ou voûté, à usage collectif, souvent lié aux ksour et aux maisons de Djerba.",
  },
  citerne: {
    label: "Citerne", plural: "Citernes", glyph: "C",
    about: "Citerne ou réservoir couvert, des ouvrages antiques aux réservoirs d'eau potable.",
  },
  puits: {
    label: "Puits", plural: "Puits", glyph: "P",
    about: "Puits de surface (bir) creusé dans le lit d'un oued ou près d'un village, alimenté par la nappe.",
  },
  source: {
    label: "Source", plural: "Sources", glyph: "A",
    about: "Source (aïn) : point d'eau naturel, souvent aménagé d'un bassin.",
  },
  oasis: {
    label: "Oasis (séguias)", plural: "Oasis (séguias)", glyph: "O",
    about: "Réseau de séguias qui partage l'eau des sources ou des forages entre les jardins d'une palmeraie, selon des tours d'eau ancestraux.",
  },
  foggara: {
    label: "Foggara", plural: "Foggaras", glyph: "G",
    about: "Galerie drainante souterraine qui amène l'eau de la nappe par gravité jusqu'aux jardins.",
  },
  aqueduc: {
    label: "Aqueduc", plural: "Aqueducs", glyph: "Q",
    about: "Ouvrage de transport d'eau sur de longues distances, comme l'aqueduc romain de Zaghouan à Carthage.",
  },
};

export const HERITAGE_TYPES = Object.keys(HERITAGE) as HeritageType[];

/** Large dams (id GB...) are drawn bigger than hill dams. */
export const isMajor = (id: string) => id.startsWith("GB");

/** Whole country, for the national view. */
export const TUNISIA_BOUNDS: [[number, number], [number, number]] = [[30.2, 7.5], [37.4, 11.6]];
/** Zone where the AI catalogue (real detections) exists. */
export const ZONE_IA: [[number, number], [number, number]] = [[33.20, 10.14], [33.29, 10.25]];
