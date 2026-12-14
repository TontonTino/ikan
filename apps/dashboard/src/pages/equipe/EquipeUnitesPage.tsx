import React, { useMemo, useState } from 'react';
import { equipeApi } from '../../services/api';
import { useAuthStore } from '../../stores/authStore';
import { rolesDe } from '../../components/layout/navigation';
import PageTitle from '../../components/ui/PageTitle';
import Card from '../../components/ui/Card';
import Alert from '../../components/ui/Alert';
import Button from '../../components/ui/Button';
import Drawer from '../../components/ui/Drawer';
import EmptyState from '../../components/ui/EmptyState';
import Skeleton from '../../components/ui/Skeleton';
import QrCodeSvg from '../../components/qr/QrCodeSvg';
import { useToast } from '../../components/ui/Toast';
import { userFacingError } from '../../utils/userFacingError';
import { LIBELLE_METIER, MentionAnonymat, useChargement } from './equipeUi';
import type { EquipeMetier, EquipeUniteLien } from './types';
import './equipe.css';

/*
 * Équipes et affiches : la première étape d'un lancement réel.
 * Le CX Manager crée ses équipes d'écoute (direction, zone de boutiques, plateau, région), indique leur effectif (pour le taux
 * de participation), les rattache aux agences qu'elles servent (pour le croisement avec les avis clients), puis imprime l'affiche
 * QR ou copie le lien pour le groupe WhatsApp.
 */

const METIERS: EquipeMetier[] = ['premiere_ligne', 'siege', 'technique'];
const VIDE = { nom: '', groupe: '', metier: 'premiere_ligne' as EquipeMetier, effectif: '', parent_id: '', agence_ids: [] as string[] };
type Formulaire = typeof VIDE;

function versFormulaire(u: EquipeUniteLien): Formulaire {
  return { nom: u.nom, groupe: u.groupe, metier: u.metier as EquipeMetier, effectif: String(u.effectif), parent_id: u.parent_id ?? '',
           agence_ids: u.agences.map((a) => a.id) };
}

const ID_FORMULAIRE = 'eq-form-equipe';

