/* Cache de la page de réglage, pour qu'elle s'ouvre sans réseau : le réseau
 * d'abord (la dernière version quand il y en a), le cache sinon. Les caches
 * sont communs à tout le site : celui-ci ne nettoie que les siens. */
const PREFIXE = 'luciole-outil-', CACHE = PREFIXE + 'v8';
const FILES = ['./', './index.html', '../lien.js', './manifest.webmanifest', './icon.svg'];
self.addEventListener('install', e => e.waitUntil(caches.open(CACHE).then(c => c.addAll(FILES)).then(() => self.skipWaiting())));
self.addEventListener('activate', e => e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k.startsWith(PREFIXE) && k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim())));
self.addEventListener('fetch', e => {
  if (e.request.method !== 'GET') return;
  e.respondWith(fetch(e.request).then(r => { const copy = r.clone(); caches.open(CACHE).then(c => c.put(e.request, copy)); return r; }).catch(() => caches.match(e.request)));
});
