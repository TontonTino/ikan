// @ts-ignore — pas de types Node dans ce projet (même convention que styles/contraste.test.ts).
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import login from './LoginPage.tsx?raw';
import motDePasse from './NouveauMotDePassePage.tsx?raw';

/*
 * Mise en page de l'entrée dans l'application (connexion et premier mot de passe), janvier 2027.
 * Sur téléphone, la marque restait invisible et le pied flottait au milieu d'un écran à moitié vide.
 */

const css: string = readFileSync(new URL('./LoginPage.css', import.meta.url), 'utf8');
const debutMobile = css.indexOf('@media (max-width: 900px)');
const mobile = css.slice(debutMobile);

describe('Connexion — la marque reste présente sur téléphone', () => {
  it('les règles mobiles existent bien dans la feuille de style', () => {
    expect(debutMobile).toBeGreaterThan(0);
  });

  it('le récit n’est plus masqué ; seule l’illustration animée est retirée', () => {
    expect(mobile).not.toMatch(/\.login__recit\s*\{[^}]*display:\s*none/);
    expect(mobile).toContain('.login-brand-scene { display: none; }');
    expect(mobile).toMatch(/\.login__devise\s*\{[^}]*text-align:\s*left/);
  });

  it('la feuille du formulaire remonte sur le bandeau et remplit l’écran', () => {
    expect(mobile).toMatch(/\.login__panneau\s*\{[^}]*margin-top:\s*-22px/);
    expect(mobile).toMatch(/\.login__panneau\s*\{[^}]*border-radius:\s*22px 22px 0 0/);
    expect(mobile).toMatch(/\.login__pied\s*\{\s*margin-top:\s*auto/);
  });

  it('un écran court resserre le bandeau, une tablette centre le formulaire', () => {
    expect(css).toContain('@media (max-width: 900px) and (max-height: 700px)');
    expect(css).toContain('@media (min-width: 641px) and (max-width: 900px)');
  });

  it('l’écran du mot de passe garde sa propre phrase, sans la devise générale', () => {
    expect(motDePasse).toContain('login__marque login__marque--compact');
    expect(mobile).toMatch(/\.login__marque--compact \.login__devise\s*\{\s*display:\s*none/);
  });
});

describe('Connexion — pied de page', () => {
  it.each([['LoginPage', login], ['NouveauMotDePassePage', motDePasse]])('%s affiche l’année courante, jamais une année écrite en dur', (_nom, source) => {
    expect(source).toContain('© {new Date().getFullYear()} IKAN AI');
    expect(source).not.toMatch(/©\s*20\d\d\s+IKAN AI/);
  });

  it.each([['LoginPage', login], ['NouveauMotDePassePage', motDePasse]])(
    '%s ne nomme pas l’hébergeur et écrit la devise avec des tirets',
    (_nom, source) => {
      expect(source).not.toContain('AWS');
      expect(source).toContain('Collecter — Analyser — Agir');
      expect(source).not.toContain('Collecter. Analyser. Agir.');
    },
  );
});
