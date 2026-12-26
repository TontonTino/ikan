/*
 * Facturation manuelle (pilote) : calculs de dates et d'affichage, purs et testés (AdminFacturationPage, ModalePaiement).
 * Les dates circulent au format AAAA-MM-JJ, sans fuseau : ce sont des jours calendaires, pas des instants.
 */

export const MOYENS: { valeur: string; libelle: string }[] = [
  { valeur: 'orange_money', libelle: 'Orange Money' },
  { valeur: 'moov_money', libelle: 'Moov Money' },
  { valeur: 'virement', libelle: 'Virement bancaire' },
  { valeur: 'especes', libelle: 'Espèces' },
  { valeur: 'cheque', libelle: 'Chèque' },
  { valeur: 'autre', libelle: 'Autre' },
];

const MOIS = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre'];

function parse(iso: string): [number, number, number] {
  const [a, m, j] = iso.split('-').map(Number);
  return [a, m, j];
}

function iso(a: number, m: number, j: number): string {
  return `${a}-${String(m).padStart(2, '0')}-${String(j).padStart(2, '0')}`;
}

export function aujourdhui(maintenant: Date = new Date()): string {
  return iso(maintenant.getFullYear(), maintenant.getMonth() + 1, maintenant.getDate());
}

export function ajouterJours(date: string, jours: number): string {
  const [a, m, j] = parse(date);
  const d = new Date(Date.UTC(a, m - 1, j + jours));
  return iso(d.getUTCFullYear(), d.getUTCMonth() + 1, d.getUTCDate());
}

/** Dernier jour d'une période de `mois` mois commençant à `debut` (1er janvier + 1 mois → 31 janvier). */
export function finDePeriode(debut: string, mois: number): string {
  const [a, m, j] = parse(debut);
  const cible = new Date(Date.UTC(a, m - 1 + mois, 1));
  const dernierDuMois = new Date(Date.UTC(cible.getUTCFullYear(), cible.getUTCMonth() + 1, 0)).getUTCDate();
  const jour = Math.min(j, dernierDuMois);
  return ajouterJours(iso(cible.getUTCFullYear(), cible.getUTCMonth() + 1, jour), -1);
}

/** Début proposé : le lendemain de l'échéance si elle n'est pas passée, sinon aujourd'hui. */
export function debutPropose(payeJusquAu: string | null | undefined, jour: string): string {
  if (payeJusquAu && payeJusquAu >= jour) return ajouterJours(payeJusquAu, 1);
  return jour;
}

export function joursEntre(de: string, a: string): number {
  const [a1, m1, j1] = parse(de);
  const [a2, m2, j2] = parse(a);
  return Math.round((Date.UTC(a2, m2 - 1, j2) - Date.UTC(a1, m1 - 1, j1)) / 86_400_000);
}

export function dateLisible(date: string): string {
  const [a, m, j] = parse(date);
  return `${j}${j === 1 ? 'er' : ''} ${MOIS[m - 1]} ${a}`;
}

export function fcfa(montant: number): string {
  return `${montant.toLocaleString('fr-FR').replace(/\s/g, '\u202f')}\u00a0FCFA`;
}

export type EtatEcheance = { ton: 'neutre' | 'bon' | 'surveiller' | 'critique'; texte: string };

/** Badge « Payé jusqu'au » : passé → critique, 15 jours ou moins → à surveiller. */
export function etatEcheance(payeJusquAu: string | null | undefined, jour: string): EtatEcheance {
  if (!payeJusquAu) return { ton: 'neutre', texte: 'Sans échéance' };
  const reste = joursEntre(jour, payeJusquAu);
  if (reste < 0) return { ton: 'critique', texte: `Échue le ${dateLisible(payeJusquAu)}` };
  if (reste === 0) return { ton: 'surveiller', texte: 'Se termine aujourd’hui' };
  if (reste <= 15) return { ton: 'surveiller', texte: `Jusqu’au ${dateLisible(payeJusquAu)} (${reste} j)` };
  return { ton: 'bon', texte: `Jusqu’au ${dateLisible(payeJusquAu)}` };
}

export function erreurPaiement(p: { planId: string; montant: string; debut: string; fin: string }): string | null {
  if (!p.planId) return 'Choisissez le forfait payé.';
  const montant = Number(p.montant.replace(/\s/g, ''));
  if (!Number.isInteger(montant) || montant <= 0) return 'Indiquez le montant reçu, en FCFA (nombre entier).';
  if (!p.debut || !p.fin) return 'Indiquez le début et la fin de la période payée.';
  if (p.fin <= p.debut) return 'La fin de la période doit être après son début.';
  if (joursEntre(p.debut, p.fin) > 400) return 'Une période ne peut pas dépasser un an.';
  return null;
}
