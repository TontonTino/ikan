// Types TypeScript pour IKAN AI Dashboard

export type UserRole = 'admin' | 'cx_manager' | 'agency_manager' | 'rh' | 'chef_unite' | 'direction';
export type SentimentType = 'positif' | 'neutre' | 'negatif';
export type CriticiteType = 'faible' | 'moyenne' | 'elevee' | 'critique';
export type IdeaStatus = 'nouveau' | 'en_cours' | 'traite' | 'rejete';
export type PriorityLevel = 'low' | 'medium' | 'high' | 'critical';

export interface User {
  id: string;
  nom: string;
  prenom: string;
  email: string;
  role: UserRole;
  /** Second rôle cumulé (aujourd'hui : chef d'unité, pour un responsable d'agence) : le menu affiche les deux sections. */
  role_secondaire?: UserRole | null;
  organisation_id: string;
  agence_id?: string;
  organisation_nom?: string;
  organisation_logo?: string;
  agence_nom?: string;
  /** Pertinent uniquement pour role='cx_manager' : délai (1 à 168 h) avant qu'un avis négatif non traité devienne une alerte. */
  delai_alerte_negatif_heures?: number;
  /** AD-04 : mot de passe défini par un tiers (création, réinitialisation) : seul l'écran de changement est accessible. */
  doit_changer_mot_de_passe?: boolean;
  /** IA-07 : reçoit la synthèse hebdomadaire par e-mail (chef d'agence, CX Manager). */
  synthese_hebdo_active?: boolean;
}


export interface Organisation {
  id: string;
  nom: string;
  logo?: string;
  secteur_activite?: string | null;
  secteur?: string;
  // Code de secteur stable et son libellé (app/services/secteurs.py) — source à afficher
  // désormais, secteur_activite n'étant conservé que pour compatibilité.
  secteur_code: string;
  secteur_libelle?: string | null;
  pays_region: string;
  email_pro: string;
  email?: string;
  active: boolean;
  created_at: string;
  date_creation?: string;
  plan?: { code: string; nom: string } | null;
  /** Facturation manuelle : dernier jour payé (absent : pas d'échéance). */
  forfait_paye_jusqu_au?: string | null;
}

// ── Secteurs (GET /secteurs, app/schemas/secteur.py) ────
export interface SecteurInfo {
  code: string;
  libelle: string;
}

export interface Agence {
  id: string;
  organisation_id: string;
  nom: string;
  adresse?: string;
  ville?: string;
  telephone?: string | null;
  email?: string | null;
  latitude?: number;
  longitude?: number;
  active: boolean;
  seuil_alerte: number;
  photo?: string | null;
  date_creation: string;
  qr_code_token?: string;
  qr_code_url?: string;
  /** Nom du (premier) Agency Manager assigné, ou null si aucun. */
  manager_nom?: string | null;
}

export interface AgenceContexteItem {
  id: string;
  nom: string;
  ville: string | null;
}

export interface Categorie {
  id: string;
  agence_id: string;
  nom: string;
  active: boolean;
  est_categorie_suggestion: boolean;
  created_at: string;
  cree_par_id?: string | null;
  /** 'cx_manager' | 'agency_manager' | null (catégorie antérieure à cette fonctionnalité) */
  cree_par_role?: string | null;
}

export interface ActiviteAgenceItem {
  id: string;
  date: string;
  type_evenement: string;
  auteur_nom: string;
  auteur_role?: string | null;
  details?: string | null;
}

export type StatutTraitement = 'nouveau' | 'en_traitement' | 'en_cours' | 'resolu';

export interface HistoriqueFeedback {
  id: string;
  feedback_id: string;
  utilisateur_id?: string;
  auteur_nom: string;
  auteur_role: string;
  agence_nom?: string;
  type_evenement: string;
  ancien_statut?: string;
  nouveau_statut?: string;
  details?: string;
  date_evenement: string;
}

export interface ReponseClient {
  id: string;
  feedback_id: string;
  utilisateur_id?: string;
  auteur_nom: string;
  auteur_role: string;
  canal: 'telephone' | 'email' | 'whatsapp' | 'sms' | string;
  contenu: string;
  date_envoi: string;
}

export interface NoteInterne {
  id: string;
  date: string;
  auteur: string;
  texte: string;
}

