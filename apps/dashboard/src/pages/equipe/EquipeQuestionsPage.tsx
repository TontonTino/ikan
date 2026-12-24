import React, { useEffect, useMemo, useState } from 'react';
import { equipeApi } from '../../services/api';
import { useAuthStore } from '../../stores/authStore';
import { rolesDe } from '../../components/layout/navigation';
import PageTitle from '../../components/ui/PageTitle';
import Card from '../../components/ui/Card';
import Alert from '../../components/ui/Alert';
import Button from '../../components/ui/Button';
import EmptyState from '../../components/ui/EmptyState';
import Skeleton from '../../components/ui/Skeleton';
import { MentionAnonymat, note, tonMoral as tonBrut } from './equipeUi';
import type { EquipeQuestionResultat, EquipeQuestions, EquipeUniteLien } from './types';
import './equipe.css';

/**
 * RH-07 : chaque question du baromètre, son évolution sur six mois et la répartition des réponses du mois.
 * Tout arrive agrégé par le serveur (seuil d'anonymat, anti-soustraction) : l'écran n'affiche que ce qu'il reçoit.
 */

/** Ton lu sur la valeur AFFICHÉE (arrondie au dixième) : un « 3,3 » affiché suit la règle de 3,3, pas celle de 3,29. */
const tonMoral = (v: number | null | undefined) => tonBrut(v == null ? v : Math.round(v * 10) / 10);

/** Un écart sous 0,2 point reste dans le bruit d'un mois à l'autre : écrit, mais pas coloré. */
const ECART_SIGNIFICATIF = 0.2;

/** Petite courbe des six mois : un trait par paire de mois affichés, un point par mois ; un mois masqué laisse un vide. */
function MiniCourbe({ serie }: { serie: (number | null)[] }) {
  const L = 96;
  const H = 32;
  // Échelle resserrée autour des valeurs (amplitude d'au moins 1 point), pour que l'évolution se lise sans l'exagérer.
  const connues = serie.filter((v): v is number => v != null);
  const centre = connues.length ? (Math.min(...connues) + Math.max(...connues)) / 2 : 3;
  const demi = Math.max(0.5, connues.length ? (Math.max(...connues) - Math.min(...connues)) / 2 + 0.1 : 0.5);
  const bas = centre - demi;
  const x = (i: number) => 4 + (i * (L - 8)) / Math.max(1, serie.length - 1);
  const y = (v: number) => H - 4 - ((v - bas) / (2 * demi)) * (H - 8);
  const segments: string[] = [];
  serie.forEach((v, i) => {
    const suivant = serie[i + 1];
    if (v != null && suivant != null) segments.push(`M${x(i)},${y(v)} L${x(i + 1)},${y(suivant)}`);
  });
  const derniere = [...serie].reverse().find((v) => v != null) ?? null;
  const ton = tonMoral(derniere) ?? 'surveiller';
  return (
    <svg className={`eq-q__courbe eq-q__courbe--${ton}`} width={L} height={H} viewBox={`0 0 ${L} ${H}`} aria-hidden="true">
      {segments.map((d) => <path key={d} d={d} />)}
      {serie.map((v, i) => (v == null ? null : <circle key={i} cx={x(i)} cy={y(v)} r={i === serie.length - 1 ? 3 : 2} />))}
    </svg>
  );
}

function Ecart({ valeur }: { valeur: number | null }) {
  if (valeur == null) return <span className="eq-q__ecart">—</span>;
  if (Math.abs(valeur) < 0.05) return <span className="eq-q__ecart">stable</span>;
  const baisse = valeur < 0;
  const ton = Math.abs(valeur) + 1e-9 >= ECART_SIGNIFICATIF ? (baisse ? ' eq-q__ecart--baisse' : ' eq-q__ecart--hausse') : '';
  return (
    <span className={`eq-q__ecart${ton}`}>
      {baisse ? '−' : '+'}{note(Math.abs(valeur))}
    </span>
  );
}

/** Répartition du mois : défavorable (1-2), neutre (3), favorable (4-5). Les pourcentages sont écrits : la couleur n'est qu'un repère. */
function Repartition({ r }: { r: EquipeQuestionResultat['repartition'] }) {
  if (!r) return <span className="eq-q__repartition eq-q__repartition--vide">—</span>;
  const parts: [keyof typeof r, string][] = [['defavorable', 'défavorables'], ['neutre', 'neutres'], ['favorable', 'favorables']];
  return (
    <div className="eq-q__repartition">
      <span className="eq-q__pile" role="img"
            aria-label={`${r.favorable} % favorables, ${r.neutre} % neutres, ${r.defavorable} % défavorables`}>
        {parts.map(([cle]) => (r[cle] > 0 ? <i key={cle} className={`eq-q__part eq-q__part--${cle}`} style={{ width: `${r[cle]}%` }} /> : null))}
      </span>
      <span className="eq-q__pourcentages" aria-hidden="true">
        <b>{r.favorable} %</b> favorables · {r.defavorable} % défavorables
      </span>
    </div>
  );
}

