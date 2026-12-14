import type { EquipeMois } from '../equipe/types';

export type Quadrant = 'a_valoriser' | 'outils_ou_offre' | 'a_surveiller' | 'priorite';

/** GET /direction/tableau — chiffres déjà agrégés par l'API (seuil d'anonymat, minimum d'avis par mois). */
export interface TableauDirection {
  seuil: number;
  mois: EquipeMois[];
  mois_courant: string;
  sante: {
    clients: { serie: (number | null)[]; note: number | null; note_precedente: number | null; avis_mois: number; avis_6_mois: number };
    equipes: { serie: (number | null)[]; moral: number | null; moral_precedent: number | null; enps: number | null };
  };
  zones: { id: string; nom: string; quadrant: Quadrant | null; moral: number | null; satisfaction: number | null }[];
  priorites: {
    id: string;
    nom: string;
    quadrant: Quadrant | null;
    alerte_moral: 'baisse' | 'bas' | null;
    moral: number | null;
    satisfaction: number | null;
    cause_employes: string | null;
    cause_clients: string | null;
  }[];
  actions: {
    equipes: { total: number; faites: number; en_cours: number; a_faire: number; en_retard: number };
    clients: { total: number; terminees: number; en_cours: number; en_retard: number };
    retours_publies: number;
  };
  fiabilite: {
    participation: number | null;
    reponses: number | null;
    effectif: number;
    niveau: 'solide' | 'moyenne' | 'faible' | null;
    avis_clients_mois: number;
    avis_clients_6_mois: number;
  };
  synthese: string[];
}
