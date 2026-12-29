// Vue 3D d'un itinéraire : relief et photos de l'IGN, tracé posé sur la montagne.
// ouvrir(boite, morceaux, options) rend { fond, pentes, recentrer, point, fermer }. Lève une erreur sans WebGL 2.
import * as ml from "./maplibre-gl.mjs";
ml.setWorkerUrl(new URL("./maplibre-gl-worker.mjs", import.meta.url).href);
ml.setMaxParallelImageRequests(24);
const M = 20037508.342789244, rad = Math.PI / 180;
const tuile = (couche, format) => (z, x, y) => `https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&LAYER=${couche}&STYLE=normal&TILEMATRIXSET=PM&TILEMATRIX=${z}&TILECOL=${x}&TILEROW=${y}&FORMAT=image/${format}`;
const PHOTO = tuile("ORTHOIMAGERY.ORTHOPHOTOS", "jpeg"), PLAN = tuile("GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2", "png"), PENTES = tuile("GEOGRAPHICALGRIDSYSTEMS.SLOPES.MOUNTAIN", "png");
const source = (f, maxzoom) => ({ type: "raster", tiles: [f("{z}", "{x}", "{y}")], tileSize: 256, maxzoom, attribution: "© IGN" });

// Altitudes brutes de l'IGN, traduites pour MapLibre. Si l'IGN tarde plus de 3 s : relief mondial, moins fin
const secours = async (z, x, y, signal) => (await fetch(`https://s3.amazonaws.com/elevation-tiles-prod/terrarium/${z}/${x}/${y}.png`, { signal })).arrayBuffer();
ml.addProtocol("ign", async (q, ab) => {
  const [z, x, y] = q.url.slice(6).split("/").map(Number), t = 2 * M / 2 ** z, x0 = -M + x * t, y1 = M - y * t;
  const stop = new AbortController(), fin = () => stop.abort(), minuteur = setTimeout(fin, 3000);
  ab.signal.addEventListener("abort", fin);
  try {
    const r = await fetch(`https://data.geopf.fr/wms-r?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=ELEVATION.ELEVATIONGRIDCOVERAGE.HIGHRES&STYLES=&CRS=EPSG:3857&BBOX=${x0},${y1 - t},${x0 + t},${y1}&WIDTH=256&HEIGHT=256&FORMAT=image/x-bil;bits=32`, { signal: stop.signal }), b = await r.arrayBuffer();
    if (!r.ok || b.byteLength !== 262144) throw 0;
    const v = new Float32Array(b), p = new Uint8ClampedArray(262144);
    for (let i = 0; i < 65536; i++) {
      if (!(v[i] > -500 && v[i] < 5000)) throw 0;
      const h = v[i] + 32768, f = Math.floor(h);
      p[4 * i] = f >> 8; p[4 * i + 1] = f & 255; p[4 * i + 2] = Math.floor((h - f) * 256); p[4 * i + 3] = 255;
    }
    return { data: await createImageBitmap(new ImageData(p, 256, 256), { premultiplyAlpha: "none", colorSpaceConversion: "none" }) };
  } catch (e) {
    if (ab.signal.aborted) throw e;
    return { data: await secours(z, x, y, ab.signal) };
  } finally { clearTimeout(minuteur); ab.signal.removeEventListener("abort", fin); }
});

// Images chargées d'avance : le navigateur les garde, elles s'affichent ensuite sans attendre
function avance(signal) {
  const vues = new Set(), file = []; let actifs = 0;
  const suite = () => { while (actifs < 6 && file.length && !signal.aborted) { actifs++; fetch(file.shift(), { signal }).then(r => r.arrayBuffer()).catch(() => {}).finally(() => { actifs--; suite(); }); } };
  return (liste, dabord) => { const n = liste.filter(u => !vues.has(u) && vues.add(u)); dabord ? file.unshift(...n) : file.push(...n); suite(); };
}

