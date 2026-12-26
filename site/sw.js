// Consultation hors connexion : le réseau passe toujours en premier, la copie ne sert que s'il ne répond pas.
const BOITE = "bra-1", BASE = ["./", "data.json", "stations.json", "carte.json", "leaflet.js", "leaflet.css", "icone-192.png"];
self.addEventListener("install", e => { self.skipWaiting(); e.waitUntil(caches.open(BOITE).then(c => Promise.allSettled(BASE.map(u => c.add(u))))); });
self.addEventListener("activate", e => e.waitUntil(caches.keys().then(l => Promise.all(l.filter(k => k !== BOITE).map(k => caches.delete(k)))).then(() => self.clients.claim())));
const limite = (p, ms) => new Promise((ok, ko) => { const t = setTimeout(() => ko(new Error("trop long")), ms); p.then(v => { clearTimeout(t); ok(v); }, ko); });
self.addEventListener("fetch", e => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== location.origin) return;
  const pdf = u.pathname.endsWith(".pdf"), json = u.pathname.endsWith("data.json"), cle = pdf ? u.href : u.origin + u.pathname;
  const reseau = fetch(e.request).then(async r => {
    if (r.status === 200) {
      const copie = r.clone(), c = await caches.open(BOITE);
      // un seul PDF par massif : l'ancien bulletin ne doit pas pouvoir ressortir
      if (pdf) for (const k of await c.keys()) if (new URL(k.url).pathname === u.pathname && k.url !== cle) await c.delete(k);
      await c.put(cle, copie);
    }
    return r;
  });
  e.waitUntil(reseau.catch(() => {}));
  e.respondWith((async () => {
    const copie = await (await caches.open(BOITE)).match(cle);
    if (!copie) return reseau;
    try { const r = await limite(reseau, pdf ? 20000 : 6000); if (r.status < 500) return r; } catch {}
    if (!json) return copie;
    const h = new Headers(copie.headers); h.set("x-hors-connexion", "1");
    return new Response(await copie.blob(), { status: 200, headers: h });
  })());
});