export interface DemandeContact {
  id: string;
  nom?: string;
  telephone?: string;
  /** Numéro normalisé pour wa.me ; renseigné par l'API pour l'Agency Manager uniquement, null si invalide. */
  telephone_whatsapp?: string | null;
  email?: string;
  souhaite_etre_rappele: boolean;
  traitee: boolean;
  /** Traitement (migration 032) : null/absent pour une demande non traitée ou traitée avant la migration. */
  date_traitement?: string | null;
  traitee_par_nom?: string | null;
  /** Vrai quand la demande est traitée : l'API ne renvoie plus téléphone ni e-mail. */
  coordonnees_masquees?: boolean;
  /** null/absent = « Consentement non enregistré » (demande antérieure à la migration 030). */
  consentement_contact?: boolean | null;
  consentement_date?: string | null;
  consentement_retention_mois?: number | null;
}

export interface Feedback {
  id: string;
  qr_code_id: string;
  agence_id?: string;
  agence_nom?: string;
  categorie_id?: string;
  categorie_nom?: string;
  issue_id?: string;
  note: number;
  commentaire?: string;
  date_soumission: string;
  statut_traitement?: StatutTraitement;
  assigne_a_id?: string;
  assigne_a_nom?: string;
  date_assignation?: string;
  date_resolution?: string;
  action_a_prendre?: string;
  action_realisee?: boolean;
  suggestion_agence?: string;
  suggestion_agence_auteur?: string;
  suggestion_agence_date?: string;
  notes_internes?: NoteInterne[];
  discordance_status?: 'detectee' | 'confirmee' | 'traitee_faux_positif';
  analyse_ia?: {
    id: string;
    sentiment: SentimentType;
    criticite: CriticiteType;
    theme_principal?: string;
    discordance_detectee: boolean;
    score_sentiment?: number;
  };
  /** IA-01 : « indisponible » quand l'analyse automatique a échoué après toutes les reprises (avis intact). */
  analyse_statut?: 'disponible' | 'en_attente' | 'indisponible';
  demande_contact?: DemandeContact;
}

export interface AnalyseIA {
  id: string;
  feedback_id: string;
  sentiment: SentimentType;
  criticite: CriticiteType;
  theme_principal?: string;
  discordance_detectee: boolean;
  score_sentiment?: number;
  date_analyse: string;
}

/** Un changement de statut d'une suggestion (GET /suggestions/{id}/historique). Jamais de coordonnées du client. */
export interface HistoriqueSuggestion {
  id: string;
  ancien_statut: IdeaStatus | null;
  nouveau_statut: IdeaStatus;
  date: string;
  /** null : compte supprimé depuis. */
  auteur_nom: string | null;
  /** Valeur technique (agency_manager, cx_manager). */
  auteur_role: string | null;
  commentaire: string | null;
}

export interface Suggestion {
  id: string;
  /** null : idée envoyée seule (« Partager une idée »), sans avis ni note. */
  feedback_id: string | null;
  agence_id?: string | null;
  contenu: string;
  statut: IdeaStatus;
  date_soumission: string;
  date_traitement?: string;
  notes_internes?: string;
  /** Dernier changement de statut ; null/absent tant que la suggestion n'a jamais changé de statut. */
  dernier_changement?: HistoriqueSuggestion | null;
}

/** Origine d'un insight / d'une recommandation : règles déterministes, LLM, ou les deux. */
export type SourceAnalyse = 'regle' | 'llm' | 'hybride';

export interface Recommandation {
  id: string;
  analyse_ia_id: string;
  contenu: string;
  priorite: PriorityLevel;
  date_generation: string;
  traitee: boolean;
  source: SourceAnalyse;
}

export interface RecommandationOrg extends Recommandation {
  agence_id: string;
  agence_nom: string;
}

/** GET /recommandations/organisation/groupees (CX-09) : une entrée par agence ayant des recommandations dans l'état demandé. */
export interface RecommandationsAgenceGroupe {
  agence_id: string;
  agence_nom: string;
  /** Nombre total dans l'état demandé (peut dépasser les recommandations renvoyées). */
  nombre: number;
  plus_ancienne: string;
  recommandations: Recommandation[];
}

export interface RecommandationsGroupees {
  groupes: RecommandationsAgenceGroupe[];
  total: number;
}

