import axios from 'axios';
import type { FiabiliteIA, ThemesSynthese } from '../types';
import { creerGestionnaireSession } from './sessionAuto';

// L'adresse de l'API vient TOUJOURS de VITE_API_URL. Sans elle, en développement, '/api/v1' passe par le
// proxy de Vite (vite.config.ts → localhost:8000). En production, le build s'arrête si elle manque
// (variables-requises.mjs) : aucun repli silencieux sur une ancienne adresse de déploiement.
const API_BASE_URL = import.meta.env.VITE_API_URL || '/api/v1';

const api = axios.create({
  baseURL: API_BASE_URL,
  withCredentials: true, // Envoie les cookies HTTP-only
  timeout: 30000, // 30 secondes max pour éviter les blocages infinis
  headers: {
    'Content-Type': 'application/json',
  },
});

// AD-04 : le serveur refuse tout (403, message fixe) à un compte dont le mot de passe a été défini par un tiers ; l'application relit
// alors le profil (App.tsx) et n'affiche plus que l'écran « Choisissez votre mot de passe ».
export const EVENEMENT_MOT_DE_PASSE_A_CHANGER = 'ikan:mot-de-passe-a-changer';
export const MESSAGE_MOT_DE_PASSE_A_CHANGER = 'Choisissez votre nouveau mot de passe pour continuer.';
api.interceptors.response.use(undefined, (erreur) => {
  if (erreur?.response?.status === 403 && erreur.response.data?.detail === MESSAGE_MOT_DE_PASSE_A_CHANGER) {
    window.dispatchEvent(new Event(EVENEMENT_MOT_DE_PASSE_A_CHANGER));
  }
  return Promise.reject(erreur);
});

// Session expirée (401) : prolongation silencieuse puis requête rejouée ; page de connexion seulement si elle échoue.
api.interceptors.response.use(
  (response) => response,
  creerGestionnaireSession({
    rafraichir: () => api.post('/auth/refresh'),
    rejouer: (config) => api.request(config),
    versConnexion: () => {
      if (window.location.pathname !== '/login') window.location.href = '/login';
    },
  })
);

export default api;

// ── Auth ──────────────────────────────────────────────
export const authApi = {
  login: (email: string, password: string) =>
    api.post('/auth/login', { email, password }),
  logout: () => api.post('/auth/logout'),
  me: () => api.get('/auth/me'),
  // Démonstration publique (demo.ikanai.bf) : 404 sur une instance normale.
  demo: () => api.get<{ roles: string[] }>('/auth/demo'),
  entrerDemo: (role: 'cx_manager' | 'agency_manager') => api.post('/auth/demo', { role }),
  updateMe: (data: { nom?: string; prenom?: string; email?: string; delai_alerte_negatif_heures?: number; synthese_hebdo_active?: boolean }) =>
    api.patch<import('../types').User>('/auth/me', data),
  changerMotDePasse: (ancienMotDePasse: string, nouveauMotDePasse: string) =>
    api.post('/auth/me/mot-de-passe', {
      ancien_mot_de_passe: ancienMotDePasse,
      nouveau_mot_de_passe: nouveauMotDePasse,
    }),
};

// ── Dashboard ─────────────────────────────────────────
export const dashboardApi = {
  agence: (agenceId: string, jours = 30) =>
    api.get(`/dashboard/agence/${agenceId}?jours=${jours}`),
  siege: (jours = 30) =>
    api.get(`/dashboard/siege?jours=${jours}`),
  admin: () =>
    api.get('/dashboard/admin'),
};

// ── Statistiques & Analyses Dédiées ───────────────────
export const statisticsApi = {
  cx: (params?: { jours?: number; agence_id?: string }) =>
    api.get<import('../types').StatsCXResponse>('/dashboard/statistics/cx', { params }),
  agency: (params?: { jours?: number; agence_id?: string }) =>
    api.get<import('../types').StatsAgenceResponse>('/dashboard/statistics/agency', { params }),
  admin: () =>
    api.get<import('../types').StatsAdminResponse>('/dashboard/statistics/admin'),
};

