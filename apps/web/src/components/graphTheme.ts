import { useSyncExternalStore } from "react";

export type GraphRole = "player" | "coach" | "agent" | "club" | "person";

export type GraphPalette = {
  text: string;
  labelBackground: string;
  roles: Record<GraphRole, { fill: string; border: string }>;
  centerBorder: string;
  nucleusBorder: string;
  focusBorder: string;
  focusGlow: string;
  neighborBorder: string;
  edge: string;
  edgeArrow: string;
  edgeRelated: string;
  edgeHover: string;
  edgeSelected: string;
  path: string;
  pathStep: string;
};

const dark: GraphPalette = {
  text: "#c9d4df",
  labelBackground: "#101a24",
  roles: {
    player: { fill: "#22b9b8", border: "#83e6e0" },
    coach: { fill: "#c69c65", border: "#e9c392" },
    agent: { fill: "#a38bc7", border: "#cfb9e8" },
    club: { fill: "#567c9b", border: "#96b5cf" },
    person: { fill: "#25384a", border: "#46627a" },
  },
  centerBorder: "#eef5f7",
  nucleusBorder: "#f1c77d",
  focusBorder: "#eaf8f7",
  focusGlow: "#66dfd8",
  neighborBorder: "#b6d9da",
  edge: "#30465a",
  edgeArrow: "#526c82",
  edgeRelated: "#78bfc0",
  edgeHover: "#a5eee3",
  edgeSelected: "#22c7c9",
  path: "#5ddbd4",
  pathStep: "#b4f6e9",
};

const light: GraphPalette = {
  text: "#1d2b36",
  labelBackground: "#ffffff",
  roles: {
    player: { fill: "#14a3a2", border: "#0b7372" },
    coach: { fill: "#c08a45", border: "#8f6127" },
    agent: { fill: "#8a6cc0", border: "#634a96" },
    club: { fill: "#4b7395", border: "#2f5675" },
    person: { fill: "#9fb3c4", border: "#6f8799" },
  },
  centerBorder: "#0f1d26",
  nucleusBorder: "#d89a2b",
  focusBorder: "#0f1d26",
  focusGlow: "#0e9c99",
  neighborBorder: "#3f6f73",
  edge: "#a9b9c5",
  edgeArrow: "#7d909e",
  edgeRelated: "#3c9a9b",
  edgeHover: "#2b8f8c",
  edgeSelected: "#0e9c99",
  path: "#0e9c99",
  pathStep: "#0b6f6d",
};

const subscribe = (onChange: () => void) => {
  const observer = new MutationObserver(onChange);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
  return () => observer.disconnect();
};

export function useIsDarkTheme(): boolean {
  return useSyncExternalStore(subscribe, () => document.documentElement.classList.contains("dark"));
}

/** The graph palette for the theme currently set on <html>. */
export function useGraphPalette(): GraphPalette {
  return useIsDarkTheme() ? dark : light;
}
