import React, { useMemo, useState } from 'react';
import Modal from '../ui/Modal';
import Button from '../ui/Button';
import { adminFacturationApi } from '../../services/api';
import { userFacingError } from '../../utils/userFacingError';
import type { Organisation } from '../../types';
import { MOYENS, aujourdhui, dateLisible, debutPropose, erreurPaiement, fcfa, finDePeriode } from './facturationManuelle';

/*
 * Facturation manuelle (pilote) : l'administrateur enregistre un paiement reçu hors ligne. Le forfait payé s'active tout de suite
 * et la période payée est prolongée ; IKAN AI rappelle l'échéance au client (J-15, J-3) et repasse au forfait Gratuit 7 jours après.
 */
const DUREES = [1, 3, 6, 12];

const etiquette: React.CSSProperties = {
  display: 'flex', flexDirection: 'column', gap: '6px', fontWeight: 'var(--weight-semibold)', fontSize: 'var(--text-sm)', color: 'var(--color-encre)',
};

export default function ModalePaiement({ org, forfaits, onClose, onSuccess }: {
  org: Organisation;
  forfaits: { id: string; code: string; nom: string }[];
  onClose: () => void;
  onSuccess: (message: string) => void;
}) {
  const payants = forfaits.filter((f) => f.code !== 'gratuit');
  const jour = aujourdhui();
  const debutInitial = debutPropose(org.forfait_paye_jusqu_au, jour);
  const planActuel = payants.find((f) => f.code === org.plan?.code);
  const [planId, setPlanId] = useState(planActuel?.id ?? '');
  const [montant, setMontant] = useState('');
  const [moyen, setMoyen] = useState('orange_money');
  const [reference, setReference] = useState('');
  const [debut, setDebut] = useState(debutInitial);
  const [fin, setFin] = useState(finDePeriode(debutInitial, 1));
  const [duree, setDuree] = useState<number | null>(1);
  const [note, setNote] = useState('');
  const [erreur, setErreur] = useState('');
  const [envoi, setEnvoi] = useState(false);

  const plan = payants.find((f) => f.id === planId);
  const resume = useMemo(() => {
    const n = Number(montant.replace(/\s/g, ''));
    if (!plan || !Number.isInteger(n) || n <= 0 || !debut || !fin || fin <= debut) return null;
    return `${fcfa(n)} pour le forfait ${plan.nom}, du ${dateLisible(debut)} au ${dateLisible(fin)}.`;
  }, [plan, montant, debut, fin]);

  const choisirDuree = (mois: number) => {
    setDuree(mois);
    if (debut) setFin(finDePeriode(debut, mois));
  };

  const soumettre = async () => {
    const local = erreurPaiement({ planId, montant, debut, fin });
    setErreur(local ?? '');
    if (local) return;
    setEnvoi(true);
    try {
      await adminFacturationApi.enregistrerPaiement(org.id, {
        plan_id: planId, montant_fcfa: Number(montant.replace(/\s/g, '')), moyen,
        reference: reference.trim() || undefined, periode_debut: debut, periode_fin: fin, note: note.trim() || undefined,
      });
      onSuccess(`Paiement enregistré pour « ${org.nom} » : forfait ${plan?.nom} jusqu’au ${dateLisible(fin)}.`);
    } catch (err) {
      setErreur(userFacingError(err, 'Impossible d’enregistrer le paiement. Réessayez.'));
      setEnvoi(false);
    }
  };

  return (
    <Modal
      open
      onClose={envoi ? () => undefined : onClose}
      dismissOnScrim={false}
      size="md"
      title="Enregistrer un paiement"
      subtitle={`${org.nom} — forfait actuel : ${org.plan?.nom || 'non renseigné'}${org.forfait_paye_jusqu_au ? `, payé jusqu’au ${dateLisible(org.forfait_paye_jusqu_au)}` : ''}`}
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={envoi}>Annuler</Button>
          <Button onClick={soumettre} loading={envoi}>Enregistrer le paiement</Button>
        </>
      }
    >
      <div className="paiement-grille">
        <label style={etiquette} className="paiement-grille__large">
          Forfait payé
          <select className="saas-input" style={{ minHeight: 44 }} value={planId} onChange={(e) => setPlanId(e.target.value)}>
            <option value="">— Choisir —</option>
            {payants.map((f) => <option key={f.id} value={f.id}>{f.nom}{f.code === org.plan?.code ? ' (forfait actuel)' : ''}</option>)}
          </select>
        </label>

        <label style={etiquette}>
          Montant reçu (FCFA)
          <input className="saas-input" style={{ minHeight: 44 }} inputMode="numeric" placeholder="ex : 150000" value={montant}
            onChange={(e) => setMontant(e.target.value.replace(/[^\d\s]/g, ''))} />
        </label>

        <label style={etiquette}>
          Moyen de paiement
          <select className="saas-input" style={{ minHeight: 44 }} value={moyen} onChange={(e) => setMoyen(e.target.value)}>
            {MOYENS.map((m) => <option key={m.valeur} value={m.valeur}>{m.libelle}</option>)}
          </select>
        </label>

        <label style={etiquette} className="paiement-grille__large">
          Référence de la transaction (facultatif)
          <input className="saas-input" style={{ minHeight: 44 }} maxLength={100} placeholder="ex : numéro de transaction Orange Money"
            value={reference} onChange={(e) => setReference(e.target.value)} />
        </label>

        <fieldset className="paiement-grille__large paiement-durees">
          <legend style={{ ...etiquette, marginBottom: '6px' }}>Durée payée</legend>
          {DUREES.map((m) => (
            <button key={m} type="button" className={`paiement-duree${duree === m ? ' paiement-duree--actif' : ''}`} aria-pressed={duree === m}
              onClick={() => choisirDuree(m)}>
              {m} mois
            </button>
          ))}
        </fieldset>

        <label style={etiquette}>
          Du
          <input type="date" className="saas-input" style={{ minHeight: 44 }} value={debut}
            onChange={(e) => { setDebut(e.target.value); if (duree && e.target.value) setFin(finDePeriode(e.target.value, duree)); }} />
        </label>
        <label style={etiquette}>
          Au (dernier jour couvert)
          <input type="date" className="saas-input" style={{ minHeight: 44 }} value={fin} onChange={(e) => { setFin(e.target.value); setDuree(null); }} />
        </label>

        <label style={etiquette} className="paiement-grille__large">
          Note interne (facultatif)
          <textarea className="saas-input" rows={2} maxLength={500} style={{ resize: 'vertical', fontFamily: 'inherit' }}
            placeholder="ex : facture n° 2027-004" value={note} onChange={(e) => setNote(e.target.value)} />
        </label>

        {resume && <p className="paiement-resume paiement-grille__large" aria-live="polite">{resume}</p>}
        {erreur && <div role="alert" className="t-critique t-sm t-semi paiement-grille__large">{erreur}</div>}
      </div>
    </Modal>
  );
}
