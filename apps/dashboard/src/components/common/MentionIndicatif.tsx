import React from 'react';
import type { FiabiliteIA } from '../../types';
import { useFiabiliteIA } from '../../hooks/useFiabiliteIA';

/*
 * IA-08 — mention « indicatif » à côté d'un résultat de l'analyse automatique (ton d'un avis, répartition des tons), tant que la
 * fiabilité n'est pas mesurée sur de vrais avis ou reste sous la cible fixée par la MOA. Rien quand l'analyse est jugée fiable.
 * La raison, en clair, est lisible au survol et par les lecteurs d'écran.
 */
export function MentionIndicatifVue({ fiabilite }: { fiabilite: FiabiliteIA | null }) {
  if (!fiabilite || fiabilite.statut !== 'indicatif') return null;
  return (
    <span className="mention-indicatif" title={fiabilite.raison}>
      indicatif
      <span className="ui-sr-only"> : {fiabilite.raison}</span>
    </span>
  );
}

export default function MentionIndicatif() {
  return <MentionIndicatifVue fiabilite={useFiabiliteIA()} />;
}
