import { ROLE_LABELS } from './vocabulaire';
/**
 * Libellés français du journal d'audit (AD-08). Un code d'action technique (« compte.cree ») n'est jamais affiché tel quel :
 * chaque code de l'API a son libellé ici ; un code inconnu (version plus récente de l'API) s'affiche « Action non répertoriée ».
 */
export const LIBELLES_ACTION: Record<string, string> = {
  'organisation.creee': 'Organisation créée',
  'organisation.modifiee': 'Organisation modifiée',
  'organisation.desactivee': 'Organisation désactivée',
  'organisation.reactivee': 'Organisation réactivée',
  'forfait.modifie': 'Forfait modifié',
  'compte.cree': 'Compte créé',
  'compte.modifie': 'Compte modifié',
  'compte.suspendu': 'Compte suspendu',
  'compte.admin_cree': 'Compte administrateur créé',
  'compte.mot_de_passe_reinitialise': 'Mot de passe d’un compte réinitialisé',
  'compte.mot_de_passe_modifie': 'Mot de passe modifié par son titulaire',
  'agence.creee': 'Agence créée',
  'agence.modifiee': 'Agence modifiée',
  'agence.supprimee': 'Agence supprimée',
  'qr_code.supprime': 'QR code supprimé',
  'parametres.modifies': 'Paramètres modifiés',
  'protection.dernier_admin_refuse': 'Action refusée : dernier administrateur protégé',
  'auth.connexion_echouee': 'Connexion échouée',
  'auth.connexion_limitee': 'Connexion bloquée (trop de tentatives)',
  'alerte_episode.ouvert': 'Alerte de seuil ouverte',
  'alerte_episode.termine': 'Alerte de seuil terminée',
  'alerte_episode.pris_en_charge': 'Alerte de seuil prise en charge',
  'donnees.purge_simulee': 'Purge des coordonnées simulée (rien effacé)',
  'donnees.coordonnees_effacees': 'Coordonnées de clients effacées (durée de conservation écoulée)',
  'donnees.purge_textes_simulee': 'Effacement des textes échus simulé (rien effacé)',
  'donnees.textes_effaces': 'Textes libres effacés (durée de conservation écoulée, chiffres conservés)',
  'facturation.paiement_enregistre': 'Paiement enregistré (facturation manuelle)',
  'facturation.demande_forfait': 'Demande de changement de forfait',
  'acces.refuse': 'Accès refusé',
  'securite.refus_repetes': 'Alerte : accès refusés répétés sur un compte',
};

export const LIBELLES_RESULTAT: Record<string, string> = { succes: 'Réussie', refus: 'Refusée' };

export const LIBELLES_ROLE_JOURNAL: Record<string, string> = {
  ...ROLE_LABELS,
  anonyme: 'Visiteur non connecté',
  systeme: 'Système',
};

export const LIBELLES_CIBLE: Record<string, string> = {
  organisation: 'Organisation',
  utilisateur: 'Compte',
  agence: 'Agence',
  qr_code: 'QR code',
  alerte_episode: 'Alerte de seuil',
  parametres: 'Paramètres',
  route: 'Page ou action',
};

export const libelleAction = (code: string): string => LIBELLES_ACTION[code] ?? 'Action non répertoriée';
export const libelleResultat = (code: string): string => LIBELLES_RESULTAT[code] ?? 'Résultat inconnu';
export const libelleRoleJournal = (code: string): string => LIBELLES_ROLE_JOURNAL[code] ?? 'Rôle inconnu';
export const libelleCible = (code: string | null | undefined): string => (code ? LIBELLES_CIBLE[code] ?? 'Élément' : '');

/** Résumé lisible des champs modifiés (details.champs) ; jamais le JSON brut. */
export function resumeDetails(details: Record<string, unknown> | null | undefined): string {
  if (details && typeof details.refus === 'number' && typeof details.minutes === 'number') {
    return `${details.refus} refus en ${details.minutes} minutes`;
  }
  // Facturation manuelle : montant et période d'un paiement, forfait demandé.
  if (details && typeof details.montant_fcfa === 'number') {
    const periode = typeof details.periode_debut === 'string' && typeof details.periode_fin === 'string'
      ? `, du ${details.periode_debut.split('-').reverse().join('/')} au ${details.periode_fin.split('-').reverse().join('/')}` : '';
    return `${(details.montant_fcfa as number).toLocaleString('fr-FR')} FCFA${periode}`;
  }
  if (details && typeof details.plan_code === 'string') {
    return `Forfait demandé : ${({ starter: 'Starter', pro: 'Pro', entreprise: 'Entreprise' } as Record<string, string>)[details.plan_code as string] ?? details.plan_code}`;
  }
  // Purge des textes échus (SD-06) : des nombres par catégorie, jamais un texte.
  const CATEGORIES_TEXTES: [string, string][] = [
    ['clients', 'commentaire(s) d’avis'], ['suggestions', 'suggestion(s)'], ['equipe_reponses', 'commentaire(s) d’employés'], ['equipe_idees', 'idée(s)'],
  ];
  if (details && CATEGORIES_TEXTES.some(([cle]) => typeof details[cle] === 'number')) {
    const parts = CATEGORIES_TEXTES.filter(([cle]) => typeof details[cle] === 'number' && (details[cle] as number) > 0)
      .map(([cle, libelle]) => `${details[cle]} ${libelle}`);
    return parts.length ? parts.join(', ') : 'Aucun texte échu';
  }
  const champs = details && Array.isArray(details.champs) ? details.champs.filter((c): c is string => typeof c === 'string') : [];
  return champs.length ? `Champs : ${champs.join(', ')}` : '';
}