export interface KPIAgence {
  agence_id: string;
  agence_nom: string;
  ville?: string;
  /** null si aucun avis sur la période. */
  taux_satisfaction: number | null;
  nombre_feedbacks: number;
  nombre_negatifs: number;
  nombre_suggestions: number;
  /** Borne inférieure de Wilson (0-1) : clé de tri uniquement, jamais affichée. */
  wilson_score: number;
  latitude?: number;
  longitude?: number;
}

export interface TendanceSatisfaction {
  date: string;
  taux: number;
  nombre_feedbacks: number;
}

export interface DashboardAgence {
  agence_id: string;
  agence_nom: string;
  periode: string;
  /** null si aucun avis sur la période. */
  taux_satisfaction: number | null;
  nombre_feedbacks: number;
  nombre_negatifs: number;
  nombre_critiques: number;
  nombre_suggestions: number;
  feedbacks_a_traiter: number;
  taux_prise_en_charge: number | null;
  /** Cycle de traitement de la période : nouveaux + pris en charge = total ; « analysés par l'IA » est un indicateur technique distinct. */
  feedbacks_nouveaux?: number;
  feedbacks_pris_en_charge?: number;
  feedbacks_resolus?: number;
  feedbacks_analyses_ia?: number;
  actions_ouvertes: number;
  tendances: TendanceSatisfaction[];
  themes: { theme: string; count: number; pourcentage: number }[];
  sentiments: { sentiment: SentimentType; count: number; pourcentage: number }[];
  discordances: number;
  /** Comparaison avec la période précédente de même durée (même agence). Absente d'un ancien serveur. */
  comparaison?: ComparaisonPeriode | null;
}

export interface ComparaisonPeriode {
  jours: number;
  /** 0 = aucun avis avant : « Pas de données avant », aucune évolution calculée. */
  nombre_feedbacks_precedent: number;
  satisfaction: StatKPI;
  total_feedbacks: StatKPI;
}

export interface DashboardSiege {
  organisation_id: string;
  periode: string;
  feedbacks_total: number;
  /** null si aucun avis sur la période. */
  taux_satisfaction_global: number | null;
  idees_en_attente: number;
  agences_actives: number;
  agences: KPIAgence[];
  tendances: TendanceSatisfaction[];
  themes_globaux: { theme: string; count: number; pourcentage: number }[];
  sentiments_globaux: { sentiment: string; count: number; pourcentage: number }[];
  nombre_discordances: number;
  nombre_critiques: number;
  evolution_feedbacks_total?: string | null;
  evolution_feedbacks_total_positive?: boolean;
  evolution_satisfaction?: string | null;
  evolution_satisfaction_positive?: boolean;
}

export interface Alerte {
  agence_id: string;
  agence_nom: string;
  taux_actuel: number;
  seuil: number;
  message: string;
  /** Gravité (AM-04) : « critique » à 15 points ou plus sous le seuil, sinon « important ». Absente d'un ancien serveur. */
  gravite?: 'critique' | 'important';
  /** Points de pourcentage sous le seuil. */
  ecart_seuil?: number;
  /**
   * Épisode de l'alerte (cycle de vie) : champs additifs, tous absents ou null sur un ancien serveur, sans épisode encore écrit ou quand l'interrupteur
   * ALERTES_EPISODES est coupé. Une alerte prise en charge RESTE dans la liste avec son état.
   */
  episode_id?: string | null;
  episode_statut?: 'detectee' | 'prise_en_charge' | null;
  /** Première constatation par IKAN (date exacte). */
  detecte_le?: string | null;
  /** Début de la condition « sous le seuil », reconstitué d'après les avis : TOUJOURS approximatif. */
  debut_condition?: string | null;
  debut_approximatif?: boolean | null;
  /** Vrai si la reconstitution du début a atteint sa limite (30 jours) : l'épisode est peut-être plus ancien (« au moins »). */
  debut_remontee_limitee?: boolean | null;
  pris_en_charge_le?: string | null;
  pris_en_charge_par_nom?: string | null;
  commentaire_prise_en_charge?: string | null;
}

export type StatutEpisode = 'detectee' | 'prise_en_charge' | 'terminee';
export type CauseFinEpisode = 'retablie' | 'donnees_insuffisantes' | 'seuil_modifie' | 'agence_desactivee';

