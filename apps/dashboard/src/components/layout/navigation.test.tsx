import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import PageTitle from '../ui/PageTitle';
import type { UserRole } from '../../types';
import { ROLE_HOME, ROLE_NAV_SECTIONS, ROUTE_ROLES, redirectionRole, rolesDe, sectionsPour } from './navigation';
import sourceApp from '../../App.tsx?raw';
import sourceVeille from '../../pages/cx/VeillePage.tsx?raw';
import sourceLayout from './DashboardLayout.tsx?raw';

const ROLES: UserRole[] = ['admin', 'cx_manager', 'agency_manager'];
const liens = (role: UserRole) => ROLE_NAV_SECTIONS[role].flatMap((section) => section.items);
const chemins = (role: UserRole) => liens(role).map((item) => item.path);
const libelles = (role: UserRole) => liens(role).map((item) => item.label);

describe('sidebar du CX Manager', () => {
  it('n’affiche plus Suggestions ni Demandes de rappel, ni « Avis clients » (remplacé par « Avis du réseau »)', () => {
    const cx = chemins('cx_manager');
    for (const chemin of ['/suggestions', '/demandes-rappel']) expect(cx).not.toContain(chemin);
    for (const libelle of ['Avis clients', 'Suggestions', 'Demandes de rappel']) expect(libelles('cx_manager')).not.toContain(libelle);
  });

  it('affiche « Avis du réseau » (liste des avis de toutes les agences de l’organisation, CX-04)', () => {
    const entree = liens('cx_manager').find((item) => item.path === '/feedbacks');
    expect(entree?.label).toBe('Avis du réseau');
    expect(ROUTE_ROLES['/feedbacks']).toContain('cx_manager');
    expect(chemins('cx_manager').filter((chemin) => chemin === '/feedbacks')).toHaveLength(1);
  });

  it('n’a plus de section vide', () => {
    for (const section of ROLE_NAV_SECTIONS.cx_manager) expect(section.items.length).toBeGreaterThan(0);
  });

  it('garde ses autres entrées', () => {
    expect(chemins('cx_manager')).toEqual(
      expect.arrayContaining(['/siege', '/statistiques', '/alertes', '/issues', '/actions', '/admin/gestion-agences']),
    );
  });
});

describe('veille réseaux sociaux (remise au menu pour la présentation)', () => {
  it('« Réseaux sociaux » figure au menu du responsable expérience client, section RÉSEAU', () => {
    const reseau = ROLE_NAV_SECTIONS.cx_manager.find((section) => section.title === 'RÉSEAU');
    expect(reseau?.items.map((item) => item.path)).toContain('/veille');
    expect(reseau?.items.find((item) => item.path === '/veille')?.label).toBe('Réseaux sociaux');
  });

  it('réservée au responsable expérience client : ni l’admin ni le responsable d’agence ne la voient', () => {
    expect(ROUTE_ROLES['/veille']).toEqual(['cx_manager']);
    for (const role of ['admin', 'agency_manager'] as const) {
      for (const section of ROLE_NAV_SECTIONS[role]) expect(section.items.map((item) => item.path)).not.toContain('/veille');
    }
  });

  it('la route /veille est déclarée, protégée par le rôle', () => {
    expect(sourceApp).toContain('<Route path="veille" element={<RoleRoute pattern="/veille"><VeillePage /></RoleRoute>} />');
  });

  it('menu, titre de page et fil d’Ariane disent la même chose', () => {
    // Le titre passe par PageTitle, qui porte le <h1> unique de la page.
    expect(sourceVeille).toMatch(/<PageTitle\s+title="Réseaux sociaux"/);
    expect(renderToStaticMarkup(<PageTitle title="Réseaux sociaux" />)).toMatch(/<h1[^>]*>Réseaux sociaux<\/h1>/);
    expect(sourceLayout).toContain("if (location.pathname.includes('/veille')) return 'Réseaux sociaux';");
  });
});

describe('navigation des autres rôles', () => {
  it('le Responsable d’agence conserve Avis clients, Suggestions et Demandes de rappel', () => {
    expect(chemins('agency_manager')).toEqual(expect.arrayContaining(['/feedbacks', '/suggestions', '/demandes-rappel']));
  });

  it('libellé officiel exact « Demandes de rappel » (jamais « Rappel clients »)', () => {
    const am = liens('agency_manager').find((item) => item.path === '/demandes-rappel');
    expect(am?.label).toBe('Demandes de rappel');
    for (const role of ROLES) expect(libelles(role).join('|')).not.toMatch(/rappel clients/i);
  });

  it('l’administrateur n’a aucune entrée de données clients', () => {
    expect(chemins('admin').every((chemin) => chemin.startsWith('/admin/'))).toBe(true);
  });
});

