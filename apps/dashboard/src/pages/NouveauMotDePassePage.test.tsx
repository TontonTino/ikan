import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import NouveauMotDePassePage, { erreurNouveauMotDePasse } from './NouveauMotDePassePage';
import app from '../App.tsx?raw';
import api from '../services/api.ts?raw';

describe('AD-04 — écran « Choisissez votre mot de passe »', () => {
  it('demande le mot de passe temporaire, le nouveau et sa confirmation, avec les bons autocomplete', () => {
    const html = renderToStaticMarkup(<NouveauMotDePassePage />);
    expect(html).toContain('Choisissez votre mot de passe');
    expect(html).toMatch(/id="nmdp-temporaire"[^>]*autoComplete="current-password"|autoComplete="current-password"[^>]*id="nmdp-temporaire"/i);
    expect(html.match(/new-password/g)?.length).toBe(2);
    expect(html).toContain('Se déconnecter');
  });

  it('contrôles locaux : longueur, différent du temporaire, confirmation', () => {
    expect(erreurNouveauMotDePasse('Temp-1234', 'court', 'court')).toMatch(/au moins 8/);
    expect(erreurNouveauMotDePasse('Temp-1234', '  Temp-1234 ', '  Temp-1234 ')).toMatch(/différent/);
    expect(erreurNouveauMotDePasse('Temp-1234', 'Nouveau-5678', 'Nouveau-567')).toMatch(/confirmation/);
    expect(erreurNouveauMotDePasse('Temp-1234', 'Nouveau-5678', 'Nouveau-5678')).toBeNull();
  });

  it('l’application n’affiche que cet écran tant que le mot de passe est temporaire', () => {
    expect(app).toMatch(/if \(user\.doit_changer_mot_de_passe\) return <NouveauMotDePassePage \/>;/);
  });

  it('un refus « mot de passe à changer » en cours de session relit le profil', () => {
    expect(api).toContain("'Choisissez votre nouveau mot de passe pour continuer.'");
    expect(app).toContain('addEventListener(EVENEMENT_MOT_DE_PASSE_A_CHANGER');
  });
});
