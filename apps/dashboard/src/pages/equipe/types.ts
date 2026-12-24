// Types du mode Équipe : ce que renvoie l'API (apps/api/app/services/equipe_resultats.py, endpoints/equipe.py).
// Une valeur `null` signifie « masquée sous le seuil d'anonymat », jamais « zéro ».

export interface EquipeMois {
  cle: string;
  libelle: string;
}

export interface EquipeSousUnite {
  id: string;
  nom: string;
  visible: boolean;
  reponses: number | null;
  moral: number | null;
  motif_masquage: string | null;
}

export interface EquipeUniteResultat {
  id: string;
  nom: string;
  groupe: string;
  metier: 'premiere_ligne' | 'siege' | 'technique';
  effectif: number;
  visible: boolean;
  reponses: number | null;
  moral: number | null;
  serie: (number | null)[];
  sous_unites: EquipeSousUnite[];
}

export interface EquipeThemeScore {
  theme: string;
  score: number;
}

export interface EquipeVueEnsemble {
  /** « organisation » (RH, direction) ou « unites » (chef d'unité : ses unités seulement). */
  perimetre?: 'organisation' | 'unites';
  /** Vue d'un chef : la moyenne de l'organisation, en repère. */
  serie_organisation?: (number | null)[];
  seuil: number;
  mois: EquipeMois[];
  mois_courant: string;
  mois_precedent: string;
  effectif_total: number;
  reponses: number | null;
  participation: number | null;
  moral: number | null;
  moral_mois_precedent: number | null;
  serie: (number | null)[];
  enps: number | null;
  unites: EquipeUniteResultat[];
  themes: { metier: string; reponses: number; scores: EquipeThemeScore[] }[];
  alertes: { type: 'baisse' | 'bas'; unite_id: string; unite: string; valeurs: number[] }[];
}

export interface EquipeCroisementUnite {
  id: string;
  nom: string;
  groupe: string;
  visible: boolean;
  agences: string[];
  moral: (number | null)[];
  satisfaction: (number | null)[];
  quadrant: 'a_valoriser' | 'outils_ou_offre' | 'a_surveiller' | 'priorite' | null;
  employes: { theme: string; mentions: number; reponses: number } | null;
  clients: { theme: string; mentions: number; avis: number } | null;
}

export interface EquipeCroisement {
  seuil: number;
  mois: EquipeMois[];
  unites: EquipeCroisementUnite[];
}

export type EquipeMetier = 'premiere_ligne' | 'siege' | 'technique';

export interface EquipeUniteLien {
  id: string;
  nom: string;
  groupe: string;
  metier: string;
  effectif: number;
  parent_id: string | null;
  code: string;
  lien: string;
  agences: { id: string; nom: string }[];
}

export interface EquipeThemeIdees {
  theme: string;
  nombre: number;
  idees: { texte: string; semaine: string; unite: string }[];
}

export type EquipeStatutAction = 'a_faire' | 'en_cours' | 'fait';

export interface EquipeAction {
  id: string;
  titre: string;
  origine: string;
  responsable: string;
  echeance: string | null;
  statut: EquipeStatutAction;
  /** Équipe concernée (toujours renseignée pour une action d'un chef d'unité). */
  unite_id?: string | null;
  unite?: string | null;
}

export interface EquipeRetour {
  id: string;
  vous_avez_dit: string;
  nous_faisons: string;
  etat: string;
}

export interface EquipeChef {
  id: string;
  nom: string;
  prenom: string;
  email: string;
  active: boolean;
  /** Vrai : responsable d'agence qui est AUSSI chef d'unité (un compte, deux sections de menu). */
  cumul: boolean;
  agence: string | null;
  unites: { id: string; nom: string }[];
}

/** RH-07 : une question du baromètre, agrégée par le serveur (rien sous le seuil d'anonymat). */
export interface EquipeQuestionResultat {
  cle: string;
  theme: string;
  texte: string;
  serie: (number | null)[];
  score: number | null;
  ecart: number | null;
  repartition: { favorable: number; neutre: number; defavorable: number } | null;
}

export interface EquipeQuestions {
  seuil: number;
  perimetre: 'organisation' | 'unites' | 'unite';
  unite: { id: string; nom: string } | null;
  mois: EquipeMois[];
  mois_courant: string;
  reponses: number | null;
  communes: EquipeQuestionResultat[];
  metiers: { metier: EquipeMetier; libelle: string; reponses: number; questions: EquipeQuestionResultat[] }[];
}
