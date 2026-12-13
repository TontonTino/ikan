import React, { useState } from 'react';
import { equipeApi } from '../../services/api';
import PageTitle from '../../components/ui/PageTitle';
import Card from '../../components/ui/Card';
import Alert from '../../components/ui/Alert';
import Button from '../../components/ui/Button';
import EmptyState from '../../components/ui/EmptyState';
import Skeleton from '../../components/ui/Skeleton';
import QrCodeSvg from '../../components/qr/QrCodeSvg';
import { useToast } from '../../components/ui/Toast';
import { userFacingError } from '../../utils/userFacingError';
import { MentionAnonymat, useChargement } from './equipeUi';
import type { EquipeAction, EquipeRetour, EquipeStatutAction } from './types';
import './equipe.css';

const STATUTS: { cle: EquipeStatutAction; libelle: string }[] = [
  { cle: 'a_faire', libelle: 'À faire' },
  { cle: 'en_cours', libelle: 'En cours' },
  { cle: 'fait', libelle: 'Fait' },
];

function dateCourte(iso: string | null): string {
  if (!iso) return 'sans échéance';
  const [a, m, j] = iso.split('-').map(Number);
  return new Date(a, m - 1, j).toLocaleDateString('fr-FR', { day: 'numeric', month: 'short', year: 'numeric' });
}

function Idees() {
  const { donnees, erreur } = useChargement(() => equipeApi.idees());
  const [theme, setTheme] = useState<string | null>(null);
  if (erreur) return <Alert tone="critical" title="La boîte à idées n'a pas pu être chargée." />;
  if (!donnees) return <Skeleton variant="rect" width="100%" height={240} />;
  if (donnees.length === 0) return <EmptyState compact title="Aucune idée pour l'instant" message="Les idées déposées depuis les affiches QR apparaîtront ici." />;
  const courant = donnees.find((t) => t.theme === theme) ?? donnees[0];
  return (
    <>
      <div className="eq-onglets" role="group" aria-label="Thème">
        {donnees.map((t) => (
          <button key={t.theme} type="button" aria-pressed={t.theme === courant.theme} onClick={() => setTheme(t.theme)}>
            {t.theme} ({t.nombre})
          </button>
        ))}
      </div>
      {courant.idees.map((i, k) => (
        <div key={k} className="eq-idee">
          {i.texte}
          <div className="eq-idee__meta">{i.unite} · semaine du {dateCourte(i.semaine)}</div>
        </div>
      ))}
    </>
  );
}

function Actions() {
  const toast = useToast();
  const { donnees, erreur, recharger } = useChargement(() => equipeApi.actions());
  const [form, setForm] = useState({ titre: '', origine: '', responsable: '', echeance: '' });
  const [envoi, setEnvoi] = useState(false);

  const changerStatut = async (a: EquipeAction, statut: EquipeStatutAction) => {
    try {
      await equipeApi.modifierAction(a.id, { statut });
      recharger();
    } catch (e) {
      toast.error(userFacingError(e, 'Le statut n’a pas pu être modifié.'));
    }
  };
  const creer = async (e: React.FormEvent) => {
    e.preventDefault();
    setEnvoi(true);
    try {
      await equipeApi.ajouterAction({ ...form, echeance: form.echeance || null });
      setForm({ titre: '', origine: '', responsable: '', echeance: '' });
      recharger();
    } catch (err) {
      toast.error(userFacingError(err, 'L’action n’a pas pu être créée.'));
    } finally {
      setEnvoi(false);
    }
  };

  if (erreur) return <Alert tone="critical" title="Le plan d'action n'a pas pu être chargé." />;
  if (!donnees) return <Skeleton variant="rect" width="100%" height={240} />;
  return (
    <>
      {donnees.length === 0 && <EmptyState compact title="Aucune action pour l'instant" />}
      {donnees.map((a) => (
        <div key={a.id} className="eq-action">
          <div>
            <h3>{a.titre}</h3>
            <p>Origine : {a.origine}</p>
            <p>{a.responsable} · {dateCourte(a.echeance)}</p>
          </div>
          <label>
            <span className="ui-sr-only">Statut de « {a.titre} »</span>
            <select value={a.statut} onChange={(e) => changerStatut(a, e.target.value as EquipeStatutAction)}>
              {STATUTS.map((s) => <option key={s.cle} value={s.cle}>{s.libelle}</option>)}
            </select>
          </label>
        </div>
      ))}
      <form className="eq-formulaire" onSubmit={creer}>
        <label className="eq-champ eq-champ--large">Nouvelle action
          <input id="eq-action-titre" required minLength={3} maxLength={200} value={form.titre} onChange={(e) => setForm({ ...form, titre: e.target.value })} />
        </label>
        <label className="eq-champ eq-champ--large">Résultat qui la motive
          <input id="eq-action-origine" required minLength={3} maxLength={300} placeholder="Ex. Boutiques Ouaga Sud : moral 3,1" value={form.origine}
                 onChange={(e) => setForm({ ...form, origine: e.target.value })} />
        </label>
        <label className="eq-champ">Responsable (fonction)
          <input id="eq-action-responsable" required minLength={2} maxLength={120} value={form.responsable} onChange={(e) => setForm({ ...form, responsable: e.target.value })} />
        </label>
        <label className="eq-champ">Échéance
          <input id="eq-action-echeance" type="date" value={form.echeance} onChange={(e) => setForm({ ...form, echeance: e.target.value })} />
        </label>
        <div className="eq-formulaire__actions"><Button type="submit" disabled={envoi}>Ajouter l'action</Button></div>
      </form>
    </>
  );
}

