/**
 * GET /health du serveur client : état et VERSION DÉPLOYÉE (commit), comme l'API, YAM et la veille.
 *
 * Le fichier .ikan-version.json est écrit à la racine du dépôt par scripts/deployer-ec2.sh avant le redémarrage des services ;
 * il est cherché en remontant depuis ce dossier, ou lu à l'adresse IKAN_VERSION_FICHIER. Absent : commit « inconnu ».
 * Seuls le commit court et la date sont exposés (qui a déployé reste interne au serveur). Réponse jamais mise en cache.
 */
import { existsSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const NOM_FICHIER = '.ikan-version.json';
const COMMIT_VALIDE = /^[0-9a-f]{7,40}$/;
const INCONNUE = Object.freeze({ commit: 'inconnu', deploye_le: null });

function trouverFichier(depart, env) {
  if (env.IKAN_VERSION_FICHIER) return env.IKAN_VERSION_FICHIER;
  let dossier = depart;
  for (;;) {
    const candidat = path.join(dossier, NOM_FICHIER);
    if (existsSync(candidat)) return candidat;
    const parent = path.dirname(dossier);
    if (parent === dossier) return null;
    dossier = parent;
  }
}

/** { commit: 'abc1234', deploye_le: '2026-…' } ou { commit: 'inconnu', deploye_le: null }. */
export function lireVersion({ depart = path.dirname(fileURLToPath(import.meta.url)), env = process.env } = {}) {
  const fichier = trouverFichier(depart, env);
  if (!fichier) return { ...INCONNUE };
  try {
    const donnees = JSON.parse(readFileSync(fichier, 'utf8'));
    const commit = String(donnees?.commit ?? '').toLowerCase();
    if (!COMMIT_VALIDE.test(commit)) return { ...INCONNUE };
    return { commit: commit.slice(0, 7), deploye_le: typeof donnees.deploye_le === 'string' ? donnees.deploye_le : null };
  } catch {
    return { ...INCONNUE };
  }
}

/** Entoure le gestionnaire d'Astro : GET/HEAD /health répond ici, tout le reste passe tel quel. */
export function avecSante(handler, version = lireVersion()) {
  const corps = JSON.stringify({ status: 'ok', service: 'ikan-client', ...version });
  return (req, res, ...reste) => {
    const chemin = (req.url || '').split('?')[0];
    if (chemin === '/health' && (req.method === 'GET' || req.method === 'HEAD')) {
      res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' });
      res.end(req.method === 'HEAD' ? undefined : corps);
      return;
    }
    return handler(req, res, ...reste);
  };
}