function FormulaireEquipe({ initial, parents, agences, enModification, onValider }: {
  initial: Formulaire;
  parents: EquipeUniteLien[];
  agences: { id: string; nom: string; ville: string | null }[];
  enModification: boolean;
  onValider: (f: Formulaire) => Promise<void>;
}) {
  const [f, setF] = useState<Formulaire>(initial);
  const basculerAgence = (id: string) =>
    setF({ ...f, agence_ids: f.agence_ids.includes(id) ? f.agence_ids.filter((a) => a !== id) : [...f.agence_ids, id] });
  const valider = async (e: React.FormEvent) => {
    e.preventDefault();
    await onValider(f);
  };
  return (
    <form id={ID_FORMULAIRE} className="eq-formulaire eq-formulaire--panneau" onSubmit={valider}>
      <label className="eq-champ">Nom de l'équipe
        <input required minLength={2} maxLength={150} placeholder="Ex. Boutiques Ouaga Sud" value={f.nom}
               onChange={(e) => setF({ ...f, nom: e.target.value })} />
      </label>
      <label className="eq-champ">Groupe
        <input required minLength={2} maxLength={60} placeholder="Ex. Boutiques, Siège, Technique" value={f.groupe}
               onChange={(e) => setF({ ...f, groupe: e.target.value })} list="eq-groupes" />
      </label>
      <label className="eq-champ">Métier (questions posées)
        <select value={f.metier} onChange={(e) => setF({ ...f, metier: e.target.value as EquipeMetier })}>
          {METIERS.map((m) => <option key={m} value={m}>{LIBELLE_METIER[m]}</option>)}
        </select>
      </label>
      <label className="eq-champ">Effectif (personnes dans l'équipe)
        <input required type="number" min={0} max={100000} inputMode="numeric" value={f.effectif}
               onChange={(e) => setF({ ...f, effectif: e.target.value })} />
      </label>
      {!enModification && (
        <label className="eq-champ eq-champ--large">Fait partie de (facultatif)
          <select value={f.parent_id} onChange={(e) => setF({ ...f, parent_id: e.target.value })}>
            <option value="">Aucune : équipe principale</option>
            {parents.map((p) => <option key={p.id} value={p.id}>{p.nom}</option>)}
          </select>
          <span className="eq-aide">Une sous-équipe (une boutique dans sa zone) compte toujours dans son équipe principale. Elle n'apparaît seule qu'à partir de 5 réponses.</span>
        </label>
      )}
      {agences.length > 0 && (
        <fieldset className="eq-champ eq-champ--large eq-agences">
          <legend>Agences servies par cette équipe (pour le croisement avec les avis clients)</legend>
          <div>
            {agences.map((a) => (
              <label key={a.id} className="eq-case">
                <input type="checkbox" checked={f.agence_ids.includes(a.id)} onChange={() => basculerAgence(a.id)} />
                {a.nom}{a.ville ? ` · ${a.ville}` : ''}
              </label>
            ))}
          </div>
        </fieldset>
      )}
    </form>
  );
}

/** Affiches rangées par groupe, dans l'ordre d'apparition (l'ordre choisi par le RH). */
function parGroupe(unites: EquipeUniteLien[]): [string, EquipeUniteLien[]][] {
  const groupes = new Map<string, EquipeUniteLien[]>();
  unites.forEach((u) => groupes.set(u.groupe, [...(groupes.get(u.groupe) ?? []), u]));
  return Array.from(groupes.entries());
}

export default function EquipeUnitesPage() {
  const toast = useToast();
  const { donnees, erreur, recharger } = useChargement(() => equipeApi.unites());
  const user = useAuthStore((s) => s.user);
  const estRh = user ? rolesDe(user).includes('rh') : false;
  // Agences à rattacher (croisement avec les avis clients) : liste minimale réservée au RH.
  const agences = useChargement<{ id: string; nom: string; ville: string | null }[]>(() => (estRh ? equipeApi.agences() : Promise.resolve({ data: [] })));
  // Panneau latéral : null = fermé, 'nouvelle' = création, sinon l'identifiant de l'équipe modifiée.
  const [panneau, setPanneau] = useState<string | null>(null);
  const [envoi, setEnvoi] = useState(false);
  const fermer = () => setPanneau(null);

  const parents = useMemo(() => (donnees ?? []).filter((u) => !u.parent_id), [donnees]);
  const groupes = useMemo(() => Array.from(new Set((donnees ?? []).map((u) => u.groupe))), [donnees]);
  const nomDe = (id: string | null) => (donnees ?? []).find((u) => u.id === id)?.nom;

  const versApi = (f: Formulaire) => ({
    nom: f.nom, groupe: f.groupe, metier: f.metier, effectif: Number(f.effectif), agence_ids: f.agence_ids,
  });
  const creer = async (f: Formulaire) => {
    setEnvoi(true);
    try {
      await equipeApi.creerUnite({ ...versApi(f), parent_id: f.parent_id || null });
      toast.success('Son affiche QR est prête.', 'Équipe créée');
      fermer();
      recharger();
    } catch (e) {
      toast.error(userFacingError(e, 'L’équipe n’a pas pu être créée.'));
    } finally {
      setEnvoi(false);
    }
  };
  const modifier = async (id: string, f: Formulaire) => {
    setEnvoi(true);
    try {
      await equipeApi.modifierUnite(id, versApi(f));
      toast.success('Équipe mise à jour.');
      fermer();
      recharger();
    } catch (e) {
      toast.error(userFacingError(e, 'L’équipe n’a pas pu être modifiée.'));
    } finally {
      setEnvoi(false);
    }
  };
  const renouveler = async (u: EquipeUniteLien) => {
    if (!window.confirm(`Créer un nouveau lien pour « ${u.nom} » ? L'ancienne affiche et l'ancien lien cesseront aussitôt de fonctionner. Les réponses déjà reçues restent comptées.`)) return;
    try {
      await equipeApi.nouveauCode(u.id);
      toast.success('Nouveau lien créé. Remplacez l’affiche et le lien WhatsApp.');
      recharger();
    } catch (e) {
      toast.error(userFacingError(e, 'Le lien n’a pas pu être renouvelé.'));
    }
  };
  const copier = async (lien: string) => {
    try {
      await navigator.clipboard.writeText(lien);
      toast.success('Lien copié : collez-le dans le groupe WhatsApp de l’équipe.');
    } catch {
      toast.error('Copie impossible : sélectionnez le lien à la main.');
    }
  };

  if (erreur) return <Alert tone="critical" title="Les équipes n'ont pas pu être chargées." action={<Button variant="secondary" onClick={recharger}>Réessayer</Button>} />;
  if (!donnees) return <Skeleton variant="rect" width="100%" height={480} />;
  const listeAgences = agences.donnees ?? [];
  const modifiee = panneau && panneau !== 'nouvelle' ? donnees.find((u) => u.id === panneau) : undefined;

  return (
    <div className="eq-page">
      <PageTitle title={estRh ? 'Équipes et affiches' : 'Affiches QR'}
                 description={estRh
                   ? "Créez vos équipes d'écoute, puis affichez leur QR dans l'espace du personnel ou postez leur lien dans le groupe WhatsApp de l'équipe."
                   : "Affichez le QR de votre équipe dans l'espace du personnel, ou postez son lien dans votre groupe WhatsApp. Les réponses restent anonymes."} />
      <datalist id="eq-groupes">{groupes.map((g) => <option key={g} value={g} />)}</datalist>

      {estRh && (
        <Drawer open={panneau !== null} onClose={fermer}
                title={modifiee ? `Modifier « ${modifiee.nom} »` : 'Nouvelle équipe'}
                subtitle="Une équipe = un QR. Gardez des équipes d'au moins 5 personnes : en dessous, leurs résultats ne s'affichent jamais seuls."
                footer={<><Button variant="secondary" onClick={fermer}>Annuler</Button>
                  <Button type="submit" form={ID_FORMULAIRE} disabled={envoi}>{modifiee ? 'Enregistrer' : 'Créer l’équipe'}</Button></>}>
          {panneau !== null && (
            <FormulaireEquipe key={panneau} initial={modifiee ? versFormulaire(modifiee) : VIDE} parents={parents} agences={listeAgences}
                              enModification={!!modifiee} onValider={(f) => (modifiee ? modifier(modifiee.id, f) : creer(f))} />
          )}
        </Drawer>
      )}

      <Card title={`Vos équipes (${donnees.length})`} subtitle="Imprimez l'affiche ou copiez le lien. Un lien diffusé hors de l'entreprise se remplace en un clic."
            actions={estRh ? <Button size="sm" onClick={() => setPanneau('nouvelle')}>Nouvelle équipe</Button> : undefined}>
        {donnees.length === 0 ? (
          <EmptyState compact title="Aucune équipe pour l'instant"
                      message={estRh ? 'Créez votre première équipe : son affiche QR apparaîtra ici.' : 'Les ressources humaines n’ont pas encore créé votre équipe.'}
                      action={estRh ? { label: 'Créer une équipe', onClick: () => setPanneau('nouvelle') } : undefined} />
        ) : (
          parGroupe(donnees).map(([groupe, liste]) => (
          <section key={groupe} className="eq-affiches__groupe">
          <h3 className="eq-groupe">{groupe} <span>({liste.length})</span></h3>
          <div className="eq-affiches">
            {liste.map((u) => (
              <div key={u.id} className="eq-affiche">
                <QrCodeSvg url={u.lien} taille={132} titre={`QR code du baromètre de ${u.nom}`} />
                <b>{u.nom}</b>
                <span className="eq-aide">
                  {[u.groupe, LIBELLE_METIER[u.metier as EquipeMetier] ?? u.metier].filter((x, i, t) => t.indexOf(x) === i).join(' · ')} · {u.effectif} pers.
                  {u.parent_id && <><br />Dans : {nomDe(u.parent_id)}</>}
                  {u.agences.length > 0 && <><br />{u.agences.length} agence{u.agences.length > 1 ? 's' : ''} rattachée{u.agences.length > 1 ? 's' : ''}</>}
                </span>
                <a className="eq-affiche__lien" href={u.lien} target="_blank" rel="noreferrer" title={u.lien}>{u.lien.replace(/^https?:\/\//, '')}</a>
                <div className="eq-affiche__actions">
                  <Button size="sm" variant="secondary" block onClick={() => copier(u.lien)}>Copier le lien</Button>
                  {estRh && <Button size="sm" variant="ghost" onClick={() => setPanneau(u.id)}>Modifier</Button>}
                  {estRh && <Button size="sm" variant="ghost" onClick={() => renouveler(u)}>Nouveau lien</Button>}
                </div>
              </div>
            ))}
          </div>
          </section>
          ))
        )}
        <MentionAnonymat seuil={5} />
      </Card>
    </div>
  );
}
