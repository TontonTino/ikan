import React from 'react';
import type { UserRole } from '../../types';
import {
  ActivityIcon,
  BarChartIcon,
  BellIcon,
  BuildingIcon,
  FileTextIcon,
  LandmarkIcon,
  LayoutGridIcon,
  LightbulbIcon,
  MegaphoneIcon,
  MessageSquareIcon,
  PhoneIcon,
  SettingsIcon,
  ShieldCheckIcon,
  StoreIcon,
  TargetIcon,
  TrendingUpIcon,
  UsersIcon,
} from '../common/Icons';
import { LIBELLES } from '../../utils/vocabulaire';

/*
 * Source unique de la navigation par rôle.
 *  - ROLE_NAV_SECTIONS : ce que la sidebar affiche, par rôle.
 *  - ROUTE_ROLES       : qui peut ouvrir chaque route (garde <RoleRoute> dans App.tsx).
 * Règle : un lien n'est visible que si la route l'autorise pour ce rôle
 * (vérifié au chargement en dev, voir assertNavCoherence).
 * Les permissions restent purement par rôle : l'API n'expose pas de droits individuels.
 *
 * Une seule application, chacun ne voit que son domaine :
 *  - clients : CX Manager (toute l'organisation), responsable d'agence (son agence) ;
 *  - équipes : RH (toute l'organisation), chef d'unité (ses unités) ;
 *  - direction : le tableau du dirigeant et le croisement clients × équipes.
 * Un compte peut CUMULER un rôle « clients » et le rôle de chef d'unité (role_secondaire) : le menu affiche les deux sections.
 */

export interface NavItem {
  path: string;
  label: string;
  icon: React.ReactNode;
  badge?: number;
  badgeUrgent?: boolean;
}

export interface NavSection {
  title?: string;
  items: NavItem[];
}

const ALL: UserRole[] = ['admin', 'cx_manager', 'agency_manager'];
const MANAGERS: UserRole[] = ['cx_manager', 'agency_manager'];
const EQUIPES: UserRole[] = ['rh', 'chef_unite'];

/** Rôles autorisés par motif de route (motifs react-router, sans query string). */
export const ROUTE_ROLES: Record<string, UserRole[]> = {
  // Profil et mot de passe : tous les comptes d'organisation.
  '/parametres': [...MANAGERS, 'rh', 'chef_unite', 'direction'],
  '/statistiques': ALL,
  '/siege': ['cx_manager'],
  // Vue d'ensemble de SON agence : le CX Manager n'en a pas, il est renvoyé vers /siege (ROLE_HOME).
  '/agence': ['agency_manager'],
  '/mon-agence': MANAGERS,
  '/agences/:agenceId/apercu': MANAGERS,
  '/feedbacks': MANAGERS,
  // Fonctionnalité métier managers : Agency = ses suggestions, CX = vision réseau.
  '/suggestions': MANAGERS,
  '/demandes-rappel': MANAGERS,
  '/alertes': MANAGERS,
  '/actions': MANAGERS,
  '/issues': MANAGERS,
  '/veille': ['cx_manager'],
  // Mode Équipe (écoute anonyme des employés) : RH pour toute l'organisation, chef d'unité pour ses unités.
  '/equipe': EQUIPES,
  '/equipe/ecoute': EQUIPES,
  '/equipe/questions': ['rh', 'chef_unite'],
  '/equipe/equipes': EQUIPES,
  '/equipe/chefs': ['rh'],
  // Direction : le tableau du dirigeant et le croisement clients × équipes.
  '/direction': ['direction'],
  '/equipe/croisement': ['direction'],
  '/admin/dashboard': ['admin'],
  '/admin/statistiques': ['admin'],
  '/admin/organisations': ['admin'],
  '/admin/facturation': ['admin'],
  '/admin/journal': ['admin'],
  '/admin/gestion-agences': ['admin', 'cx_manager'],
  '/admin/permissions': ['admin'],
  '/admin/settings': ['admin'],
};

/** Page d'accueil de chaque rôle (redirection index et refus d'accès). */
export const ROLE_HOME: Record<UserRole, string> = {
  admin: '/admin/dashboard',
  cx_manager: '/siege',
  agency_manager: '/agence',
  rh: '/equipe',
  chef_unite: '/equipe',
  direction: '/direction',
};

/** Rôles d'un compte : principal + cumulé éventuel. */
export function rolesDe(user: { role: UserRole; role_secondaire?: UserRole | null }): UserRole[] {
  return user.role_secondaire && user.role_secondaire !== user.role ? [user.role, user.role_secondaire] : [user.role];
}

/**
 * Destination d'un rôle refusé sur une route (null = accès autorisé). Logique de <RoleRoute>,
 * isolée pour être testable sans rendu.
 */
export function redirectionRole(role: UserRole | UserRole[], pattern: string): string | null {
  const roles = Array.isArray(role) ? role : [role];
  return roles.some((r) => ROUTE_ROLES[pattern]?.includes(r)) ? null : ROLE_HOME[roles[0]];
}