/** Un épisode d'alerte de seuil (GET /alertes/episodes). Dates en UTC ; aucune durée n'est certaine (voir duree_*). */
export interface EpisodeHistorique {
  episode_id: string;
  agence_id: string;
  agence_nom: string;
  type: string;
  statut: StatutEpisode;
  gravite_ouverture?: 'critique' | 'important' | null;
  detecte_le: string;
  debut_condition: string;
  debut_approximatif: boolean;
  debut_remontee_limitee: boolean;
  fin_condition?: string | null;
  terminee_le?: string | null;
  fin_cause?: CauseFinEpisode | null;
  duree_minutes: number;
  duree_approximative: boolean;
  duree_minimale: boolean;
  duree_en_cours: boolean;
  taux_ouverture: number;
  seuil_ouverture: number;
  taux_fermeture?: number | null;
  seuil_fermeture?: number | null;
  pris_en_charge_le?: string | null;
  pris_en_charge_par_nom?: string | null;
}

/** GET /alertes/episodes/{id} : l'épisode, plus le commentaire de prise en charge et le délai (deux instants constatés : exact). */
export interface EpisodeDetail extends EpisodeHistorique {
  commentaire_prise_en_charge?: string | null;
  delai_prise_en_charge_minutes?: number | null;
  created_at: string;
}

export interface HistoriqueEpisodesResponse {
  episodes: EpisodeHistorique[];
  /** Pagination par curseur : à renvoyer dans `curseur` ; null = dernière page. */
  curseur_suivant?: string | null;
  limite: number;
  /** false : l'interrupteur ALERTES_EPISODES est coupé (liste vide par indisponibilité). */
  episodes_disponibles?: boolean;
  /** false : forfait sans alertes. */
  alertes_incluses?: boolean;
}

export interface AlerteFeedback {
  feedback_id: string;
  agence_id: string;
  agence_nom: string;
  note: number;
  categorie_nom?: string | null;
  /** 'note_basse' | 'sentiment_negatif' | 'note_basse_et_sentiment_negatif' (GET /alertes) */
  raison: string;
  commentaire?: string | null;
  date_soumission: string;
  /** Statut de traitement tel qu'en base (« nouveau », « en_traitement », « en_cours »). Absent d'un ancien serveur ; une valeur inconnue n'est jamais affichée. */
  statut_traitement?: string | null;
}

/** Agence ACTUELLEMENT sous son seuil (CX Manager) : satisfaction glissante de 7 jours, au moins 3 avis. */
export interface AgenceSousSeuil {
  agence_id: string;
  agence_nom: string;
  taux_actuel: number;
  seuil: number;
  /** Points de pourcentage sous le seuil (> 0). */
  ecart_seuil: number;
  /** Restée sous le seuil en continu pendant 48 h : c'est ce qui déclenche l'alerte du CX Manager. */
  depuis_plus_de_48h: boolean;
  gravite?: 'critique' | 'important';
}

export interface AlertesResponse {
  alertes_seuil: Alerte[];
  alertes_feedback: AlerteFeedback[];
  /** CX Manager : toutes les agences actuellement sous leur seuil, la plus en difficulté d'abord. Absent d'un ancien serveur. */
  agences_sous_seuil?: AgenceSousSeuil[];
  /** false : le forfait n'inclut pas les alertes (listes vides par indisponibilité, pas par absence d'alerte). */
  alertes_incluses?: boolean;
}

export interface AdminUserItem {
  id: string;
  nom: string;
  prenom: string;
  email: string;
  role: string;
  agence_nom?: string | null;
  agences_count: number;
  active: boolean;
  derniere_connexion?: string | null;
}

export interface AdminAgenceItem {
  id: string;
  nom: string;
  ville?: string | null;
  adresse?: string | null;
  active: boolean;
  seuil_alerte: number;
}

export interface AdminOrganisationHierarchy {
  id: string;
  nom: string;
  logo?: string | null;
  secteur_activite?: string | null;
  pays_region?: string | null;
  email_pro?: string | null;
  active: boolean;
  created_at?: string | null;
  cx_managers_count: number;
  agency_managers_count: number;
  agences_count: number;
  plan_code?: string | null;
  plan_nom?: string | null;
  cx_managers: AdminUserItem[];
  agency_managers: AdminUserItem[];
  agences: AdminAgenceItem[];
  users: AdminUserItem[];
}

