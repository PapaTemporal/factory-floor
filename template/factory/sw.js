// A paired device's copy of one page, for when the board's computer can't be reached. Opening the board when nothing
// answers (a Wi-Fi that keeps devices apart, the computer asleep or elsewhere) shows offline.html instead of the
// browser's own error. Only on the encrypted port: a browser runs this only for a page served over https.
// Change the name when offline.html changes: that is what has a device fetch it again.
const KEPT = 'factory-offline-2', PAGE = 'offline.html';

async function keep() {
  await (await caches.open(KEPT)).add(new Request(PAGE, { cache: 'reload' }));
  await self.skipWaiting();
}
async function clear() {              // what an earlier version kept; another page's caches on this address are its own
  for (const name of await caches.keys()) if (name.startsWith('factory-offline-') && name !== KEPT) await caches.delete(name);
  await self.clients.claim();
}
async function answer(request) {
  try { return await fetch(request); } catch { return (await caches.match(PAGE)) || Response.error(); }
}
self.addEventListener('install', (event) => event.waitUntil(keep()));
self.addEventListener('activate', (event) => event.waitUntil(clear()));
self.addEventListener('fetch', (event) => { if (event.request.mode === 'navigate') event.respondWith(answer(event.request)); });