// ── Feedbacks ─────────────────────────────────────────
export const feedbacksApi = {
  list: (params?: {
    agence_id?: string;
    statut?: string;
    avec_action?: boolean;
    action_realisee?: boolean;
    date_debut?: string;
    theme?: string;
    sentiment?: string;
    criticite?: string;
    note?: number;
    q?: string;
    a_traiter?: boolean;
    a_surveiller?: boolean;
    limit?: number;
    offset?: number;
  }) => api.get('/feedbacks/', { params }),
  themes: (params?: { agence_id?: string }) => api.get<string[]>('/feedbacks/themes', { params }),
  /** Thèmes agrégés côté serveur sur tous les avis correspondant aux filtres (jamais un échantillon). */
  themesSynthese: (params?: { agence_id?: string; jours?: number; sentiment?: string; criticite?: string; note?: number; q?: string; discordance?: true }) =>
    api.get<ThemesSynthese>('/feedbacks/themes/synthese', { params }),
  get: (feedbackId: string) =>
    api.get(`/feedbacks/${feedbackId}`),
  /** @deprecated Consultation sans effet de bord (le serveur ne modifie plus rien) : inutile côté interface. */
  open: (feedbackId: string) =>
    api.post(`/feedbacks/${feedbackId}/open`),
  /** Prise en charge EXPLICITE (Responsable d'agence) : Nouveau → Pris en charge, attribution à l'utilisateur. Idempotente. */
  prendreEnCharge: (feedbackId: string) =>
    api.post(`/feedbacks/${feedbackId}/prendre-en-charge`),
  addNote: (feedbackId: string, texte: string) =>
    api.post(`/feedbacks/${feedbackId}/notes`, { texte }),
  envoyerSuggestionAgence: (feedbackId: string, suggestion: string) =>
    api.post(`/feedbacks/${feedbackId}/suggestion-agence`, { suggestion }),
  definirActionCX: (feedbackId: string, action: string) =>
    api.post(`/feedbacks/${feedbackId}/action-cx`, { action }),
  confirmerActionRealisee: (feedbackId: string) =>
    api.post(`/feedbacks/${feedbackId}/confirmer-action`),
  envoyerReponseClient: (feedbackId: string, contenu: string, canal: string = 'telephone') =>
    api.post(`/feedbacks/${feedbackId}/reponses-client`, { contenu, canal }),
  getBrouillonReponse: (feedbackId: string) =>
    api.get<import('../utils/brouillonReponse').BrouillonReponse>(`/feedbacks/${feedbackId}/brouillon-reponse`),
  reouvrir: (feedbackId: string) =>
    api.post(`/feedbacks/${feedbackId}/reouvrir`),
  getHistorique: (feedbackId: string) =>
    api.get<import('../types').HistoriqueFeedback[]>(`/feedbacks/${feedbackId}/historique`),
  getReponses: (feedbackId: string) =>
    api.get<import('../types').ReponseClient[]>(`/feedbacks/${feedbackId}/reponses`),
  traiterDemandeContact: (contactId: string) =>
    api.patch(`/feedbacks/demandes-contact/${contactId}/traiter`),
};

// ── Suggestions ───────────────────────────────────────
export const suggestionsApi = {
  list: (params?: { limit?: number; offset?: number; agence_id?: string }) => api.get('/suggestions/', { params }),
  updateStatut: (id: string, statut: string, commentaire?: string) =>
    api.patch<import('../types').Suggestion>(`/suggestions/${id}/statut`, { statut, commentaire }),
  /** Historique complet des changements de statut, du plus ancien au plus récent. */
  historique: (id: string) => api.get<import('../types').HistoriqueSuggestion[]>(`/suggestions/${id}/historique`),
};