export interface RepartitionForfaitItem {
  code: string;
  nom: string;
  nombre: number;
}

/** Vue STRICTEMENT structurelle : aucune donnée dérivée des feedbacks. */
export interface DashboardAdminStats {
  total_organisations: number;
  total_agences: number;
  total_cx_managers: number;
  total_agency_managers: number;
  total_utilisateurs_actifs: number;
  repartition_forfaits: RepartitionForfaitItem[];
  organisations_overview: AdminOrganisationHierarchy[];
}

// ── Statistiques & Analyses Spécifiques ────────────────
export interface StatKPI {
  /** 'no_data' : aucune observation — valeur et valeur_num sont alors null. */
  status: 'ok' | 'no_data';
  valeur: string | number | null;
  valeur_num: number | null;
  valeur_precedente?: number | null;
  evolution?: string | null;
  is_positive: boolean;
  periode_comparaison?: string;
  sous_titre?: string | null;
}

export interface EvolutionPoint {
  date: string;
  label: string;
  feedbacks: number;
  traites: number;
  satisfaction: number;
  positifs: number;
  neutres: number;
  negatifs: number;
}

/** Part d'avis négatifs d'une période et son évolution (CX-05). `evolution_pts` > 0 : plus d'avis négatifs (défavorable). */
export interface PartNegatifs {
  negatifs: number;
  total: number;
  /** null si aucun avis sur la période (jamais 0). */
  part: number | null;
  total_precedent: number;
  part_precedente: number | null;
  /** Écart en points ; null sauf si statut_evolution = "ok". */
  evolution_pts: number | null;
  statut_evolution: 'ok' | 'insuffisant' | 'sans_avis';
}

export interface ThemeStatsDetail {
  theme: string;
  label: string;
  count: number;
  pourcentage: number;
  sentiment_predominant: string;
  negatifs?: number;
  part_negatifs?: PartNegatifs | null;
  /** Seulement dans GET /feedbacks/themes/synthese. */
  agences_concernees?: number | null;
  /** critique | elevee | moyenne | faible ; null : aucun avis analysé. */
  gravite_frequente?: string | null;
  verbatims?: string[];
}

/** GET /feedbacks/themes/synthese : 20 thèmes au plus, sur tous les avis du périmètre et de la période. */
export interface ThemesSynthese {
  themes: ThemeStatsDetail[];
  total_avis: number;
  jours?: number | null;
}

export interface AgenceRankDetail {
  agence_id: string;
  agence_nom: string;
  ville?: string | null;
  /** null si aucun avis sur la période. */
  satisfaction_rate: number | null;
  total_feedbacks: number;
  feedbacks_traites: number;
  taux_traitement: number | null;
  alertes_critiques: number;
  tendance_val?: string | null;
  tendance_positive: boolean;
  wilson_score: number;
  part_negatifs?: PartNegatifs | null;
}

export interface AgenceImpacteeItem {
  agence_id: string;
  agence_nom: string;
  ville?: string | null;
  alertes_count: number;
  satisfaction_rate: number | null;
}

export interface AlerteSyntheseDetail {
  total_critiques: number;
  agences_impactees: AgenceImpacteeItem[];
  evolution_pct?: string | null;
  evolution_positive: boolean;
}

export interface InsightIADetail {
  id: string;
  type: 'point_fort' | 'recommandation' | 'point_vigilance' | 'synthese';
  titre: string;
  description: string;
  priorite?: 'low' | 'medium' | 'high' | 'critical';
  agence_nom?: string | null;
  date?: string | null;
  source: SourceAnalyse;
}

export interface OrganisationStructure {
  organisation_id: string;
  nom: string;
  logo?: string | null;
  secteur?: string | null;
  agences_count: number;
  utilisateurs_count: number;
  plan_code?: string | null;
  plan_nom?: string | null;
}

