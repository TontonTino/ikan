import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { useAuthStore } from '../stores/authStore';
import ParametresPage, { SyntheseHebdoCarte } from './ParametresPage';
import source from './ParametresPage.tsx?raw';

const rendu = (role: 'cx_manager' | 'agency_manager' | 'admin' | 'rh', extra: Record<string, unknown> = {}) => {
  useAuthStore.setState({
    user: { id: 'u1', nom: 'Mansour', prenom: 'Leila', email: 'leila@exemple.tn', role, organisation_id: 'o1', delai_alerte_negatif_heures: 24, ...extra } as never,
  } as never);
  return renderToStaticMarkup(<ParametresPage />);
};

const champs = (html: string) => [...html.matchAll(/<input[^>]*\sid="([^"]+)"/g)].map((m) => m[1]);
const etiquettes = (html: string) => [...html.matchAll(/<label[^>]*\sfor="([^"]+)"/g)].map((m) => m[1]);

describe('Paramètres du compte — libellés des champs', () => {
  it.each(['cx_manager', 'agency_manager'] as const)('chaque champ est relié à son libellé (%s)', (role) => {
    const html = rendu(role);
    const ids = champs(html);
    expect(ids.length).toBeGreaterThanOrEqual(6);
    // chaque <label for> désigne un champ existant, et chaque champ a son libellé
    for (const cible of etiquettes(html)) expect(ids).toContain(cible);
    for (const id of ids) expect(etiquettes(html)).toContain(id);
  });

  it('identifiants uniques', () => {
    const ids = champs(rendu('cx_manager'));
    expect(new Set(ids).size).toBe(ids.length);
  });
});


const carte = (props: Partial<React.ComponentProps<typeof SyntheseHebdoCarte>> = {}) => renderToStaticMarkup(
  <SyntheseHebdoCarte reseau={false} active enCours={false} message={null} onBasculer={() => {}} {...props} />);
const coche = /role="switch"[^>]*checked=""|checked=""[^>]*role="switch"/;

describe('Paramètres du compte — synthèse hebdomadaire (IA-07)', () => {
  it('chef d’agence : interrupteur activé, synthèse de son agence, sans commentaire de client', () => {
    const html = carte();
    expect(html).toContain('Synthèse hebdomadaire');
    expect(html).toContain('de votre agence');
    expect(html).toMatch(coche);
    expect(html).toContain('Activée');
    expect(html).toContain('Aucun commentaire de client n’y figure');
  });

  it('CX Manager : synthèse du réseau ; désabonné : « Désactivée »', () => {
    expect(carte({ reseau: true })).toContain('de tout le réseau');
    const html = carte({ active: false });
    expect(html).toContain('Désactivée');
    expect(html).not.toMatch(coche);
  });

  it('pendant l’enregistrement, l’interrupteur est bloqué ; le message s’affiche ensuite', () => {
    expect(carte({ enCours: true })).toContain('disabled=""');
    expect(carte({ message: { type: 'succes', texte: 'Vous ne recevrez plus la synthèse.' } })).toContain('Vous ne recevrez plus la synthèse.');
  });

  it('seuls le chef d’agence et le CX Manager voient la carte', () => {
    expect(source).toMatch(/const recoitSynthese = user\?\.role === 'agency_manager' \|\| user\?\.role === 'cx_manager';/);
    expect(source).toContain('{recoitSynthese && (');
  });
});
