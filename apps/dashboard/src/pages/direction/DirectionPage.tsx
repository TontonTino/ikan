import React from 'react';
import { useNavigate } from 'react-router-dom';
import { directionApi } from '../../services/api';
import { useYamStore } from '../../stores/yamStore';
import PageTitle from '../../components/ui/PageTitle';
import Card from '../../components/ui/Card';
import KpiCard from '../../components/ui/KpiCard';
import Alert from '../../components/ui/Alert';
import Button from '../../components/ui/Button';
import Badge from '../../components/ui/Badge';
import EmptyState from '../../components/ui/EmptyState';
import Skeleton from '../../components/ui/Skeleton';
import { MessageSquareIcon, SmileIcon } from '../../components/common/Icons';
import { CourbesSixMois, LegendeCourbes, MentionAnonymat, note, useChargement } from '../equipe/equipeUi';
import type { Quadrant, TableauDirection } from './types';
import '../equipe/equipe.css';
import './direction.css';

/*
 * Tableau de direction — une page, cinq questions, du plus général au plus précis :
 *   la synthèse du mois → 1. ça va ? → 2. où ça va mal ? → 3. pourquoi ? → 4. agit-on ? → 5. peut-on s'y fier ?
 * Uniquement des chiffres agrégés : ni avis, ni commentaire, ni idée.
 */

const LIBELLE_QUADRANT: Record<Quadrant, string> = {
  priorite: 'Priorité absolue',
  a_surveiller: 'À surveiller',
  outils_ou_offre: 'Outils ou offre en cause',
  a_valoriser: 'À valoriser',
};
const AIDE_QUADRANT: Record<Quadrant, string> = {
  priorite: 'Équipe fatiguée, clients mécontents',
  a_surveiller: 'Moral en baisse, clients encore satisfaits',
  outils_ou_offre: 'Équipe en forme, clients mécontents',
  a_valoriser: 'Équipe en forme, clients satisfaits',
};
const TON_QUADRANT: Record<Quadrant, 'critical' | 'warning' | 'info' | 'success'> = {
  priorite: 'critical', a_surveiller: 'warning', outils_ou_offre: 'info', a_valoriser: 'success',
};
// Même disposition que la carte « Clients et équipes » : moral en hauteur, satisfaction en largeur.
const ORDRE_QUADRANTS: Quadrant[] = ['outils_ou_offre', 'a_valoriser', 'priorite', 'a_surveiller'];

function tendance(v: number | null, avant: number | null) {
  if (v == null || avant == null) return undefined;
  const d = Math.round((v - avant) * 10) / 10;
  return { value: Math.abs(d) < 0.05 ? 'stable' : `${d > 0 ? '+' : '−'}${note(Math.abs(d))}`, isPositive: d >= 0, period: 'sur un mois' };
}

function Progression({ libelle, fait, total, retard }: { libelle: string; fait: number; total: number; retard: number }) {
  const part = total ? Math.round((100 * fait) / total) : 0;
  return (
    <div className="dir-progression">
      <div className="dir-progression__tete">
        <span>{libelle}</span>
        <b>{total ? `${fait} sur ${total}` : 'Aucune action'}</b>
      </div>
      <div className="dir-progression__barre" role="img" aria-label={`${part} % réalisées`}>
        <span style={{ width: `${part}%` }} />
      </div>
      {retard > 0 && <p className="dir-progression__retard">{retard} en retard</p>}
    </div>
  );
}

