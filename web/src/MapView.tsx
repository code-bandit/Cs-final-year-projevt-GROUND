import { useEffect, useRef } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { cellToBoundary } from "h3-js";
import type { Level, Prediction } from "./api";

export const LEVEL_COLOUR: Record<Level, string> = {
  Warning: "#c62828",
  Watch: "#ef8f00",
  "No alert": "#2e7d32",
  "Insufficient data": "#6d6d6d",
};

interface Props {
  predictions: Prediction[];
  selected: string | null;
  onSelect: (cellId: string) => void;
}

/** H3 cells drawn from their ids (h3-js), coloured by level; grey hatched = insufficient data. */
export function MapView({ predictions, selected, onSelect }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const layer = useRef<L.LayerGroup | null>(null);

  useEffect(() => {
    if (!box.current || map.current) return;
    map.current = L.map(box.current, { zoomControl: true }).setView([6.51, 3.385], 13);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 18,
      attribution: "© OpenStreetMap contributors",
    }).addTo(map.current);
    layer.current = L.layerGroup().addTo(map.current);
  }, []);

  useEffect(() => {
    const g = layer.current;
    if (!g || !map.current) return;
    g.clearLayers();
    const bounds: L.LatLngExpression[] = [];
    for (const p of predictions) {
      const ring = cellToBoundary(p.cellId) as [number, number][];
      bounds.push(...ring);
      const poly = L.polygon(ring, {
        color: p.cellId === selected ? "#111" : "#fff",
        weight: p.cellId === selected ? 3 : 1,
        fillColor: LEVEL_COLOUR[p.level],
        fillOpacity: p.level === "Insufficient data" ? 0.35 : 0.55,
        dashArray: p.level === "Insufficient data" ? "4 4" : undefined,
      });
      poly.bindTooltip(`${p.level} · score ${p.score.toFixed(2)}`);
      poly.on("click", () => onSelect(p.cellId));
      poly.addTo(g);
    }
    if (bounds.length && !selected) map.current.fitBounds(L.latLngBounds(bounds), { padding: [10, 10] });
  }, [predictions, selected, onSelect]);

  return <div ref={box} className="map" />;
}