export interface StatsCXResponse {
  organisation_id?: string | null;
  organisation_nom?: string | null;
  periode_jours: number;
  periode_label: string;
  agence_filtree_id?: string | null;
  agence_filtree_nom?: string | null;
  kpis: Record<string, StatKPI>;
  evolution_satisfaction: EvolutionPoint[];
  evolution_volume: EvolutionPoint[];
  sentiments: { sentiment: string; count: number; pourcentage: number }[];
  themes: ThemeStatsDetail[];
  agences_ranking: AgenceRankDetail[];
  alertes_synthese: AlerteSyntheseDetail;
  insights_ia: InsightIADetail[];
  part_negatifs?: PartNegatifs | null;
  themes_total_avis?: number;
}

export interface StatsAgenceResponse {
  agence_id: string;
  agence_nom: string;
  ville?: string | null;
  organisation_nom?: string | null;
  periode_jours: number;
  periode_label: string;
  kpis: Record<string, StatKPI>;
  evolution_satisfaction: EvolutionPoint[];
  evolution_volume: EvolutionPoint[];
  sentiments: { sentiment: string; count: number; pourcentage: number }[];
  themes: ThemeStatsDetail[];
  alertes_synthese: AlerteSyntheseDetail;
  insights_ia: InsightIADetail[];
}

export interface CompteurStructurel {
  valeur: number;
  sous_titre?: string | null;
}

export interface StatsAdminResponse {
  kpis: Record<string, CompteurStructurel>;
  repartition_forfaits: RepartitionForfaitItem[];
  organisations: OrganisationStructure[];
}


// ── Forfait & utilisation de l'organisation (agences et CX : ajout refusé au-delà ; avis : jamais bloqués) ─
export interface QuotaUtilisation {
  actuel: number;
  /** null = illimité */
  max: number | null;
}

export interface FonctionnaliteStatut {
  code: string;
  libelle: string;
  /** a_venir : non implémentée, identique pour tous les forfaits */
  statut: 'disponible' | 'verrouille' | 'a_venir';
  actif: boolean;
}

export interface UtilisationOrganisation {
  plan: { code: string; nom: string } | null;
  cx_managers: QuotaUtilisation;
  agences: QuotaUtilisation;
  feedbacks_ce_mois: QuotaUtilisation;
  fonctionnalites: FonctionnaliteStatut[];
  /** Facturation manuelle : dernier jour payé (absent : pas d'échéance). */
  forfait_paye_jusqu_au?: string | null;
  /** Faux pendant le pilote : le forfait se demande à l'équipe, qui envoie la facture. */
  paiement_en_ligne?: boolean;
}

// ── Supervision Admin de la facturation ───────────────────────────────
export interface RepartitionForfait {
  id: string;
  code: string;
  nom: string;
  nombre: number;
}

export interface VueEnsembleFacturation {
  repartition: RepartitionForfait[];
  nb_conversions_30j: number;
  nb_base_calcul_30j: number;
  /** null si nb_base_calcul_30j == 0 (rien a mesurer sur la fenetre) */
  taux_conversion_30j: number | null;
}

export interface OrganisationPaiementEchoue {
  organisation_id: string;
  organisation_nom: string;
  plan_code: string;
  plan_nom: string;
  payment_failed_at: string;
  /** peut etre negatif si le job de degradation n'est pas encore passe */
  jours_restants_avant_degradation: number;
}

export interface ChangementPlanHistoriqueItem {
  id: string;
  ancien_plan_code: string | null;
  ancien_plan_nom: string | null;
  nouveau_plan_code: string;
  nouveau_plan_nom: string;
  raison: string | null;
  source: 'stripe' | 'admin_override' | 'auto_downgrade';
  modifie_par_nom: string | null;
  created_at: string;
}

// ── Veille & Réseaux Sociaux (CX Manager uniquement) ──────────────────
/** Page Facebook connectée, telle qu'exposée par GET /veille/facebook/status (jamais de jeton). */
export interface VeilleFacebookPage {
  id: string;
  page_id: string;
  page_name: string;
  status: 'active' | 'reauth_required' | 'revoked' | 'error';
  /** Timestamp Unix (secondes) ; 0 ou null = pas d'expiration connue. */
  expires_at: number | null;
  data_access_expires_at: number | null;
  needs_attention: boolean;
  last_sync_at: string | null;
}

export interface VeilleFacebookStatus {
  service: 'online' | 'offline' | 'disabled' | 'error';
  /** false si le service répond mais que la liste des Pages n'a pas pu être lue. */
  pages_disponibles: boolean;
  pages: VeilleFacebookPage[];
}

