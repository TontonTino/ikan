// @ts-ignore — pas de types Node dans ce projet (même convention que styles/contraste.test.ts).
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

/*
 * Place du panneau YAM dans la page, janvier 2027.
 * Le panneau était posé par-dessus le tableau de bord : on lui demandait d'expliquer une courbe
 * que son ouverture venait de masquer. Sur grand écran, il pousse désormais le contenu.
 */

const layout: string = readFileSync(new URL('../../styles/layout.css', import.meta.url), 'utf8');
const global: string = readFileSync(new URL('../../styles/global.css', import.meta.url), 'utf8');
const tokens: string = readFileSync(new URL('../../styles/tokens.css', import.meta.url), 'utf8');

describe('panneau YAM : place dans la page', () => {
  it('la largeur du panneau est un jeton partagé, pas un nombre recopié', () => {
    expect(tokens).toMatch(/--yam-panneau:\s*420px/);
    expect(tokens).toMatch(/--yam-retrait:\s*calc\(var\(--yam-panneau\) \+ 2 \* var\(--layout-gutter\)\)/);
    expect(global).toMatch(/\.yam-panel\s*\{[^}]*width:\s*var\(--yam-panneau\)/s);
  });

  it('le contenu réserve la place du panneau, nulle par défaut', () => {
    expect(layout).toMatch(/\.app-shell\s*\{[^}]*--shell-yam:\s*0px/s);
    const regle = layout.match(/\.dashboard-content\s*\{[^}]*\}/s)?.[0] ?? '';
    expect(regle).toContain('width: calc(100% - var(--shell-sidebar) - 2 * var(--layout-gutter) - var(--shell-yam))');
    expect(regle).toContain('max-width: calc(100% - var(--shell-sidebar) - 2 * var(--layout-gutter) - var(--shell-yam))');
  });

  it('la réserve ne s’applique qu’à partir de 1200 px, où il reste de la place aux cartes', () => {
    const bloc = layout.match(/@media \(min-width: 1200px\) \{[^@]*?\}\s*\}/s)?.[0] ?? '';
    expect(bloc).toContain('.app-shell--yam-ouvert');
    expect(bloc).toContain('--shell-yam: var(--yam-retrait)');
  });

  it('le contenu et le panneau glissent sur la même durée et la même courbe', () => {
    expect(layout).toMatch(/\.dashboard-content\s*\{[^}]*width var\(--duration-slow\) var\(--ease-enter\)/s);
    expect(global).toMatch(/\.yam-panel\s*\{[^}]*transform var\(--duration-slow\) var\(--ease-enter\)/s);
    expect(global).not.toContain('cubic-bezier(0.22, 1, 0.36, 1)');
  });

  it('l’accueil se centre dans la hauteur libre au lieu de laisser un vide sous lui', () => {
    expect(global).toMatch(/\.yam-accueil\s*\{[^}]*margin:\s*auto 0/s);
    expect(global).toMatch(/\.yam-row--sans-avatar \.yam-bubble\s*\{[^}]*max-width:\s*100%/s);
  });

  it('le périmètre est lisible, plus une mention légale en gris', () => {
    const regle = global.match(/\.yam-scope\s*\{[^}]*\}/s)?.[0] ?? '';
    expect(regle).toContain('font-size: var(--text-sm)');
    expect(regle).toContain('color: var(--color-encre)');
    expect(regle).not.toContain('var(--text-xs)');
  });
});