function Retours() {
  const toast = useToast();
  const { donnees, erreur, recharger } = useChargement(() => equipeApi.retours());
  const [form, setForm] = useState({ vous_avez_dit: '', nous_faisons: '', etat: 'En cours' });
  const publier = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await equipeApi.publierRetour(form);
      setForm({ vous_avez_dit: '', nous_faisons: '', etat: 'En cours' });
      recharger();
      toast.success('Les employés le voient sur le lien de leur affiche.', 'Retour publié');
    } catch (err) {
      toast.error(userFacingError(err, 'Le retour n’a pas pu être publié.'));
    }
  };
  if (erreur) return <Alert tone="critical" title="Les retours n'ont pas pu être chargés." />;
  if (!donnees) return <Skeleton variant="rect" width="100%" height={160} />;
  return (
    <>
      {donnees.map((r: EquipeRetour) => (
        <div key={r.id} className="eq-retour">
          <b>Vous avez dit :</b> {r.vous_avez_dit}<br />
          <b>Nous faisons :</b> {r.nous_faisons}<br />
          <span className="eq-retour__etat">{r.etat}</span>
        </div>
      ))}
      <form className="eq-formulaire" onSubmit={publier}>
        <label className="eq-champ eq-champ--large">Vous avez dit
          <input id="eq-retour-dit" required minLength={3} maxLength={300} value={form.vous_avez_dit} onChange={(e) => setForm({ ...form, vous_avez_dit: e.target.value })} />
        </label>
        <label className="eq-champ eq-champ--large">Nous faisons
          <input id="eq-retour-faisons" required minLength={3} maxLength={300} value={form.nous_faisons} onChange={(e) => setForm({ ...form, nous_faisons: e.target.value })} />
        </label>
        <label className="eq-champ">Où en est-on
          <input id="eq-retour-etat" required minLength={2} maxLength={80} value={form.etat} onChange={(e) => setForm({ ...form, etat: e.target.value })} />
        </label>
        <div className="eq-formulaire__actions"><Button type="submit">Publier aux employés</Button></div>
      </form>
    </>
  );
}

function Affiches() {
  const { donnees, erreur } = useChargement(() => equipeApi.unites());
  if (erreur) return <Alert tone="critical" title="Les affiches n'ont pas pu être chargées." />;
  if (!donnees) return <Skeleton variant="rect" width="100%" height={200} />;
  return (
    <div className="eq-affiches">
      {donnees.map((u) => (
        <div key={u.id} className="eq-affiche">
          <QrCodeSvg url={u.lien} taille={132} titre={`QR code du baromètre de ${u.nom}`} />
          <b>{u.nom}</b>
          <a href={u.lien} target="_blank" rel="noreferrer">{u.lien}</a>
        </div>
      ))}
    </div>
  );
}

export default function EquipeEcoutePage() {
  return (
    <div className="eq-page">
      <PageTitle title="Idées, actions et retours"
                 description="Ce que les équipes proposent, ce que vous en faites, et ce que vous leur répondez. Chaque mois, l'écoute se termine par un retour visible." />
      <div className="eq-grille">
        <Card title="Boîte à idées" subtitle="Toujours ouverte. Noms et numéros masqués automatiquement, semaine seulement.">
          <Idees />
        </Card>
        <Card title="Plan d'action" subtitle="Chaque action part d'un résultat du baromètre.">
          <Actions />
        </Card>
      </div>
      <Card title="Retour aux employés" subtitle="« Vous avez dit, nous faisons » : affiché sur le lien du questionnaire de chaque équipe.">
        <Retours />
      </Card>
      <Card title="Affiches QR des équipes" subtitle="Une affiche par équipe, dans l'espace du personnel. Le lien peut aussi être posté dans le groupe WhatsApp de l'équipe.">
        <Affiches />
        <MentionAnonymat seuil={5} />
      </Card>
    </div>
  );
}
