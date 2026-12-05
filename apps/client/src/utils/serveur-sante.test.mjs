// GET /health du serveur client : état et commit déployé (serveur/sante.mjs). Sans build ni réseau extérieur.
// Lancer : npm test
import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { avecSante, lireVersion } from '../../serveur/sante.mjs';

const dossier = mkdtempSync(path.join(tmpdir(), 'ikan-sante-'));
const ecrire = (contenu) => { const f = path.join(dossier, `${Math.random()}.json`); writeFileSync(f, contenu); return f; };

test('lit le commit court et la date du fichier de version', () => {
  const f = ecrire(JSON.stringify({ commit: '0123456789ABCDEF0123456789abcdef01234567', deploye_le: '2026-12-05T10:00:00Z', deploye_par: 'x' }));
  assert.deepEqual(lireVersion({ env: { IKAN_VERSION_FICHIER: f } }), { commit: '0123456', deploye_le: '2026-12-05T10:00:00Z' });
});

test('fichier absent, illisible ou commit invalide : « inconnu »', () => {
  for (const f of [path.join(dossier, 'absent.json'), ecrire('pas du json'), ecrire('{"commit":"<b>"}'), ecrire('[]'), ecrire('null')]) {
    assert.deepEqual(lireVersion({ env: { IKAN_VERSION_FICHIER: f } }), { commit: 'inconnu', deploye_le: null });
  }
});

test('GET /health répond sans passer par Astro ; les autres adresses passent', async () => {
  let appelsAstro = 0;
  const astro = (req, res) => { appelsAstro += 1; res.writeHead(200); res.end('astro'); };
  const serveur = http.createServer(avecSante(astro, { commit: 'abc1234', deploye_le: null })).listen(0);
  await new Promise((r) => serveur.once('listening', r));
  const base = `http://127.0.0.1:${serveur.address().port}`;
  try {
    const sante = await fetch(`${base}/health?x=1`);
    assert.equal(sante.status, 200);
    assert.equal(sante.headers.get('cache-control'), 'no-store');
    assert.deepEqual(await sante.json(), { status: 'ok', service: 'ikan-client', commit: 'abc1234', deploye_le: null });
    assert.equal(appelsAstro, 0);
    assert.equal(await (await fetch(`${base}/feedback/abc`)).text(), 'astro');
    assert.equal((await fetch(`${base}/health`, { method: 'POST' })).status, 200);   // POST /health : laissé à Astro
    assert.equal(appelsAstro, 2);
  } finally {
    serveur.close();
  }
});
