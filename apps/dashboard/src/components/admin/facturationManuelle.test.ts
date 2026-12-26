import { describe, expect, it } from 'vitest';
import { ajouterJours, dateLisible, debutPropose, erreurPaiement, etatEcheance, fcfa, finDePeriode, joursEntre } from './facturationManuelle';
import modale from './ModalePaiement.tsx?raw';
import page from '../../pages/admin/AdminFacturationPage.tsx?raw';
import menu from '../layout/UserMenu.tsx?raw';

describe('Facturation manuelle — dates', () => {
  it('fin de période : dernier jour couvert, mois de longueurs différentes', () => {
    expect(finDePeriode('2027-01-01', 1)).toBe('2027-01-31');
    expect(finDePeriode('2027-01-01', 3)).toBe('2027-03-31');
    expect(finDePeriode('2027-01-01', 12)).toBe('2027-12-31');
    expect(finDePeriode('2027-01-31', 1)).toBe('2027-02-27');     // 31 janvier + 1 mois = 28 février (exclu)
    expect(finDePeriode('2028-01-31', 1)).toBe('2028-02-28');     // année bissextile
    expect(finDePeriode('2026-12-15', 1)).toBe('2027-01-14');
  });

  it('début proposé : lendemain de l’échéance si elle court encore, sinon aujourd’hui', () => {
    expect(debutPropose('2027-03-31', '2027-03-20')).toBe('2027-04-01');
    expect(debutPropose('2027-03-31', '2027-03-31')).toBe('2027-04-01');
    expect(debutPropose('2027-03-31', '2027-04-10')).toBe('2027-04-10');
    expect(debutPropose(null, '2027-04-10')).toBe('2027-04-10');
  });

  it('calculs de jours et affichage', () => {
    expect(ajouterJours('2027-02-28', 1)).toBe('2027-03-01');
    expect(joursEntre('2027-01-01', '2027-12-31')).toBe(364);
    expect(dateLisible('2027-03-01')).toBe('1er mars 2027');
    expect(dateLisible('2027-03-31')).toBe('31 mars 2027');
    expect(fcfa(150000)).toBe('150\u202f000\u00a0FCFA');
  });
});

describe('Facturation manuelle — échéance et saisie', () => {
  it('badge d’échéance : sans, lointaine, proche, aujourd’hui, passée', () => {
    expect(etatEcheance(null, '2027-01-10')).toEqual({ ton: 'neutre', texte: 'Sans échéance' });
    expect(etatEcheance('2027-03-31', '2027-01-10').ton).toBe('bon');
    expect(etatEcheance('2027-03-31', '2027-03-20')).toEqual({ ton: 'surveiller', texte: 'Jusqu’au 31 mars 2027 (11 j)' });
    expect(etatEcheance('2027-03-31', '2027-03-31').texte).toBe('Se termine aujourd’hui');
    expect(etatEcheance('2027-03-31', '2027-04-02')).toEqual({ ton: 'critique', texte: 'Échue le 31 mars 2027' });
  });

  it('contrôles de saisie', () => {
    const ok = { planId: 'p', montant: '150 000', debut: '2027-01-01', fin: '2027-01-31' };
    expect(erreurPaiement(ok)).toBeNull();
    expect(erreurPaiement({ ...ok, planId: '' })).toMatch(/forfait/);
    expect(erreurPaiement({ ...ok, montant: '0' })).toMatch(/montant/);
    expect(erreurPaiement({ ...ok, montant: '12,5' })).toMatch(/montant/);
    expect(erreurPaiement({ ...ok, fin: '2026-12-31' })).toMatch(/après son début/);
    expect(erreurPaiement({ ...ok, fin: '2028-06-30' })).toMatch(/un an/);
  });

  it('la modale ne propose que des forfaits payants et des durées en mois', () => {
    expect(modale).toContain("forfaits.filter((f) => f.code !== 'gratuit')");
    expect(modale).toContain('const DUREES = [1, 3, 6, 12];');
  });

  it('la page affiche l’échéance et l’action « Enregistrer un paiement »', () => {
    expect(page).toContain('Payé jusqu’au');
    expect(page).toContain('Enregistrer un paiement');
    expect(page).toContain("paiement_manuel: { label: 'Paiement enregistré'");
  });

  it('sans paiement en ligne, le client demande le forfait à l’équipe au lieu de payer', () => {
    expect(menu).toContain('const paiementEnLigne = utilisation?.paiement_en_ligne === true;');
    expect(menu).toMatch(/if \(!paiementEnLigne\) \{\s*await demanderForfait\(planCode\);/);
    expect(menu).toContain('Demander ${offre.nom}');
  });
});