describe('cohérence navigation / gardes de routes', () => {
  it('chaque entrée visible est autorisée pour le rôle', () => {
    for (const role of ROLES) for (const chemin of chemins(role)) expect(ROUTE_ROLES[chemin.split('?')[0]]).toContain(role);
  });

  it('les routes restent ouvertes au CX Manager (liens existants, favoris) même sans entrée de sidebar', () => {
    for (const route of ['/feedbacks', '/suggestions', '/demandes-rappel', '/agences/:agenceId/apercu']) {
      expect(ROUTE_ROLES[route]).toContain('cx_manager');
    }
  });

  it('l’accueil de chaque rôle lui est autorisé : aucune boucle de redirection', () => {
    for (const role of ROLES) expect(redirectionRole(role, ROLE_HOME[role])).toBeNull();
  });
});

describe('route /agence', () => {
  it('le CX Manager est redirigé vers /siege', () => {
    expect(redirectionRole('cx_manager', '/agence')).toBe('/siege');
  });

  it('le Responsable d’agence y accède', () => {
    expect(redirectionRole('agency_manager', '/agence')).toBeNull();
  });

  it('l’administrateur garde son comportement (renvoi vers son tableau de bord)', () => {
    expect(redirectionRole('admin', '/agence')).toBe('/admin/dashboard');
  });

  it('une route inconnue est refusée par défaut', () => {
    expect(redirectionRole('cx_manager', '/inexistante')).toBe('/siege');
  });
});

describe('une seule application, chacun son domaine (RH, chef d’unité, direction, cumul)', () => {
  const liens = (sections: ReturnType<typeof sectionsPour>) => sections.flatMap((s) => s.items.map((i) => i.path));

  it('le CX ne voit plus le mode Équipe ; le RH, le chef et la direction ne voient aucune page client', () => {
    expect(liens(sectionsPour({ role: 'cx_manager' })).some((p) => p.startsWith('/equipe'))).toBe(false);
    for (const role of ['rh', 'chef_unite', 'direction'] as const) {
      const pages = liens(sectionsPour({ role }));
      expect(pages.some((p) => ['/feedbacks', '/siege', '/agence', '/alertes', '/issues', '/actions', '/statistiques'].includes(p))).toBe(false);
    }
    expect(liens(sectionsPour({ role: 'direction' }))).toEqual(['/direction', '/equipe/croisement']);
    expect(liens(sectionsPour({ role: 'rh' }))).toContain('/equipe/chefs');
    expect(liens(sectionsPour({ role: 'chef_unite' }))).not.toContain('/equipe/chefs');
  });

  it('un compte cumulé affiche les deux sections, sans doublon', () => {
    const cumul = sectionsPour({ role: 'agency_manager', role_secondaire: 'chef_unite' });
    expect(cumul.map((s) => s.title)).toEqual([...ROLE_NAV_SECTIONS.agency_manager.map((s) => s.title), 'MON ÉQUIPE']);
    const pages = liens(cumul);
    expect(new Set(pages).size).toBe(pages.length);
  });

  it('la garde de route accepte le rôle principal OU le rôle cumulé', () => {
    expect(redirectionRole(['agency_manager', 'chef_unite'], '/equipe')).toBeNull();
    expect(redirectionRole(['agency_manager', 'chef_unite'], '/feedbacks')).toBeNull();
    expect(redirectionRole(['agency_manager'], '/equipe')).toBe('/agence');
    expect(redirectionRole('rh', '/feedbacks')).toBe('/equipe');
    expect(redirectionRole('direction', '/equipe/ecoute')).toBe('/direction');
    expect(redirectionRole('chef_unite', '/equipe/chefs')).toBe('/equipe');
    expect(redirectionRole('cx_manager', '/equipe/croisement')).toBe('/siege');
    expect(rolesDe({ role: 'rh' })).toEqual(['rh']);
  });

  it('chaque lien de menu des nouveaux rôles est ouvert par sa route', () => {
    for (const role of ['rh', 'chef_unite', 'direction'] as const) {
      for (const p of liens(sectionsPour({ role }))) expect(ROUTE_ROLES[p], `${role} ${p}`).toContain(role);
    }
  });
});