export interface VeilleFacebookScrapeResponse {
  status: string;
  collected_count: number;
  ingestion: { ingested_count: number; duplicate_count: number; ignored_empty_count: number } | null;
}

export interface VeilleMention {
  id: string;
  plateforme: string;
  type_contenu: string;
  texte: string;
  sentiment: SentimentType;
  score_sentiment: number;
  theme_principal: string | null;
  theme_confidence: number | null;
  date_publication: string | null;
  date_analyse: string | null;
  url_source: string | null;
  agence_nom: string | null;
}

export interface VeilleMentionsResponse {
  total: number;
  items: VeilleMention[];
}

export interface VeilleSentimentBucket {
  count: number;
  pourcentage: number;
}

export interface VeilleThemeBucket {
  theme_principal: string | null;
  count: number;
  pourcentage: number;
}

export interface VeilleSyntheseJour {
  date: string;
  positif: number;
  neutre: number;
  negatif: number;
}

export interface VeilleSyntheseResponse {
  total: number;
  par_sentiment: Record<SentimentType, VeilleSentimentBucket>;
  par_theme: VeilleThemeBucket[];
  serie_journaliere: VeilleSyntheseJour[];
}

// ── Issues (app/schemas/issue.py) ──────────────────────
export type IssueStatut = 'ouverte' | 'action_en_cours' | 'resolue' | 'verifiee' | 'reouverte';

export interface Issue {
  id: string;
  organisation_id: string;
  agence_id: string;
  agence_nom?: string;
  titre: string;
  description?: string;
  statut: IssueStatut;
  severite: CriticiteType;
  categorie_id?: string;
  categorie_nom?: string;
  theme_principal?: string;
  necessite_action: boolean;
  premiere_detection: string;
  derniere_detection?: string;
  date_resolution?: string;
  date_verification?: string;
  /** Délai de traitement fixé pour ce problème (GET /issues) ; absent si aucun délai n'a été défini. */
  date_limite_sla?: string | null;
  /** Problème d'origine si celui-ci est une récidive (GET /issues). */
  issue_origine_id?: string | null;
  // Chiffres calculés à la lecture par `GET /issues/` (liste seulement ; absents du détail et d'un serveur plus ancien : on n'affiche alors rien).
  nb_avis?: number;
  nb_actions?: number;
  /** Actions ni terminées ni annulées. */
  nb_actions_a_faire?: number;
  /** Plus proche échéance parmi les actions à faire ; null si aucune. */
  prochaine_echeance?: string | null;
  /** true / false seulement si un délai est fixé ET que le problème reste à traiter ; null sinon (on n'affiche alors rien). */
  en_retard?: boolean | null;
  created_at: string;
  updated_at: string;
}

/** Motif contrôlé d'une escalade (app/models/enums.py::IssueEscalationReason). */
export type EscaladeMotif = 'sla' | 'criticite' | 'risque_client' | 'decision_manageriale' | 'autre';

/** Entrée du journal d'escalade d'un problème (GET /issues/{id}/escalations). */
export interface IssueEscalation {
  id: string;
  issue_id: string;
  date_evenement: string;
  motif: EscaladeMotif;
  declenchee_par_id: string;
  declenchee_par_nom: string;
  declenchee_par_role: UserRole;
  created_at: string;
}

export interface ActionCorrective {
  id: string;
  issue_id: string;
  titre: string;
  description?: string;
  statut: string;
  responsable_id?: string;
  /** Prénom et nom du responsable, fournis par l'API (lisibles aussi par l'Agency Manager). */
  responsable_nom?: string | null;
  echeance?: string;
  date_completion?: string;
  created_at: string;
  updated_at: string;
}

/** Événement du fil d'un problème (`GET /issues/{id}/historique`) : lu tel que la base le contient ; `auteur_nom` null si inconnu ; `details` seulement pour le titre d'une action. */
export interface EvenementProbleme {
  id: string;
  type_evenement: string;
  date_evenement: string;
  auteur_nom?: string | null;
  auteur_role?: string | null;
  ancien_statut?: string | null;
  nouveau_statut?: string | null;
  details?: string | null;
}

