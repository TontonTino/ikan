import React, { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { equipeApi } from '../../services/api';
import { useAuthStore } from '../../stores/authStore';
import { rolesDe } from '../../components/layout/navigation';
import PageTitle from '../../components/ui/PageTitle';
import Card from '../../components/ui/Card';
import KpiCard from '../../components/ui/KpiCard';
import Alert from '../../components/ui/Alert';
import Button from '../../components/ui/Button';
import EmptyState from '../../components/ui/EmptyState';
import Skeleton from '../../components/ui/Skeleton';
import { AlertTriangleIcon, SmileIcon, ThumbsUpIcon, UsersIcon } from '../../components/common/Icons';
import { BarreMoral, CourbesSixMois, LegendeCourbes, LIBELLE_METIER, LIBELLE_METIER_COURT, MentionAnonymat, note, useChargement } from './equipeUi';
import type { EquipeUniteResultat, EquipeVueEnsemble } from './types';
import './equipe.css';

/** Évolution d'un mois sur l'autre, en dixièmes ; null si l'un des deux mois est masqué. */
function delta(serie: (number | null)[]): number | null {
  const [avant, maintenant] = serie.slice(-2);
  return avant == null || maintenant == null ? null : Math.round((maintenant - avant) * 10) / 10;
}

function Delta({ valeur }: { valeur: number | null }) {
  if (valeur == null) return <span className="eq-unite__delta">—</span>;
  if (Math.abs(valeur) < 0.05) return <span className="eq-unite__delta">stable</span>;
  const baisse = valeur < 0;
  return (
    <span className={`eq-unite__delta ${baisse ? 'eq-unite__delta--baisse' : 'eq-unite__delta--hausse'}`}>
      {baisse ? '▼' : '▲'} {note(Math.abs(valeur))}
    </span>
  );
}

function ListeUnites({ unites, choisie, onChoisir }: { unites: EquipeUniteResultat[]; choisie: string | null; onChoisir: (id: string) => void }) {
  let groupe = '';
  return (
    <div>
      {unites.map((u) => {
        const titre = u.groupe !== groupe ? <h3 className="eq-groupe">{u.groupe}</h3> : null;
        groupe = u.groupe;
        return (
          <React.Fragment key={u.id}>
            {titre}
            <button type="button" className="eq-unite" aria-pressed={choisie === u.id} onClick={() => onChoisir(u.id)} disabled={!u.visible}>
              <span>{u.nom}</span>
              <BarreMoral valeur={u.moral} />
              <span className="eq-unite__valeur">{u.visible ? note(u.moral) : 'Masqué'}</span>
              <Delta valeur={u.visible ? delta(u.serie) : null} />
            </button>
            {u.sous_unites.filter((s) => !s.visible).map((s) => (
              <p key={s.id} className="eq-masquee">{s.nom} : moins de réponses que le seuil, résultat compté dans l'unité.</p>
            ))}
            {!u.visible && <p className="eq-masquee">Moins de réponses que le seuil : résultat masqué.</p>}
          </React.Fragment>
        );
      })}
    </div>
  );
}

/** Lecture des couleurs : la couleur ne porte jamais seule le sens, la note est toujours écrite à côté. */
function LegendeTons() {
  return (
    <ul className="eq-tons" aria-label="Lecture des couleurs">
      <li><i className="eq-ton--bon" />3,8 et plus : bon</li>
      <li><i className="eq-ton--surveiller" />3,3 à 3,7 : à surveiller</li>
      <li><i className="eq-ton--critique" />sous 3,3 : critique</li>
    </ul>
  );
}

function Themes({ themes }: { themes: EquipeVueEnsemble['themes'] }) {
  const [metier, setMetier] = useState(themes.find((t) => t.metier === 'premiere_ligne')?.metier ?? themes[0]?.metier);
  const courant = themes.find((t) => t.metier === metier);
  if (!courant) return <EmptyState compact title="Pas encore assez de réponses par métier" />;
  return (
    <>
      <div className="eq-onglets eq-onglets--plein" role="group" aria-label="Métier">
        {themes.map((t) => (
          <button key={t.metier} type="button" aria-pressed={t.metier === metier} onClick={() => setMetier(t.metier)}
                  title={LIBELLE_METIER[t.metier]}>
            {LIBELLE_METIER_COURT[t.metier] ?? t.metier}
          </button>
        ))}
      </div>
      {courant.scores.map((s) => (
        <div key={s.theme} className="eq-theme">
          <span>{s.theme}</span>
          <BarreMoral valeur={s.score} />
          <b>{note(s.score)}</b>
        </div>
      ))}
      <p className="eq-anonymat">{LIBELLE_METIER[courant.metier] ?? courant.metier} : {courant.reponses} réponses ce mois-ci. Le score le plus bas est en haut.</p>
    </>
  );
}

export default function EquipeVueEnsemblePage() {
  const navigate = useNavigate();
  const user = useAuthStore((s) => s.user);
  const estRh = user ? rolesDe(user).includes('rh') : false;
  const { donnees: v, erreur, recharger } = useChargement(() => equipeApi.vueEnsemble());
  const [choisie, setChoisie] = useState<string | null>(null);
  const premiereAlerte = v?.alertes.find((a) => a.type === 'bas')?.unite_id ?? v?.alertes[0]?.unite_id ?? null;
  const uniteChoisie = useMemo(() => v?.unites.find((u) => u.id === (choisie ?? premiereAlerte)) ?? v?.unites.find((u) => u.visible),
    [v, choisie, premiereAlerte]);

  if (erreur) {
    return <Alert tone="critical" title="Les résultats des équipes n'ont pas pu être chargés." action={<Button variant="secondary" onClick={recharger}>Réessayer</Button>} />;
  }
  if (!v) return <Skeleton variant="rect" width="100%" height={480} />;
  const parChef = v.perimetre === 'unites';
  const titre = parChef ? 'Écoute de mon équipe' : 'Écoute des équipes';
  if (v.unites.length === 0) {
    return (
      <div className="eq-page">
        <PageTitle title={titre} description="Le baromètre anonyme de vos employés, mois par mois." />
        {estRh ? (
          <EmptyState title="Aucune équipe d'écoute pour l'instant"
                      message="Créez vos équipes (directions, zones de boutiques, plateaux, régions), puis affichez leur QR ou postez leur lien dans leur groupe WhatsApp. Les résultats apparaissent dès 5 réponses."
                      action={{ label: 'Créer mes équipes', onClick: () => navigate('/equipe/equipes') }} />
        ) : (
          <EmptyState title="Aucune équipe ne vous est encore confiée"
                      message="Les ressources humaines vous rattachent à votre équipe. Dès que c'est fait, ses résultats apparaissent ici à partir de 5 réponses." />
        )}
      </div>
    );
  }
  const aRegarder = [...v.alertes].sort((a, b) => (a.type === b.type ? 0 : a.type === 'bas' ? -1 : 1));
  const voir = (id: string) => {
    setChoisie(id);
    document.getElementById('eq-evolution')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };
  const d = v.moral != null && v.moral_mois_precedent != null ? Math.round((v.moral - v.moral_mois_precedent) * 10) / 10 : null;
  const series = uniteChoisie ? [
    { nom: uniteChoisie.nom, valeurs: uniteChoisie.serie, couleur: 'var(--color-accent)' },
    { nom: 'Toute l’organisation', valeurs: v.serie_organisation ?? v.serie, couleur: 'var(--dataviz-neutral)', pointille: true },
  ] : [];

  return (
    <div className="eq-page">
      <PageTitle
        title={titre}
        description={parChef
          ? `Baromètre anonyme de ${v.mois_courant}, ${v.effectif_total} personnes. Les commentaires restent lus par les ressources humaines.`
          : `Baromètre anonyme de ${v.mois_courant}, ${v.effectif_total} personnes. Le moral de chaque équipe, mois par mois.`}
      />

      {aRegarder.length > 0 && (
        <Card title="À regarder" subtitle="Le plus urgent en premier. Une alerte se lève dès 5 réponses, jamais sur une personne.">
          <ol className="eq-regarder">
            {aRegarder.map((a) => {
              const bas = a.type === 'bas';
              return (
                <li key={a.unite_id} className={`eq-regarder__ligne eq-regarder__ligne--${bas ? 'critique' : 'surveiller'}`}>
                  <span className="eq-regarder__niveau">{bas ? 'Priorité' : 'Préventif'}</span>
                  <div className="eq-regarder__texte">
                    <b>{a.unite}</b>
                    <span>{bas
                      ? `Moral sous 3 sur 5 (${note(a.valeurs[a.valeurs.length - 1])}). À traiter ce mois-ci.`
                      : `En baisse deux mois de suite (${a.valeurs.map(note).join(' → ')}). Agir avant que les clients ne le ressentent.`}</span>
                  </div>
                  <Button variant="secondary" size="sm" onClick={() => voir(a.unite_id)}>Voir l’évolution</Button>
                </li>
              );
            })}
          </ol>
        </Card>
      )}

      <div className="eq-kpis">
        <KpiCard icon={<UsersIcon />} label="Participation" value={v.participation != null ? `${v.participation} %` : '—'}
                 subtitle={v.reponses != null ? `${v.reponses} réponses sur ${v.effectif_total}` : 'Pas encore assez de réponses'} />
        <KpiCard icon={<SmileIcon />} label="Indice de moral" value={note(v.moral)}
                 subtitle={parChef ? 'Sur 5, vos équipes' : 'Sur 5, toutes équipes'} sparkline={v.serie.filter((x): x is number => x != null)}
                 trend={d == null ? undefined : { value: Math.abs(d) < 0.05 ? 'stable' : `${d > 0 ? '+' : '−'}${note(Math.abs(d))}`, isPositive: d >= 0, period: `vs ${v.mois_precedent}` }} />
        <KpiCard icon={<ThumbsUpIcon />} label="eNPS du trimestre" value={v.enps == null ? '—' : `${v.enps > 0 ? '+' : ''}${v.enps}`}
                 subtitle="Recommander l'entreprise comme employeur" hint="% de notes 9-10 moins % de notes 0-6, sur 3 mois." />
        <KpiCard icon={<AlertTriangleIcon />} label="Alertes" value={v.alertes.length} tone={v.alertes.length ? 'critical' : 'positive'}
                 subtitle={v.alertes.length ? 'Unités à traiter' : 'Aucune unité en alerte'} />
      </div>

      <div className="eq-grille">
        <Card title="Moral par unité" subtitle="Choisissez une unité pour voir son évolution sur six mois.">
          <LegendeTons />
          <ListeUnites unites={v.unites} choisie={uniteChoisie?.id ?? null} onChoisir={setChoisie} />
          <MentionAnonymat seuil={v.seuil} />
        </Card>
        <div className="eq-colonne">
          {uniteChoisie && (
            <div id="eq-evolution" className="eq-ancre">
            <Card title={uniteChoisie.nom} subtitle={`${note(uniteChoisie.moral)} sur 5 ce mois-ci, comparé à toute l’organisation.`}>
              <CourbesSixMois mois={v.mois} series={series} />
              <LegendeCourbes series={series} />
            </Card>
            </div>
          )}
          <Card title="Ce qui pèse le plus" subtitle="Score moyen sur 5 de chaque question, par métier.">
            <Themes themes={v.themes} />
          </Card>
        </div>
      </div>
    </div>
  );
}
