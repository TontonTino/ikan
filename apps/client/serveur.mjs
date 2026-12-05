/**
 * Serveur de production du client public (remplace `node ./dist/server/entry.mjs`, qui reste utilisable en secours).
 *
 * Il démarre le gestionnaire d'Astro (fichiers statiques + pages rendues côté serveur) tel quel, et l'entoure de
 * serveur/reponses.mjs : compression gzip/brotli des réponses texte, Cache-Control par type de fichier, en-têtes de sécurité
 * aussi sur les fichiers statiques. Aucune dépendance ajoutée (node:zlib). Variables lues : PORT, HOST, PUBLIC_API_URL.
 *
 * Lancement : npm run build && npm start        (production : unité systemd ikan-client, voir deploy/systemd/)
 */
import { createServer } from 'node:http';
import { adresseApi } from './serveur/adresse-api.mjs';
import { enTetesSecurite } from './serveur/entetes-securite.mjs';

// Production : l'adresse de l'API vient de PUBLIC_API_URL, sans repli codé en dur. Absente, on s'arrête AVANT de démarrer.
let apiUrl;
try {
  apiUrl = adresseApi(process.env.PUBLIC_API_URL, true);
} catch (erreur) {
  console.error(erreur.message);
  process.exit(1);
}
import { enveloppe } from './serveur/reponses.mjs';
import { avecSante } from './serveur/sante.mjs';

// L'entrée d'Astro démarre normalement son propre serveur à l'import : on le désactive pour récupérer seulement `handler`.
process.env.ASTRO_NODE_AUTOSTART = 'disabled';
const { handler } = await import('./dist/server/entry.mjs');

const port = process.env.PORT ? Number(process.env.PORT) : 4321;
const hote = process.env.HOST || '0.0.0.0';
const entetes = enTetesSecurite(apiUrl, true);

// GET /health (état + commit déployé) est servi avant Astro, avec les mêmes en-têtes de sécurité.
const serveur = createServer(enveloppe(avecSante(handler), { entetes }));
serveur.listen(port, hote, () => console.log(`[client] serveur démarré sur http://${hote}:${port} (compression et cache activés)`));

// Render arrête l'ancienne instance avec SIGTERM au déploiement : on laisse finir les requêtes en cours.
process.on('SIGTERM', () => {
  serveur.close(() => process.exit(0));
  setTimeout(() => process.exit(0), 10_000).unref();
});
