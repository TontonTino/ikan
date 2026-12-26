import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { MentionIndicatifVue } from './MentionIndicatif';
import { FIABILITE_PAR_DEFAUT } from '../../hooks/useFiabiliteIA';
import modale from '../feedbacks/FeedbackTreatmentModal.tsx?raw';
import stats from '../../pages/stats/StatsAgencyView.tsx?raw';

const base = { cible: 0.75, exactitude_sentiment: null, avis: null, source: null, date: null };

describe('IA-08 — mention « indicatif »', () => {
  it('affichée tant que l’analyse n’est pas jugée fiable, avec la raison au survol et pour les lecteurs d’écran', () => {
    const raison = 'La fiabilité de l’analyse n’a pas encore été mesurée sur de vrais avis annotés.';
    const html = renderToStaticMarkup(<MentionIndicatifVue fiabilite={{ ...base, statut: 'indicatif', raison }} />);
    expect(html).toContain('indicatif');
    expect(html).toContain(`title="${raison.replace(/’/g, '’')}"`);
    expect(html).toContain('ui-sr-only');
  });

  it('absente quand l’analyse est fiable, ou pendant le chargement', () => {
    expect(renderToStaticMarkup(<MentionIndicatifVue fiabilite={{ ...base, statut: 'fiable', raison: 'ok' }} />)).toBe('');
    expect(renderToStaticMarkup(<MentionIndicatifVue fiabilite={null} />)).toBe('');
  });

  it('par prudence, une erreur réseau vaut « indicatif »', () => {
    expect(FIABILITE_PAR_DEFAUT.statut).toBe('indicatif');
  });

  it('accompagne le ton d’un avis et la répartition des tons', () => {
    expect(modale).toContain('{feedback.analyse_ia?.sentiment && <MentionIndicatif />}');
    expect(stats).toContain('action={<MentionIndicatif />}');
  });
});