/** Ligne de `GET /issues/actions` : une action d'un problème, avec son problème d'origine. `en_retard` : null sans échéance ou si l'action est faite. */
export interface ActionProbleme {
  id: string;
  issue_id: string;
  titre: string;
  description?: string | null;
  statut: string;
  responsable_id?: string | null;
  responsable_nom?: string | null;
  echeance?: string | null;
  date_completion?: string | null;
  created_at: string;
  en_retard: boolean | null;
  /** Seule action à faire de son problème : la terminer le fait passer à « Résolu ». */
  derniere_a_faire: boolean;
  issue_titre: string;
  agence_id: string;
  agence_nom?: string | null;
}

export interface IssueDetail extends Issue {
  feedbacks: Feedback[];
  actions: ActionCorrective[];
}

// ── KPI (app/schemas/kpi.py) ────────────────────────────
export interface KPIResult {
  code: string;
  label: string;
  unit: 'percent' | 'count' | 'hours' | 'points';
  status: 'ok' | 'no_data';
  value: number | null;
  numerator: number | null;
  denominator: number | null;
  verified_count: number | null;
  requiring_action_count: number | null;
  // Famille posée par l'endpoint (app/services/kpi/packs.py) : 'commun_prioritaire' |
  // 'commun_operationnel' | 'sectoriel'. Absente seulement sur une réponse d'avant cette
  // phase mise en cache côté client — jamais attendue comme null par un KPI réel.
  famille?: string | null;
  // Nombre d'Issues non classées — utilisé seulement par TEL_PART_HORS_PERIMETRE.
  non_classees_count?: number | null;
}

export interface KPICollectionResponse {
  organisation_id: string;
  agence_id: string | null;
  jours: number;
  kpis: KPIResult[];
  // Secteur de l'organisation et disponibilité de son pack sectoriel — permet à
  // KpiCoreGrid d'afficher la note "bientôt disponibles" sans appel supplémentaire.
  secteur_code?: string | null;
  pack_disponible?: boolean;
}

// ── Demandes de contact (app/schemas/feedback.py::DemandeContactListItem) ──
export interface DemandeContactListItem {
  id: string;
  nom?: string;
  telephone?: string;
  /** Numéro normalisé pour wa.me ; renseigné par l'API pour l'Agency Manager uniquement, null si invalide. */
  telephone_whatsapp?: string | null;
  email?: string;
  souhaite_etre_rappele: boolean;
  traitee: boolean;
  /** Traitement (migration 032) : null/absent pour une demande non traitée ou traitée avant la migration. */
  date_traitement?: string | null;
  traitee_par_nom?: string | null;
  /** Vrai quand la demande est traitée : l'API ne renvoie plus téléphone ni e-mail. */
  coordonnees_masquees?: boolean;
  /** null/absent = « Consentement non enregistré » (demande antérieure à la migration 030). */
  consentement_contact?: boolean | null;
  consentement_date?: string | null;
  consentement_retention_mois?: number | null;
  feedback_id: string;
  date_demande: string;
  feedback_commentaire?: string;
  feedback_note: number;
  agence_nom?: string;
}

export interface JournalAuditEntree {
  id: string;
  date_action: string;
  acteur_id: string | null;
  acteur_role: string;
  acteur_email: string | null;
  action: string;
  cible_type: string | null;
  cible_id: string | null;
  cible_libelle: string | null;
  organisation_id: string | null;
  resultat: string;
  details: Record<string, unknown> | null;
  adresse_ip: string | null;
}

/** IA-08 : fiabilité mesurée de l'analyse du sentiment (GET /system/fiabilite-ia). */
export interface FiabiliteIA {
  statut: 'fiable' | 'indicatif';
  raison: string;
  cible: number;
  exactitude_sentiment: number | null;
  avis: number | null;
  source: string | null;
  date: string | null;
}

/** Facturation manuelle : paiement reçu hors ligne, enregistré par l'administrateur. */
export interface PaiementManuel {
  id: string;
  plan_id: string;
  plan_nom: string | null;
  montant_fcfa: number;
  moyen: 'virement' | 'orange_money' | 'moov_money' | 'especes' | 'cheque' | 'autre';
  moyen_libelle: string;
  reference: string | null;
  periode_debut: string;
  periode_fin: string;
  note: string | null;
  saisi_par_email: string | null;
  cree_le: string;
}