export default function DirectionPage() {
  const navigate = useNavigate();
  const demanderAYam = useYamStore((st) => st.ask);
  const { donnees: t, erreur, recharger } = useChargement(() => directionApi.tableau());

  if (erreur) {
    return <Alert tone="critical" title="Le tableau de direction n'a pas pu être chargé." action={<Button variant="secondary" onClick={recharger}>Réessayer</Button>} />;
  }
  if (!t) return <Skeleton variant="rect" width="100%" height={560} />;

  const { clients, equipes } = t.sante;
  const series = [
    { nom: 'Satisfaction des clients', valeurs: clients.serie, couleur: 'var(--color-accent)' },
    { nom: 'Moral des équipes', valeurs: equipes.serie, couleur: 'var(--color-marque)' },
  ];
  const parQuadrant = ORDRE_QUADRANTS.map((q) => ({ q, zones: t.zones.filter((z) => z.quadrant === q) }));
  const fiab = t.fiabilite;
  const rien = clients.note == null && equipes.moral == null && t.zones.length === 0;

  return (
    <div className="eq-page dir-page">
      <PageTitle title="Tableau de direction"
                 description={`${t.mois_courant} · Clients et équipes sur une page. Chiffres agrégés uniquement : aucun avis ni commentaire individuel.`} />

      {/* La synthèse du mois : à lire avant le comité. */}
      <section className="dir-synthese" aria-labelledby="dir-synthese-titre">
        <span className="dir-synthese__trait" aria-hidden="true" />
        <h2 id="dir-synthese-titre">Synthèse de {t.mois_courant}</h2>
        {rien ? (
          <p>Les premiers résultats apparaîtront dès que les équipes auront répondu au baromètre et que les clients auront donné leur avis.</p>
        ) : (
          <ul>{t.synthese.map((phrase) => <li key={phrase}>{phrase}</li>)}</ul>
        )}
      </section>

      {/* 1. Est-ce que ça va ? */}
      <Card title="1 · Est-ce que ça va ?" subtitle="Les deux indicateurs de santé, et leur évolution sur six mois.">
        <div className="dir-sante">
          <KpiCard icon={<MessageSquareIcon />} label="Satisfaction des clients" value={clients.note == null ? '—' : `${note(clients.note)} / 5`}
                   subtitle={`${clients.avis_mois} avis ce mois`} trend={tendance(clients.note, clients.note_precedente)} />
          <KpiCard icon={<SmileIcon />} label="Moral des équipes" value={equipes.moral == null ? '—' : `${note(equipes.moral)} / 5`}
                   subtitle={equipes.enps == null ? 'eNPS : pas encore assez de réponses' : `eNPS du trimestre : ${equipes.enps > 0 ? '+' : ''}${equipes.enps}`}
                   trend={tendance(equipes.moral, equipes.moral_precedent)} />
        </div>
        <CourbesSixMois mois={t.mois} series={series} hauteur={200} />
        <LegendeCourbes series={series} />
      </Card>

      <div className="eq-grille">
        {/* 2. Où ça va mal ? */}
        <Card title="2 · Où ça va mal ?" subtitle="Chaque zone selon le moral de son équipe et la satisfaction de ses clients."
              actions={<Button variant="ghost" size="sm" onClick={() => navigate('/equipe/croisement')}>Voir la carte</Button>}>
          {t.zones.length === 0 ? (
            <EmptyState compact title="Aucune zone à croiser" message="Les équipes rattachées à des agences apparaîtront ici." />
          ) : (
            <div className="dir-matrice">
              <span className="dir-matrice__axe dir-matrice__axe--y" aria-hidden="true">Moral des équipes →</span>
              <div className="dir-quadrants">
                {parQuadrant.map(({ q, zones }) => (
                  <div key={q} className={`dir-quadrant dir-quadrant--${q}`}>
                    <h3>{LIBELLE_QUADRANT[q]}</h3>
                    <p className="dir-quadrant__aide">{AIDE_QUADRANT[q]}</p>
                    {zones.length ? (
                      <ul>{zones.map((z) => <li key={z.id}>{z.nom}</li>)}</ul>
                    ) : <p className="dir-quadrant__vide">—</p>}
                  </div>
                ))}
              </div>
              <span className="dir-matrice__axe dir-matrice__axe--x" aria-hidden="true">Satisfaction des clients →</span>
            </div>
          )}
        </Card>

        {/* 3. Pourquoi ? */}
        <Card title="3 · Pourquoi ?" subtitle="Pour les zones à regarder d'abord, la cause principale vue des deux côtés.">
          {t.priorites.length === 0 ? (
            <EmptyState compact title="Aucune zone en alerte" message="Aucune zone ne demande d'attention particulière ce mois-ci." />
          ) : t.priorites.map((p, i) => (
            <article key={p.id} className="dir-priorite">
              <header>
                <h3><span className="dir-priorite__rang">{i + 1}</span>{p.nom}</h3>
                {p.quadrant
                  ? <Badge label={LIBELLE_QUADRANT[p.quadrant]} variant={TON_QUADRANT[p.quadrant]} size="sm" />
                  : <Badge label={p.alerte_moral === 'baisse' ? 'Moral en baisse' : 'Moral bas'} variant="warning" size="sm" />}
              </header>
              <dl>
                <div><dt>Les employés évoquent</dt><dd>{p.cause_employes ?? 'Pas encore assez de commentaires'}</dd></div>
                <div><dt>Les clients évoquent</dt><dd>{p.cause_clients ?? 'Pas encore assez d’avis analysés'}</dd></div>
              </dl>
              <footer className="dir-priorite__pied">
                <p className="dir-priorite__chiffres">Moral {note(p.moral)} · Satisfaction {note(p.satisfaction)}</p>
                <Button size="sm" variant="ghost" onClick={() => demanderAYam(`Pourquoi la zone « ${p.nom} » demande-t-elle de l’attention ce mois-ci ?`)}>
                  Demander à YAM pourquoi
                </Button>
              </footer>
            </article>
          ))}
        </Card>
      </div>

      <div className="eq-grille">
        {/* 4. Est-ce qu'on agit ? */}
        <Card title="4 · Est-ce qu'on agit ?" subtitle="Les actions décidées et celles réellement menées.">
          <Progression libelle="Plan d'action des équipes" fait={t.actions.equipes.faites} total={t.actions.equipes.total} retard={t.actions.equipes.en_retard} />
          <Progression libelle="Actions correctives côté clients" fait={t.actions.clients.terminees} total={t.actions.clients.total} retard={t.actions.clients.en_retard} />
          <p className="dir-retours">
            <b>{t.actions.retours_publies}</b> retour{t.actions.retours_publies > 1 ? 's' : ''} « Vous avez dit, nous faisons » publié{t.actions.retours_publies > 1 ? 's' : ''} aux employés.
          </p>
        </Card>

        {/* 5. Peut-on se fier aux chiffres ? */}
        <Card title="5 · Peut-on s'y fier ?" subtitle="Assez de réponses pour décider ?">
          <div className="dir-fiabilite">
            <div>
              <span className="dir-fiabilite__valeur">{fiab.participation == null ? '—' : `${fiab.participation} %`}</span>
              <span className="dir-fiabilite__libelle">des employés ont répondu{fiab.reponses != null ? ` (${fiab.reponses} sur ${fiab.effectif})` : ''}</span>
              {fiab.niveau && (
                <Badge size="sm" label={fiab.niveau === 'solide' ? 'Résultats représentatifs' : fiab.niveau === 'moyenne' ? 'À conforter' : 'Trop peu de réponses'}
                       variant={fiab.niveau === 'solide' ? 'success' : fiab.niveau === 'moyenne' ? 'warning' : 'critical'} />
              )}
            </div>
            <div>
              <span className="dir-fiabilite__valeur">{fiab.avis_clients_mois}</span>
              <span className="dir-fiabilite__libelle">avis clients ce mois ({fiab.avis_clients_6_mois} sur six mois)</span>
            </div>
          </div>
          <MentionAnonymat seuil={t.seuil} />
        </Card>
      </div>
    </div>
  );
}