export const ROLE_NAV_SECTIONS: Record<UserRole, NavSection[]> = {
  admin: [
    {
      title: 'ADMINISTRATION',
      items: [
        { path: '/admin/dashboard', label: 'Tableau de bord', icon: <LayoutGridIcon size={18} /> },
        { path: '/admin/statistiques', label: 'Statistiques', icon: <BarChartIcon size={18} /> },
        { path: '/admin/organisations', label: 'Organisations', icon: <BuildingIcon size={18} /> },
        { path: '/admin/facturation', label: 'Facturation', icon: <LandmarkIcon size={18} /> },
        { path: '/admin/gestion-agences', label: 'Gestion des agences', icon: <UsersIcon size={18} /> },
        { path: '/admin/permissions', label: 'Rôles & permissions', icon: <ShieldCheckIcon size={18} /> },
        { path: '/admin/journal', label: 'Journal d’audit', icon: <FileTextIcon size={18} /> },
        { path: '/admin/settings', label: 'Paramètres', icon: <SettingsIcon size={18} /> },
      ],
    },
  ],
  // Sections calquées sur la boucle produit : Comprendre → Agir → Réseau.
  // Une entrée = une fonction ; aucune entrée ne mène à la même page qu'une autre.
  // « Avis du réseau » (/feedbacks) liste les avis de toutes les agences de l'organisation. Suggestions et Demandes de rappel ne
  // sont PAS dans cette sidebar : le CX Manager les
  // ouvre depuis l'aperçu de chaque agence (/agences/:agenceId/apercu?tab=…), voir MonAgencePage.
  cx_manager: [
    {
      title: 'COMPRENDRE',
      items: [
        { path: '/siege', label: 'Vue d’ensemble', icon: <LayoutGridIcon size={18} /> },
        { path: '/statistiques', label: 'Statistiques', icon: <BarChartIcon size={18} /> },
        { path: '/feedbacks', label: 'Avis du réseau', icon: <MessageSquareIcon size={18} /> },
      ],
    },
    {
      title: 'AGIR',
      items: [
        { path: '/alertes', label: 'Alertes', icon: <BellIcon size={18} /> },
        { path: '/issues', label: 'Problèmes à traiter', icon: <ActivityIcon size={18} /> },
        { path: '/actions', label: LIBELLES.actionPluriel, icon: <TargetIcon size={18} /> },
      ],
    },
    {
      title: 'RÉSEAU',
      items: [
        { path: '/veille', label: 'Réseaux sociaux', icon: <MegaphoneIcon size={18} /> },
        { path: '/admin/gestion-agences', label: 'Gestion des agences', icon: <StoreIcon size={18} /> },
      ],
    },
  ],
  rh: [
    {
      title: 'ÉQUIPES',
      items: [
        { path: '/equipe', label: 'Écoute des équipes', icon: <UsersIcon size={18} /> },
        { path: '/equipe/questions', label: 'Question par question', icon: <BarChartIcon size={18} /> },
        { path: '/equipe/ecoute', label: 'Idées et actions', icon: <LightbulbIcon size={18} /> },
      ],
    },
    {
      title: 'ORGANISER',
      items: [
        { path: '/equipe/equipes', label: 'Équipes et affiches', icon: <LayoutGridIcon size={18} /> },
        { path: '/equipe/chefs', label: 'Chefs d’unité', icon: <ShieldCheckIcon size={18} /> },
      ],
    },
  ],
  chef_unite: [
    {
      title: 'MON ÉQUIPE',
      items: [
        { path: '/equipe', label: 'Écoute de mon équipe', icon: <UsersIcon size={18} /> },
        { path: '/equipe/questions', label: 'Question par question', icon: <BarChartIcon size={18} /> },
        { path: '/equipe/ecoute', label: 'Plan d’action', icon: <TargetIcon size={18} /> },
        { path: '/equipe/equipes', label: 'Affiches QR', icon: <LayoutGridIcon size={18} /> },
      ],
    },
  ],
  direction: [
    {
      title: 'DIRECTION',
      items: [
        { path: '/direction', label: 'Tableau de direction', icon: <LayoutGridIcon size={18} /> },
        { path: '/equipe/croisement', label: 'Clients et équipes', icon: <TrendingUpIcon size={18} /> },
      ],
    },
  ],
  agency_manager: [
    {
      title: 'MON AGENCE',
      items: [
        { path: '/agence', label: 'Vue d’ensemble', icon: <LayoutGridIcon size={18} /> },
        { path: '/statistiques', label: 'Statistiques', icon: <BarChartIcon size={18} /> },
        { path: '/feedbacks', label: 'Avis clients', icon: <MessageSquareIcon size={18} /> },
      ],
    },
    {
      title: 'AGIR',
      items: [
        { path: '/alertes', label: 'Alertes', icon: <BellIcon size={18} /> },
        { path: '/issues', label: 'Problèmes à traiter', icon: <ActivityIcon size={18} /> },
        { path: '/actions', label: LIBELLES.actionPluriel, icon: <TargetIcon size={18} /> },
      ],
    },
    {
      title: 'CLIENTS',
      items: [
        { path: '/suggestions', label: 'Suggestions', icon: <LightbulbIcon size={18} /> },
        { path: '/demandes-rappel', label: 'Demandes de rappel', icon: <PhoneIcon size={18} /> },
      ],
    },
  ],
};

/** Menu d'un compte : les sections de son rôle principal, puis celles de son rôle cumulé (sans doublon de lien). */
export function sectionsPour(user: { role: UserRole; role_secondaire?: UserRole | null }): NavSection[] {
  const vus = new Set<string>();
  return rolesDe(user).flatMap((role) => ROLE_NAV_SECTIONS[role] ?? []).map((section) => ({
    ...section,
    items: section.items.filter((item) => (vus.has(item.path) ? false : (vus.add(item.path), true))),
  })).filter((section) => section.items.length > 0);
}

/** Signale en dev tout lien de menu pointant vers une route que le rôle ne peut pas ouvrir. */
export function assertNavCoherence() {
  (Object.keys(ROLE_NAV_SECTIONS) as UserRole[]).forEach((role) => {
    ROLE_NAV_SECTIONS[role].forEach((section) =>
      section.items.forEach((item) => {
        const path = item.path.split('?')[0];
        if (!ROUTE_ROLES[path]?.includes(role)) {
          console.error(`[navigation] « ${item.label} » (${path}) est visible pour ${role} mais la route ne l'autorise pas.`);
        }
      }),
    );
  });
}