export function ouvrir(boite, morceaux, { pret, telephone } = {}) {
  const L = morceaux.flat(), bornes = new ml.LngLatBounds();
  for (const p of L) bornes.extend([p[0], p[1]]);
  const map = new ml.Map({
    container: boite, attributionControl: false, maxPitch: 78, minZoom: 9, maxZoom: 17, pixelRatio: Math.min(devicePixelRatio, 2), bounds: bornes, fitBoundsOptions: { padding: 50 },
    locale: { "NavigationControl.ZoomIn": "Zoomer", "NavigationControl.ZoomOut": "Dézoomer", "NavigationControl.ResetBearing": "Remettre le nord en haut", "AttributionControl.ToggleAttribution": "Afficher les sources" },
    style: {
      version: 8,
      sources: {
        photo: source(PHOTO, 18), plan: source(PLAN, 17), pentes: source(PENTES, 16),
        relief: { type: "raster-dem", tiles: ["ign://{z}/{x}/{y}"], tileSize: 256, maxzoom: 13, encoding: "terrarium", attribution: 'Relief © IGN, <a href="https://github.com/tilezen/joerd/blob/master/docs/attribution.md">Terrain Tiles</a>' },
        trace: { type: "geojson", data: { type: "Feature", properties: {}, geometry: { type: "MultiLineString", coordinates: morceaux.map(l => l.map(p => [p[0], p[1]])) } } }
      },
      layers: [
        { id: "ciel", type: "background", paint: { "background-color": "#c9d6df" } },
        { id: "photo", type: "raster", source: "photo", paint: { "raster-fade-duration": 0 } },
        { id: "plan", type: "raster", source: "plan", layout: { visibility: "none" }, paint: { "raster-fade-duration": 0 } },
        { id: "pentes", type: "raster", source: "pentes", layout: { visibility: "none" }, paint: { "raster-opacity": .5, "raster-fade-duration": 0 } },
        { id: "bord", type: "line", source: "trace", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#fff", "line-width": 8 } },
        { id: "trait", type: "line", source: "trace", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#d8321f", "line-width": 4.5 } }
      ],
      terrain: { source: "relief", exaggeration: 1 },
      sky: { "sky-color": "#3f8fd0", "horizon-color": "#d9ebf7", "fog-color": "#d9ebf7", "sky-horizon-blend": .6, "horizon-fog-blend": .6, "fog-ground-blend": .85 }
    }
  });
  map.addControl(new ml.AttributionControl({ compact: true }), "top-left");
  if (!telephone) map.addControl(new ml.NavigationControl({ visualizePitch: true }), "top-right");
  const a = L[0], h = L.reduce((x, p) => p[2] > x[2] ? p : x), cap = Math.atan2((h[0] - a[0]) * Math.cos(a[1] * rad), h[1] - a[1]) / rad;
  // Au départ : vu d'en bas, face au point le plus haut
  const recentrer = (ms = 800) => { const c = map.cameraForBounds(bornes, { padding: { top: 70, bottom: 60, left: 35, right: 35 }, bearing: cap }); map.easeTo({ center: c.center, zoom: Math.min(c.zoom, 15) - .15, bearing: cap, pitch: 62, duration: ms }); };
  const pin = (p, c) => { const e = document.createElement("div"); e.className = "pin"; e.style.background = c; return new ml.Marker({ element: e }).setLngLat([p[0], p[1]]).addTo(map); };
  const stop = new AbortController(), charger = avance(stop.signal);
  let plan = false, fini = false, mobile = null;
  const ici = f => { try { return map.coveringTiles({ tileSize: 256, minzoom: 9, maxzoom: 17, roundZoom: true }).map(t => f(t.canonical.z, t.canonical.x, t.canonical.y)); } catch { return []; } };
  // Autour du tracé, les photos des zooms suivants
  const couloir = () => {
    const u = new Set();
    for (const z of [14, 15, 16]) for (let i = 1; i < L.length; i++) for (let k = 0; k <= 4; k++) {
      const lon = L[i - 1][0] + (L[i][0] - L[i - 1][0]) * k / 4, lat = L[i - 1][1] + (L[i][1] - L[i - 1][1]) * k / 4, n = 2 ** z;
      u.add(PHOTO(z, Math.floor((lon + 180) / 360 * n), Math.floor((1 - Math.asinh(Math.tan(lat * rad)) / Math.PI) / 2 * n)));
    }
    return [...u].slice(0, 100);
  };
  const montre = () => { if (!fini) { fini = true; pret?.(); } };
  map.once("style.load", () => { recentrer(0); pin(a, "#189583"); pin(h, "#ffd23f"); setTimeout(montre, 12000); });
  map.once("idle", () => { montre(); charger(couloir()); });
  // À l'arrêt, l'autre fond (carte ou photo) se prépare pour la même vue
  map.on("idle", () => charger(ici(plan ? PHOTO : PLAN), true));
  map.on("error", e => console.log("vue 3D :", e.error?.message));
  const voir = (id, v) => map.setLayoutProperty(id, "visibility", v ? "visible" : "none");
  let bascule = 0;
  return {
    map, recentrer,
    fond(p) { // l'ancien fond reste affiché tant que le nouveau n'est pas prêt
      plan = p; const n = ++bascule, t = performance.now(); voir(p ? "plan" : "photo", true);
      if (p) return;
      const attendre = () => { if (n !== bascule) return; if (map.isSourceLoaded("photo") && performance.now() - t > 60 || performance.now() - t > 2500) voir("plan", false); else setTimeout(attendre, 60); };
      attendre();
    },
    pentes: v => voir("pentes", v),
    point(p) { mobile ? mobile.setLngLat([p[0], p[1]]) : mobile = pin(p, "#22305c"); },
    fermer() { stop.abort(); map.remove(); }
  };
}
