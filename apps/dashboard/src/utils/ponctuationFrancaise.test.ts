import { describe, expect, it } from 'vitest';
import { ponctuationFrancaise } from './ponctuationFrancaise';

describe('ponctuationFrancaise', () => {
  it('lie le signe double au mot qui le précède', () => {
    expect(ponctuationFrancaise('Quels sont les problèmes récurrents ?')).toBe(
      'Quels sont les problèmes récurrents\u202f?',
    );
    expect(ponctuationFrancaise('Attention !')).toBe('Attention\u202f!');
    expect(ponctuationFrancaise('Périmètre : une agence')).toBe('Périmètre\u202f: une agence');
  });

  it('laisse intact un texte sans espace avant le signe', () => {
    expect(ponctuationFrancaise('Faites-moi un résumé')).toBe('Faites-moi un résumé');
    expect(ponctuationFrancaise('10:30')).toBe('10:30');
    expect(ponctuationFrancaise('https://ikanai.bf')).toBe('https://ikanai.bf');
  });

  it('traite tous les signes d’une même phrase', () => {
    expect(ponctuationFrancaise('Vrai ? Faux ! Bref : non.')).toBe(
      'Vrai\u202f? Faux\u202f! Bref\u202f: non.',
    );
  });

  it('ne retouche pas une espace déjà insécable', () => {
    expect(ponctuationFrancaise('Déjà\u202f?')).toBe('Déjà\u202f?');
    expect(ponctuationFrancaise('Déjà\u00a0?')).toBe('Déjà\u00a0?');
  });
});