function ListeQuestions({ questions }: { questions: EquipeQuestionResultat[] }) {
  const notees = questions.filter((q) => q.score != null);
  const min = notees.length > 1 ? notees.reduce((a, b) => (b.score! < a.score! ? b : a)) : null;
  // Signalé seulement s'il appelle une attention (sous le « bon » de la légende) : sinon, c'est juste le moins haut.
  const plusFaible = min && tonMoral(min.score) !== 'bon' ? min.cle : null;
  return (
    <ol className="eq-q">
      <li className="eq-q__entete" aria-hidden="true">
        <span>Question</span><span>Ce mois</span><span>Écart</span><span>Six mois</span><span>Réponses du mois</span>
      </li>
      {questions.map((q) => (
        <li key={q.cle} className={`eq-q__ligne${q.cle === plusFaible ? ' eq-q__ligne--faible' : ''}`}>
          <div className="eq-q__libelle">
            <b>{q.theme}</b>
            <span>{q.texte.replace(/ ([?!:;])/g, '\u00A0$1')}</span>
            {q.cle === plusFaible && <em className="eq-q__signal">Point le plus faible</em>}
          </div>
          <span className={`eq-q__score${q.score != null ? ` eq-q__score--${tonMoral(q.score)}` : ''}`}>
            {note(q.score)}<small> / 5</small>
          </span>
          <Ecart valeur={q.ecart} />
          <MiniCourbe serie={q.serie} />
          <Repartition r={q.repartition} />
        </li>
      ))}
    </ol>
  );
}

export default function EquipeQuestionsPage() {
  const user = useAuthStore((s) => s.user);
  const estRh = user ? rolesDe(user).includes('rh') : false;
  const [uniteId, setUniteId] = useState<string>('');
  const [donnees, setDonnees] = useState<EquipeQuestions | null>(null);
  const [erreur, setErreur] = useState(false);
  const [tour, setTour] = useState(0);
  const [unites, setUnites] = useState<EquipeUniteLien[]>([]);

  useEffect(() => {
    equipeApi.unites().then((r) => setUnites(r.data)).catch(() => setUnites([]));
  }, []);

  useEffect(() => {
    let actif = true;
    setErreur(false);
    setDonnees(null);
    equipeApi.questions(uniteId || null)
      .then((r) => { if (actif) setDonnees(r.data); })
      .catch(() => { if (actif) setErreur(true); });
    return () => { actif = false; };
  }, [uniteId, tour]);

  // Seules les équipes principales se choisissent : une sous-unité compte toujours dans sa zone.
  const choix = useMemo(() => unites.filter((u) => !u.parent_id), [unites]);
  const tous = estRh ? 'Toute l’organisation' : 'Toutes mes équipes';

  return (
    <div className="eq-page">
      <PageTitle
        title="Question par question"
        description={`Chaque question du baromètre, son évolution sur six mois et la répartition des réponses${donnees ? ` de ${donnees.mois_courant}` : ''}.`}
        actions={choix.length > 1 ? (
          <label className="eq-q__filtre">
            <span>Périmètre</span>
            <select value={uniteId} onChange={(e) => setUniteId(e.target.value)}>
              <option value="">{tous}</option>
              {choix.map((u) => <option key={u.id} value={u.id}>{u.nom}</option>)}
            </select>
          </label>
        ) : undefined}
      />

      {erreur && (
        <Alert tone="critical" title="Les résultats n’ont pas pu être chargés."
               action={<Button size="sm" variant="secondary" onClick={() => setTour((t) => t + 1)}>Réessayer</Button>} />
      )}

      {!donnees && !erreur && <Skeleton height={360} />}

      {donnees && donnees.reponses == null && (
        <Card padding="none">
          <EmptyState
            illustration="no-data"
            title="Pas encore assez de réponses"
            message={`Les résultats s’affichent à partir de ${donnees.seuil} réponses ce mois-ci${donnees.unite ? ` pour « ${donnees.unite.nom} »` : ''}. Diffusez l’affiche ou le lien WhatsApp de l’équipe.`}
          />
        </Card>
      )}

      {donnees && donnees.reponses != null && (
        <>
          <Card
            title="Questions communes à tous"
            subtitle={`${donnees.reponses} réponses en ${donnees.mois_courant}. Ces trois questions forment l’indice de moral.`}
          >
            <ListeQuestions questions={donnees.communes} />
          </Card>

          {donnees.metiers.map((m) => (
            <Card key={m.metier} title={`Métier « ${m.libelle} »`}
                  subtitle={`${m.reponses} réponses de ce métier en ${donnees.mois_courant}.`}>
              <ListeQuestions questions={m.questions} />
            </Card>
          ))}

          {donnees.metiers.length === 0 && (
            <p className="eq-aide">
              Les questions propres à chaque métier apparaîtront quand chaque métier aura assez de réponses pour qu’aucun groupe
              ne puisse être deviné par différence.
            </p>
          )}
        </>
      )}

      {donnees && <MentionAnonymat seuil={donnees.seuil} />}
    </div>
  );
}