// ── Recommandations ───────────────────────────────────
export const recommandationsApi = {
  listAgence: (agenceId: string, params?: { limit?: number; offset?: number }) =>
    api.get(`/recommandations/agences/${agenceId}`, { params }),
  listOrganisation: (traitee?: boolean, pagination?: { limit?: number; offset?: number }) =>
    api.get('/recommandations/organisation', { params: { ...(traitee !== undefined ? { traitee } : {}), ...pagination } }),
  marquerTraitee: (id: string) =>
    api.patch(`/recommandations/${id}/traiter`),
  /** Remet une recommandation traitée à l'état « à traiter » (refusé si elle l'est déjà). */
  rouvrir: (id: string) =>
    api.patch(`/recommandations/${id}/rouvrir`),
  /** Recommandations regroupées par agence (agences sans recommandation dans l'état demandé absentes). */
  groupees: (params?: { traitee?: boolean; agence_id?: string }) =>
    api.get<import('../types').RecommandationsGroupees>('/recommandations/organisation/groupees', { params }),
};

// ── Alertes ───────────────────────────────────────────
export const alertesApi = {
  list: () => api.get<import('../types').AlertesResponse>('/alertes/'),
  updateSeuil: (agenceId: string, seuil: number) =>
    api.patch(`/alertes/agences/${agenceId}/seuil`, { seuil_alerte: seuil }),
  /** Prise en charge d'une alerte de seuil par le Responsable d'agence (commentaire facultatif, 500 caractères au plus). */
  prendreEnCharge: (episodeId: string, commentaire?: string) =>
    api.post(`/alertes/episodes/${episodeId}/prendre-en-charge`, commentaire ? { commentaire } : {}),
  /** Historique des épisodes, pagination par curseur. Paramètre `statut` unique ici. */
  episodes: (params: import('../utils/episodesAlertes').ParametresHistorique) =>
    api.get<import('../types').HistoriqueEpisodesResponse>('/alertes/episodes', { params }),
  episode: (episodeId: string) => api.get<import('../types').EpisodeDetail>(`/alertes/episodes/${episodeId}`),
};

// ── Organisations ─────────────────────────────────────
export const organisationsApi = {
  list: () => api.get('/organisations/'),
  create: (data: object) => api.post('/organisations/', data),
  update: (id: string, data: object) => api.patch(`/organisations/${id}`, data),
  utilisation: () =>
    api.get<import('../types').UtilisationOrganisation>('/organisations/moi/utilisation'),
  // Facturation manuelle (pilote) : demande transmise à l'équipe IKAN AI, qui envoie la facture.
  demanderForfait: (planCode: 'starter' | 'pro' | 'entreprise', message?: string) =>
    api.post<{ statut: string }>('/organisations/moi/demande-forfait', { plan_code: planCode, ...(message ? { message } : {}) }),
  upgradeCheckout: (planCode: 'starter' | 'pro') =>
    api.post<{ checkout_url: string }>('/organisations/moi/upgrade-checkout', { plan_code: planCode }),
  changerPlan: (id: string, planId: string, raison: string) =>
    api.patch(`/organisations/${id}/plan`, { plan_id: planId, raison }),
};

// ── Admin — Supervision facturation ────────────────────
export const adminFacturationApi = {
  vueEnsemble: () =>
    api.get<import('../types').VueEnsembleFacturation>('/admin/facturation/vue-ensemble'),
  paiementsEchoues: () =>
    api.get<import('../types').OrganisationPaiementEchoue[]>('/admin/facturation/paiements-echoues'),
  historique: (organisationId: string) =>
    api.get<import('../types').ChangementPlanHistoriqueItem[]>(`/admin/facturation/historique/${organisationId}`),
  // Facturation manuelle (pilote) : paiements reçus hors ligne.
  paiements: (organisationId: string) =>
    api.get<import('../types').PaiementManuel[]>(`/organisations/${organisationId}/paiements`),
  enregistrerPaiement: (organisationId: string, data: {
    plan_id: string; montant_fcfa: number; moyen: string; reference?: string; periode_debut: string; periode_fin: string; note?: string;
  }) => api.post<import('../types').PaiementManuel>(`/organisations/${organisationId}/paiements`, data),
};

