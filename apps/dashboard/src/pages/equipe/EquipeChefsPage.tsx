import React, { useState } from 'react';
import { equipeApi } from '../../services/api';
import PageTitle from '../../components/ui/PageTitle';
import Card from '../../components/ui/Card';
import Alert from '../../components/ui/Alert';
import Button from '../../components/ui/Button';
import Drawer from '../../components/ui/Drawer';
import Badge from '../../components/ui/Badge';
import EmptyState from '../../components/ui/EmptyState';
import Skeleton from '../../components/ui/Skeleton';
import { useToast } from '../../components/ui/Toast';
import { userFacingError } from '../../utils/userFacingError';
import { useChargement } from './equipeUi';
import type { EquipeChef, EquipeUniteLien } from './types';
import './equipe.css';

/*
 * Chefs d'unité (page du RH). Un chef d'unité voit le moral et les thèmes de SES équipes (à partir de 5 réponses), propose des
 * actions et diffuse ses affiches ; il ne lit ni les idées ni les commentaires bruts, réservés aux ressources humaines.
 * Deux façons d'en nommer un : créer un compte dédié, ou donner ce rôle en plus à un responsable d'agence (un compte, deux menus).
 */

function ChoixUnites({ unites, choisies, onChange }: { unites: EquipeUniteLien[]; choisies: string[]; onChange: (ids: string[]) => void }) {
  const basculer = (id: string) => onChange(choisies.includes(id) ? choisies.filter((x) => x !== id) : [...choisies, id]);
  if (unites.length === 0) return <p className="eq-aide">Créez d'abord vos équipes dans « Équipes et affiches ».</p>;
  return (
    <fieldset className="eq-champ eq-champ--large eq-agences">
      <legend>Équipes dirigées (leurs sous-équipes suivent)</legend>
      <div>
        {unites.map((u) => (
          <label key={u.id} className="eq-case">
            <input type="checkbox" checked={choisies.includes(u.id)} onChange={() => basculer(u.id)} />
            {u.nom}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export default function EquipeChefsPage() {
  const toast = useToast();
  const chefs = useChargement(() => equipeApi.chefs());
  const candidats = useChargement(() => equipeApi.candidatsChefs());
  const unites = useChargement(() => equipeApi.unites());
  const principales = (unites.donnees ?? []).filter((u) => !u.parent_id);

  const [mode, setMode] = useState<'cumul' | 'compte'>('cumul');
  const [compte, setCompte] = useState({ prenom: '', nom: '', email: '', password: '' });
  const [candidat, setCandidat] = useState('');
  const [choisies, setChoisies] = useState<string[]>([]);
  const [envoi, setEnvoi] = useState(false);
  const [edition, setEdition] = useState<{ id: string; unites: string[] } | null>(null);
  const [nomination, setNomination] = useState(false);

  const recharger = () => { chefs.recharger(); candidats.recharger(); };

  const nommer = async (e: React.FormEvent) => {
    e.preventDefault();
    if (choisies.length === 0) { toast.error('Choisissez au moins une équipe.'); return; }
    setEnvoi(true);
    try {
      if (mode === 'cumul') {
        await equipeApi.ajouterCumul({ utilisateur_id: candidat, unite_ids: choisies });
      } else {
        await equipeApi.creerChef({ ...compte, unite_ids: choisies });
      }
      toast.success('Chef d’unité nommé. Il voit ses équipes dès sa prochaine connexion.');
      setCompte({ prenom: '', nom: '', email: '', password: '' });
      setCandidat('');
      setChoisies([]);
      setNomination(false);
      recharger();
    } catch (err) {
      toast.error(userFacingError(err, 'Le chef d’unité n’a pas pu être nommé.'));
    } finally {
      setEnvoi(false);
    }
  };

  const enregistrer = async () => {
    if (!edition) return;
    if (edition.unites.length === 0) { toast.error('Choisissez au moins une équipe.'); return; }
    try {
      await equipeApi.modifierChef(edition.id, edition.unites);
      toast.success('Équipes mises à jour.');
      setEdition(null);
      recharger();
    } catch (err) {
      toast.error(userFacingError(err, 'Les équipes n’ont pas pu être modifiées.'));
    }
  };

  const retirer = async (c: EquipeChef) => {
    const consequence = c.cumul
      ? `${c.prenom} ${c.nom} gardera son accès de responsable d'agence, sans la section « Mon équipe ».`
      : `Le compte de ${c.prenom} ${c.nom} sera suspendu.`;
    if (!window.confirm(`Retirer le rôle de chef d'unité ? ${consequence}`)) return;
    try {
      await equipeApi.retirerChef(c.id);
      toast.success('Rôle de chef d’unité retiré.');
      recharger();
    } catch (err) {
      toast.error(userFacingError(err, 'Le rôle n’a pas pu être retiré.'));
    }
  };

  if (chefs.erreur) return <Alert tone="critical" title="Les chefs d'unité n'ont pas pu être chargés." action={<Button variant="secondary" onClick={recharger}>Réessayer</Button>} />;
  if (!chefs.donnees) return <Skeleton variant="rect" width="100%" height={420} />;
  const listeCandidats = candidats.donnees ?? [];
  const editeChef = edition ? chefs.donnees.find((c) => c.id === edition.id) : undefined;

  return (
    <div className="eq-page">
      <PageTitle title="Chefs d’unité"
                 description="Chaque chef voit le moral et les thèmes de ses équipes, à partir de 5 réponses, et propose des actions. Les idées et les commentaires restent lus par les ressources humaines." />

      <Drawer open={nomination} onClose={() => setNomination(false)} title="Nommer un chef d’unité"
              subtitle="Il verra le moral et les thèmes de ses seules équipes, à partir de 5 réponses."
              footer={<><Button variant="secondary" onClick={() => setNomination(false)}>Annuler</Button>
                <Button type="submit" form="eq-form-chef" disabled={envoi}>Nommer</Button></>}>
        <div className="eq-onglets eq-onglets--plein" role="group" aria-label="Façon de nommer">
          <button type="button" aria-pressed={mode === 'cumul'} onClick={() => setMode('cumul')}>Un responsable d’agence</button>
          <button type="button" aria-pressed={mode === 'compte'} onClick={() => setMode('compte')}>Un nouveau compte</button>
        </div>
        <p className="eq-aide eq-aide--intro">
          {mode === 'cumul'
            ? "Le responsable garde son agence et ajoute « Mon équipe » à son menu : un seul compte pour les deux."
            : "Pour un chef qui n'a pas de compte (chef de plateau, responsable de service au siège). Il ne verra aucune donnée client."}
        </p>
        <form id="eq-form-chef" className="eq-formulaire eq-formulaire--panneau" onSubmit={nommer}>
          {mode === 'cumul' ? (
            <label className="eq-champ eq-champ--large">Responsable d’agence
              <select required value={candidat} onChange={(e) => setCandidat(e.target.value)}>
                <option value="">{listeCandidats.length ? 'Choisir…' : 'Aucun responsable disponible'}</option>
                {listeCandidats.map((c) => <option key={c.id} value={c.id}>{c.prenom} {c.nom}{c.agence ? ` · ${c.agence}` : ''}</option>)}
              </select>
            </label>
          ) : (
            <>
              <label className="eq-champ eq-champ--large">Prénom
                <input required maxLength={150} autoComplete="off" value={compte.prenom} onChange={(e) => setCompte({ ...compte, prenom: e.target.value })} />
              </label>
              <label className="eq-champ eq-champ--large">Nom
                <input required maxLength={150} autoComplete="off" value={compte.nom} onChange={(e) => setCompte({ ...compte, nom: e.target.value })} />
              </label>
              <label className="eq-champ eq-champ--large">Adresse e-mail
                <input required type="email" autoComplete="off" value={compte.email} onChange={(e) => setCompte({ ...compte, email: e.target.value })} />
              </label>
              <label className="eq-champ eq-champ--large">Mot de passe provisoire
                <input required type="password" autoComplete="new-password" value={compte.password} onChange={(e) => setCompte({ ...compte, password: e.target.value })} />
                <span className="eq-champ__aide">Le chef d’unité en choisira un nouveau à sa première connexion.</span>
              </label>
            </>
          )}
          <ChoixUnites unites={principales} choisies={choisies} onChange={setChoisies} />
        </form>
      </Drawer>

      <Drawer open={edition !== null} onClose={() => setEdition(null)} title="Changer ses équipes"
              subtitle={editeChef ? `${editeChef.prenom} ${editeChef.nom}` : undefined}
              footer={<><Button variant="secondary" onClick={() => setEdition(null)}>Annuler</Button><Button onClick={enregistrer}>Enregistrer</Button></>}>
        {edition && <ChoixUnites unites={principales} choisies={edition.unites} onChange={(ids) => setEdition({ id: edition.id, unites: ids })} />}
      </Drawer>

      <Card title={`Chefs d’unité (${chefs.donnees.length})`} actions={<Button size="sm" onClick={() => setNomination(true)}>Nommer un chef</Button>}>
        {chefs.donnees.length === 0 ? (
          <EmptyState compact title="Aucun chef d'unité pour l'instant" message="Nommez-en un : il verra les résultats de ses seules équipes."
                      action={{ label: 'Nommer un chef', onClick: () => setNomination(true) }} />
        ) : (
          <div className="eq-chefs">
            {chefs.donnees.map((c) => (
              <article key={c.id} className="eq-chef">
                <header>
                  <div>
                    <h3>{c.prenom} {c.nom}</h3>
                    <p className="eq-aide">{c.email}{c.agence ? ` · responsable de ${c.agence}` : ''}</p>
                  </div>
                  <Badge size="sm" label={c.cumul ? 'Agence + équipe' : 'Équipe seule'} variant={c.cumul ? 'brand' : 'neutral'} />
                </header>
                <div className="eq-chef__ligne">
                <p className="eq-chef__unites">{c.unites.map((u) => u.nom).join(' · ') || 'Aucune équipe'}</p>
                <div className="eq-chef__actions">
                  <Button size="sm" variant="ghost" onClick={() => setEdition({ id: c.id, unites: c.unites.map((u) => u.id) })}>Changer ses équipes</Button>
                  <Button size="sm" variant="ghost" onClick={() => retirer(c)}>Retirer le rôle</Button>
                </div>
                </div>
              </article>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}
