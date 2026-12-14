import React, { useEffect, useState } from 'react';
import { useAuthStore } from '../../stores/authStore';
import { rolesDe } from '../../components/layout/navigation';
import { equipeApi } from '../../services/api';
import PageTitle from '../../components/ui/PageTitle';
import Card from '../../components/ui/Card';
import Badge from '../../components/ui/Badge';
import Alert from '../../components/ui/Alert';
import Button from '../../components/ui/Button';
import Drawer from '../../components/ui/Drawer';
import EmptyState from '../../components/ui/EmptyState';
import Skeleton from '../../components/ui/Skeleton';
import { useToast } from '../../components/ui/Toast';
import { userFacingError } from '../../utils/userFacingError';
import { useChargement } from './equipeUi';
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
      <div className="eq-idees">
        {courant.idees.map((i, k) => (
          <div key={k} className="eq-idee">
            {i.texte}
            <div className="eq-idee__meta">{i.unite} · semaine du {dateCourte(i.semaine)}</div>
          </div>
        ))}
      </div>
    </>
  );
}

interface Panneau { ouvert: boolean; fermer: () => void }

function Actions({ parChef, ouvert, fermer }: { parChef: boolean } & Panneau) {
  const toast = useToast();
  const { donnees, erreur, recharger } = useChargement(() => equipeApi.actions());
  // Équipes proposées dans le formulaire : pour un chef, les siennes (obligatoire) ; pour le RH, facultatif.
  const unites = useChargement(() => equipeApi.unites());
  const principales = (unites.donnees ?? []).filter((u) => !u.parent_id);
  const [form, setForm] = useState({ titre: '', origine: '', responsable: '', echeance: '', unite_id: '' });
  const seuleUnite = parChef && principales.length === 1 ? principales[0].id : '';
  useEffect(() => {
    if (seuleUnite) setForm((f) => (f.unite_id ? f : { ...f, unite_id: seuleUnite }));
  }, [seuleUnite]);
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
      await equipeApi.ajouterAction({ ...form, echeance: form.echeance || null, unite_id: form.unite_id || null });
      setForm({ titre: '', origine: '', responsable: '', echeance: '', unite_id: seuleUnite });
      recharger();
      fermer();
      toast.success('Elle apparaît dans le plan d’action.', 'Action ajoutée');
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
      {donnees.length === 0 && (
        <EmptyState compact title="Aucune action pour l'instant"
                    message="Partez d'un résultat du baromètre : une équipe en baisse, une question mal notée." />
      )}
      {donnees.map((a) => (
        <div key={a.id} className="eq-action">
          <div>
            <h3>{a.titre}</h3>
            <p>{a.origine}</p>
            <p className="eq-action__meta">{a.unite ? `${a.unite} · ` : ''}Pilote : {a.responsable} · {a.echeance ? `avant le ${dateCourte(a.echeance)}` : 'sans échéance'}</p>
          </div>
          <label className="eq-statut">
            <span className="ui-sr-only">Statut de « {a.titre} »</span>
            <select value={a.statut} data-statut={a.statut} onChange={(e) => changerStatut(a, e.target.value as EquipeStatutAction)}>
              {STATUTS.map((s) => <option key={s.cle} value={s.cle}>{s.libelle}</option>)}
            </select>
          </label>
        </div>
      ))}
      <Drawer open={ouvert} onClose={fermer} title="Nouvelle action"
              subtitle="Une action part toujours d'un résultat du baromètre."
              footer={<><Button variant="secondary" onClick={fermer}>Annuler</Button><Button type="submit" form="eq-form-action" disabled={envoi}>Ajouter l'action</Button></>}>
      <form id="eq-form-action" className="eq-formulaire eq-formulaire--panneau" onSubmit={creer}>
        <label className="eq-champ eq-champ--large">Action
          <input id="eq-action-titre" required minLength={3} maxLength={200} value={form.titre} onChange={(e) => setForm({ ...form, titre: e.target.value })} />
        </label>
        <label className="eq-champ eq-champ--large">Résultat qui la motive
          <input id="eq-action-origine" required minLength={3} maxLength={300} placeholder="Ex. Boutiques Ouaga Sud : moral 3,1" value={form.origine}
                 onChange={(e) => setForm({ ...form, origine: e.target.value })} />
        </label>
        <label className="eq-champ eq-champ--large">Responsable (fonction, jamais un nom)
          <input id="eq-action-responsable" required minLength={2} maxLength={120} value={form.responsable} onChange={(e) => setForm({ ...form, responsable: e.target.value })} />
        </label>
        <label className="eq-champ">{parChef ? 'Équipe' : 'Équipe concernée (facultatif)'}
          <select id="eq-action-unite" required={parChef} value={form.unite_id} onChange={(e) => setForm({ ...form, unite_id: e.target.value })}>
            {!parChef && <option value="">Toute l'organisation</option>}
            {parChef && principales.length !== 1 && <option value="">Choisir…</option>}
            {principales.map((u) => <option key={u.id} value={u.id}>{u.nom}</option>)}
          </select>
        </label>
        <label className="eq-champ">Échéance
          <input id="eq-action-echeance" type="date" value={form.echeance} onChange={(e) => setForm({ ...form, echeance: e.target.value })} />
        </label>
      </form>
      </Drawer>
    </>
  );
}

function Retours({ ouvert, fermer }: Panneau) {
  const toast = useToast();
  const { donnees, erreur, recharger } = useChargement(() => equipeApi.retours());
  const [form, setForm] = useState({ vous_avez_dit: '', nous_faisons: '', etat: 'En cours' });
  const publier = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await equipeApi.publierRetour(form);
      setForm({ vous_avez_dit: '', nous_faisons: '', etat: 'En cours' });
      recharger();
      fermer();
      toast.success('Les employés le voient sur le lien de leur affiche.', 'Retour publié');
    } catch (err) {
      toast.error(userFacingError(err, 'Le retour n’a pas pu être publié.'));
    }
  };
  if (erreur) return <Alert tone="critical" title="Les retours n'ont pas pu être chargés." />;
  if (!donnees) return <Skeleton variant="rect" width="100%" height={160} />;
  return (
    <>
      {donnees.length === 0 && (
        <EmptyState compact title="Aucun retour publié"
                    message="Un retour par mois suffit : ce que les équipes ont dit, ce que vous faites. Ils le voient sur le lien de leur affiche." />
      )}
      <div className="eq-retours">
        {donnees.map((r: EquipeRetour) => (
          <article key={r.id} className="eq-retour">
            <div><span className="eq-retour__cle">Vous avez dit</span><p>{r.vous_avez_dit}</p></div>
            <div><span className="eq-retour__cle">Nous faisons</span><p>{r.nous_faisons}</p></div>
            <Badge variant="success" label={r.etat} />
          </article>
        ))}
      </div>
      <Drawer open={ouvert} onClose={fermer} title="Publier un retour"
              subtitle="Visible par les employés sur le lien du questionnaire de chaque équipe."
              footer={<><Button variant="secondary" onClick={fermer}>Annuler</Button><Button type="submit" form="eq-form-retour">Publier aux employés</Button></>}>
      <form id="eq-form-retour" className="eq-formulaire eq-formulaire--panneau" onSubmit={publier}>
        <label className="eq-champ eq-champ--large">Vous avez dit
          <textarea rows={3} id="eq-retour-dit" required minLength={3} maxLength={300} value={form.vous_avez_dit} onChange={(e) => setForm({ ...form, vous_avez_dit: e.target.value })} />
        </label>
        <label className="eq-champ eq-champ--large">Nous faisons
          <textarea rows={3} id="eq-retour-faisons" required minLength={3} maxLength={300} value={form.nous_faisons} onChange={(e) => setForm({ ...form, nous_faisons: e.target.value })} />
        </label>
        <label className="eq-champ eq-champ--large">Où en est-on
          <input id="eq-retour-etat" required minLength={2} maxLength={80} value={form.etat} onChange={(e) => setForm({ ...form, etat: e.target.value })} />
        </label>
      </form>
      </Drawer>
    </>
  );
}