export interface FiltresJournal {
  date_debut?: string; date_fin?: string; acteur_email?: string; action?: string; organisation_id?: string; resultat?: string;
  limit: number; offset: number;
}
export const adminJournalApi = {
  lire: (params: FiltresJournal) =>
    api.get<import('../types').JournalAuditEntree[]>('/admin/journal', { params }),
};

// ── Agences ───────────────────────────────────────────
export const agencesApi = {
  list: () => api.get('/agences/'),
  listContext: () => api.get<import('../types').AgenceContexteItem[]>('/agences/contexte'),
  get: (id: string) => api.get(`/agences/${id}`),
  create: (orgId: string, data: object) => api.post('/agences/', data, { params: orgId ? { org_id: orgId } : undefined }),
  update: (id: string, data: object) => api.patch(`/agences/${id}`, data),
  delete: (id: string) => api.delete(`/agences/${id}`),
  updateSeuil: (id: string, seuil: number) => api.patch(`/agences/${id}`, { seuil_alerte: seuil }),
  updatePhoto: (id: string, photo: string | null) =>
    api.patch<import('../types').Agence>(`/agences/${id}/photo`, { photo }),
  listCategories: (agenceId: string) => api.get(`/agences/${agenceId}/categories`),
  createCategorie: (agenceId: string, data: { nom: string; est_categorie_suggestion?: boolean }) =>
    api.post(`/agences/${agenceId}/categories`, data),
  updateCategorie: (agenceId: string, categorieId: string, data: object) =>
    api.patch(`/agences/${agenceId}/categories/${categorieId}`, data),
  deleteCategorie: (agenceId: string, categorieId: string) =>
    api.delete(`/agences/${agenceId}/categories/${categorieId}`),
  activite: (agenceId: string) => api.get(`/agences/${agenceId}/activite`),
};

// ── Utilisateurs ──────────────────────────────────────
export const utilisateursApi = {
  list: () => api.get('/utilisateurs/'),
  create: (data: object) => api.post('/utilisateurs/', data),
  update: (id: string, data: object) => api.patch(`/utilisateurs/${id}`, data),
  delete: (id: string) => api.delete(`/utilisateurs/${id}`),
};

// ── Veille & Réseaux Sociaux (CX Manager uniquement) ──
// L'organisation et la page de retour Facebook sont toujours déduites par l'API :
// rien de tel n'est jamais envoyé d'ici.
export const veilleApi = {
  facebookStatus: () =>
    api.get<import('../types').VeilleFacebookStatus>('/veille/facebook/status'),
  facebookConnect: () =>
    api.post<{ authorize_url: string }>('/veille/facebook/connect'),
  facebookScrape: () =>
    api.post<import('../types').VeilleFacebookScrapeResponse>('/veille/facebook/scrape', { auto_ingest: true }, { timeout: 240000 }),
  mentions: (params?: {
    date_debut?: string;
    date_fin?: string;
    sentiment?: import('../types').SentimentType;
    theme?: string;
    plateforme?: string;
    recherche?: string;
    agence_id?: string;
    limit?: number;
    offset?: number;
  }) => api.get<import('../types').VeilleMentionsResponse>('/veille/mentions', { params }),
  synthese: (params?: { date_debut?: string; date_fin?: string; agence_id?: string; plateforme?: string }) =>
    api.get<import('../types').VeilleSyntheseResponse>('/veille/synthese', { params }),
};

