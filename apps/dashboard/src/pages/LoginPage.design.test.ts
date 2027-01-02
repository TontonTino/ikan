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

  describe('ordinateur : une seule surface de marque', () => {
    const bureau = css.match(/@media \(min-width: 901px\) \{.*?\n\}/s)?.[0] ?? '';

    it('le fond de marque passe sur la page entière et la couture disparaît', () => {
      expect(bureau).toMatch(/\.login \{[^}]*linear-gradient\(160deg, #033A36/s);
      expect(bureau).toMatch(/\.login__marque \{[^}]*background: none/s);
      expect(bureau).toContain('.login__marque::after { display: none; }');
    });

    it('le formulaire devient une carte, le pied la suit', () => {
      expect(bureau).toMatch(/\.login__zone \{[^}]*background: var\(--color-surface\)/s);
      expect(bureau).toMatch(/\.login__zone \{[^}]*border-radius: 26px/s);
      // `0 auto` et non `auto 0` : sans quoi le pied repart au bas de l'écran, loin de la carte
      expect(bureau).toMatch(/\.login__zone \{[^}]*margin: 0 auto/s);
      expect(bureau).toMatch(/\.login__pied \{ margin: 16px auto 0/);
    });

    it('rien de tout cela ne touche le téléphone ni la tablette', () => {
      // les règles ci-dessus vivent toutes dans le bloc ≥ 901 px, jamais à la racine
      const racine = css.slice(0, css.indexOf('@media'));
      expect(racine).not.toContain('border-radius: 26px');
      expect(racine).toMatch(/\.login \{[^}]*background: var\(--color-surface\)/s);
      expect(racine).toMatch(/\.login__zone \{[^}]*margin: auto 0/s);
    });
  });
});