export default function EquipeEcoutePage() {
  const user = useAuthStore((s) => s.user);
  const [panneau, setPanneau] = useState<'action' | 'retour' | null>(null);
  const fermer = () => setPanneau(null);
  const boutonAction = <Button size="sm" onClick={() => setPanneau('action')}>Nouvelle action</Button>;
  const estRh = user ? rolesDe(user).includes('rh') : false;
  if (!estRh) {
    // Chef d'unité : le plan d'action de ses équipes. Les idées et les commentaires bruts restent aux ressources humaines.
    return (
      <div className="eq-page">
        <PageTitle title="Plan d’action" description="Les actions de vos équipes, chacune rattachée au résultat qui la motive." />
        <Card title="Plan d'action" subtitle="Ajoutez une action, suivez son avancement. Les ressources humaines voient tout le plan." actions={boutonAction}>
          <Actions parChef ouvert={panneau === 'action'} fermer={fermer} />
        </Card>
      </div>
    );
  }
  return (
    <div className="eq-page">
      <PageTitle title="Idées et actions"
                 description="Ce que les équipes proposent, ce que vous en faites, et ce que vous leur répondez. Chaque mois, l'écoute se termine par un retour visible." />
      <div className="eq-grille">
        <Card title="Boîte à idées" subtitle="Toujours ouverte. Noms et numéros masqués automatiquement, semaine seulement.">
          <Idees />
        </Card>
        <Card title="Plan d'action" subtitle="Chaque action part d'un résultat du baromètre." actions={boutonAction}>
          <Actions parChef={false} ouvert={panneau === 'action'} fermer={fermer} />
        </Card>
      </div>
      <Card title="Retour aux employés" subtitle="« Vous avez dit, nous faisons » : affiché sur le lien du questionnaire de chaque équipe."
            actions={<Button size="sm" variant="secondary" onClick={() => setPanneau('retour')}>Publier un retour</Button>}>
        <Retours ouvert={panneau === 'retour'} fermer={fermer} />
      </Card>
    </div>
  );
}