// ── Mode Équipe (écoute anonyme des employés) ─────────
// Tous les résultats arrivent DÉJÀ agrégés et masqués sous le seuil d'anonymat par l'API : le dashboard ne calcule rien
// à partir de réponses individuelles (il n'en reçoit jamais).
export const equipeApi = {
  vueEnsemble: () => api.get<import('../pages/equipe/types').EquipeVueEnsemble>('/equipe/vue-ensemble'),
  croisement: () => api.get<import('../pages/equipe/types').EquipeCroisement>('/equipe/croisement'),
  questions: (uniteId?: string | null) =>
    api.get<import('../pages/equipe/types').EquipeQuestions>('/equipe/questions', { params: uniteId ? { unite_id: uniteId } : {} }),
  unites: () => api.get<import('../pages/equipe/types').EquipeUniteLien[]>('/equipe/unites'),
  idees: () => api.get<import('../pages/equipe/types').EquipeThemeIdees[]>('/equipe/idees'),
  actions: () => api.get<import('../pages/equipe/types').EquipeAction[]>('/equipe/actions'),
  ajouterAction: (data: { titre: string; origine: string; responsable: string; echeance?: string | null; unite_id?: string | null }) =>
    api.post<import('../pages/equipe/types').EquipeAction>('/equipe/actions', data),
  modifierAction: (id: string, data: { statut?: import('../pages/equipe/types').EquipeStatutAction }) =>
    api.patch<import('../pages/equipe/types').EquipeAction>(`/equipe/actions/${id}`, data),
  retours: () => api.get<import('../pages/equipe/types').EquipeRetour[]>('/equipe/retours'),
  publierRetour: (data: { vous_avez_dit: string; nous_faisons: string; etat?: string }) =>
    api.post<import('../pages/equipe/types').EquipeRetour>('/equipe/retours', data),
  agences: () => api.get<{ id: string; nom: string; ville: string | null }[]>('/equipe/agences'),
  chefs: () => api.get<import('../pages/equipe/types').EquipeChef[]>('/equipe/chefs'),
  candidatsChefs: () => api.get<{ id: string; nom: string; prenom: string; agence: string | null }[]>('/equipe/chefs/candidats'),
  creerChef: (data: { nom: string; prenom: string; email: string; password: string; unite_ids: string[] }) =>
    api.post<import('../pages/equipe/types').EquipeChef>('/equipe/chefs', data),
  ajouterCumul: (data: { utilisateur_id: string; unite_ids: string[] }) =>
    api.post<import('../pages/equipe/types').EquipeChef>('/equipe/chefs/cumul', data),
  modifierChef: (id: string, unite_ids: string[]) => api.patch<import('../pages/equipe/types').EquipeChef>(`/equipe/chefs/${id}`, { unite_ids }),
  retirerChef: (id: string) => api.delete(`/equipe/chefs/${id}`),
  creerUnite: (data: { nom: string; groupe: string; metier: string; effectif: number; parent_id?: string | null; agence_ids: string[] }) =>
    api.post<import('../pages/equipe/types').EquipeUniteLien>('/equipe/unites', data),
  modifierUnite: (id: string, data: { nom?: string; groupe?: string; metier?: string; effectif?: number; agence_ids?: string[] }) =>
    api.patch<import('../pages/equipe/types').EquipeUniteLien>(`/equipe/unites/${id}`, data),
  nouveauCode: (id: string) => api.post<import('../pages/equipe/types').EquipeUniteLien>(`/equipe/unites/${id}/nouveau-code`),
};

// ── Direction : tableau du dirigeant (chiffres agrégés seulement) ──
export const directionApi = {
  tableau: () => api.get<import('../pages/direction/types').TableauDirection>('/direction/tableau'),
};

