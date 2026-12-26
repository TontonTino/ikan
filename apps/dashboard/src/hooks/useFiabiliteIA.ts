import { useEffect, useState } from 'react';
import { systemApi } from '../services/api';
import type { FiabiliteIA } from '../types';

/*
 * IA-08 — fiabilité de l'analyse du sentiment, lue UNE fois par session (la mesure ne change qu'à un déploiement).
 * En cas d'erreur réseau : prudence, on affiche « indicatif » plutôt que rien.
 */
export const FIABILITE_PAR_DEFAUT: FiabiliteIA = {
  statut: 'indicatif',
  raison: 'La fiabilité de l’analyse n’a pas pu être vérifiée.',
  cible: 0.75, exactitude_sentiment: null, avis: null, source: null, date: null,
};

let enCache: Promise<FiabiliteIA> | null = null;

export function chargerFiabiliteIA(): Promise<FiabiliteIA> {
  if (!enCache) {
    enCache = systemApi.fiabiliteIA().then((r) => r.data).catch(() => {
      enCache = null;           // nouvel essai au prochain affichage
      return FIABILITE_PAR_DEFAUT;
    });
  }
  return enCache;
}

export function useFiabiliteIA(): FiabiliteIA | null {
  const [fiabilite, setFiabilite] = useState<FiabiliteIA | null>(null);
  useEffect(() => {
    let actif = true;
    void chargerFiabiliteIA().then((f) => { if (actif) setFiabilite(f); });
    return () => { actif = false; };
  }, []);
  return fiabilite;
}