// ── Issues ────────────────────────────────────────────
export const issuesApi = {
  list: (params?: { statut?: string; severite?: string; agence_id?: string; categorie_id?: string; en_retard?: boolean; date_debut?: string; date_fin?: string; tri?: string; limit?: number; offset?: number }) =>
    api.get<import('../types').Issue[]>('/issues/', { params }),
  /** Actions des problèmes (une ligne par action), avec leur problème d'origine ; total dans l'en-tête X-Total-Count. */
  listActions: (params?: { etat?: 'a_faire' | 'terminee' | 'annulee'; responsable_id?: string; en_retard?: boolean; date_debut?: string; date_fin?: string; agence_id?: string; limit?: number; offset?: number }) =>
    api.get<import('../types').ActionProbleme[]>('/issues/actions', { params }),
  /** Fil d'activité d'un problème, du plus récent au plus ancien ; total dans l'en-tête X-Total-Count. */
  historique: (issueId: string, params?: { limit?: number; offset?: number }) =>
    api.get<import('../types').EvenementProbleme[]>(`/issues/${issueId}/historique`, { params }),
  get: (issueId: string) =>
    api.get<import('../types').IssueDetail>(`/issues/${issueId}`),
  create: (data: { titre: string; description?: string; agence_id: string; categorie_id?: string; severite?: string; feedback_ids?: string[] }) =>
    api.post<import('../types').Issue>('/issues/', data),
  rattacherFeedback: (issueId: string, feedbackId: string) =>
    api.patch<import('../types').Issue>(`/issues/${issueId}/rattacher-feedback/${feedbackId}`),
  detacherFeedback: (issueId: string, feedbackId: string) =>
    api.patch<import('../types').Issue>(`/issues/${issueId}/detacher-feedback/${feedbackId}`),
  creerAction: (issueId: string, data: { titre: string; description?: string; responsable_id?: string; echeance?: string }) =>
    api.post<import('../types').ActionCorrective>(`/issues/${issueId}/actions`, data),
  terminerAction: (issueId: string, actionId: string) =>
    api.post<import('../types').ActionCorrective>(`/issues/${issueId}/actions/${actionId}/terminer`),
  verifier: (issueId: string) =>
    api.post<import('../types').Issue>(`/issues/${issueId}/verifier`),
  /** Délai de traitement et récurrence (CX Manager seul, contrôlé par le serveur). Champ absent : inchangé ; null : effacé. */
  modifierDelaiRecurrence: (issueId: string, data: { date_limite_sla?: string | null; issue_origine_id?: string | null }) =>
    api.patch<import('../types').Issue>(`/issues/${issueId}/delai-recurrence`, data),
  // Journal d'escalade : une escalade est un enregistrement manuel, sans changement de statut ni notification.
  listEscalades: (issueId: string) =>
    api.get<import('../types').IssueEscalation[]>(`/issues/${issueId}/escalations`),
  escalader: (issueId: string, motif: import('../types').EscaladeMotif) =>
    api.post<import('../types').IssueEscalation>(`/issues/${issueId}/escalations`, { motif }),
};

// ── Demandes de contact (rappel client) ────────────────
export const demandesContactApi = {
  list: (params?: { traitee?: boolean; agence_id?: string; limit?: number; offset?: number }) =>
    api.get<import('../types').DemandeContactListItem[]>('/feedbacks/demandes-contact', { params }),
  /** « Marquer comme recontacté » : date, auteur et historique côté serveur ; renvoie la demande, coordonnées masquées. */
  traiter: (id: string) =>
    api.patch<{ message: string; deja_traitee: boolean; demande: import('../types').DemandeContactListItem }>(`/feedbacks/demandes-contact/${id}/traiter`),
};

// ── KPI ───────────────────────────────────────────────
export const kpisApi = {
  list: (params?: { jours?: number; agence_id?: string }) =>
    api.get<import('../types').KPICollectionResponse>('/kpis/', { params }),
};

// ── Secteurs (GET /secteurs) — source unique code/libellé pour le select du dashboard ──
export const secteursApi = {
  list: () => api.get<import('../types').SecteurInfo[]>('/secteurs/'),
};

// ── Système (Settings & Permissions) ──────────────────
export const systemApi = {
  // IA-08 : fiabilité mesurée de l'analyse du sentiment (« fiable » ou « indicatif »), même réponse pour tous les comptes.
  fiabiliteIA: () => api.get<FiabiliteIA>('/system/fiabilite-ia'),
  getSettings: () => api.get('/system/settings'),
  updateSettings: (data: object) => api.patch('/system/settings', data),
  getPermissions: () => api.get('/system/permissions'),
};

