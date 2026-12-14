import React from 'react';
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip as RTooltip, XAxis, YAxis } from 'recharts';
import { chartAxisProps, chartGridProps } from '../../components/ui/Chart';
import { LockIcon } from '../../components/common/Icons';
import type { EquipeMois } from './types';

/** Note sur 5 au format français (« 3,6 ») ; tiret si masquée. */
export function note(v: number | null | undefined): string {
  return v == null ? '—' : v.toFixed(1).replace('.', ',');
}

export type TonMoral = 'bon' | 'surveiller' | 'critique';

/** Seuils de lecture du moral (sur 5) : vert dès 3,8 ; à surveiller dès 3,3 ; critique en dessous. */
export function tonMoral(v: number | null | undefined): TonMoral | null {
  if (v == null) return null;
  return v >= 3.8 ? 'bon' : v >= 3.3 ? 'surveiller' : 'critique';
}

/** Libellés courts pour les onglets (le libellé complet reste en info-bulle). */
export const LIBELLE_METIER_COURT: Record<string, string> = {
  premiere_ligne: 'Première ligne',
  siege: 'Siège',
  technique: 'Technique',
};

export const LIBELLE_METIER: Record<string, string> = {
  premiere_ligne: 'Boutiques et service client',
  siege: 'Siège',
  technique: 'Technique',
};

/** Barre horizontale du moral, de 2 à 4,5 sur 5 (zone utile de lecture). */
export function BarreMoral({ valeur }: { valeur: number | null }) {
  const ton = tonMoral(valeur);
  const largeur = valeur == null ? 0 : Math.max(4, Math.min(100, ((valeur - 2) / 2.5) * 100));
  return (
    <span className="eq-barre" aria-hidden="true">
      {ton && <i className={`eq-barre__remplie eq-ton--${ton}`} style={{ width: `${largeur}%` }} />}
    </span>
  );
}

/** Mention discrète, sur chaque écran : le seuil est appliqué par le serveur. */
export function MentionAnonymat({ seuil }: { seuil: number }) {
  return (
    <p className="eq-anonymat">
      <LockIcon size={14} aria-hidden="true" />
      Résultats affichés à partir de {seuil} réponses. Dates arrondies à la semaine. Aucune réponse n'est visible seule.
    </p>
  );
}

export interface SerieCourbe {
  nom: string;
  valeurs: (number | null)[];
  couleur: string;
  pointille?: boolean;
}

/** Courbes sur 6 mois, échelle de 2 à 5. Un mois masqué (sous le seuil) laisse un trou, jamais un zéro. */
export function CourbesSixMois({ mois, series, hauteur = 220 }: { mois: EquipeMois[]; series: SerieCourbe[]; hauteur?: number }) {
  const donnees = mois.map((m, i) => {
    const point: Record<string, string | number | null> = { mois: m.libelle.split(' ')[0] };
    series.forEach((s) => { point[s.nom] = s.valeurs[i] ?? null; });
    return point;
  });
  return (
    <div style={{ width: '100%', height: hauteur }}>
      <ResponsiveContainer>
        <LineChart data={donnees} margin={{ top: 8, right: 12, bottom: 0, left: -18 }}>
          <CartesianGrid {...chartGridProps} />
          <XAxis dataKey="mois" {...chartAxisProps} />
          <YAxis domain={[2, 5]} ticks={[2, 3, 4, 5]} {...chartAxisProps} />
          <RTooltip formatter={(v: number | string) => (typeof v === 'number' ? note(v) : v)} />
          {series.map((s) => (
            <Line key={s.nom} type="monotone" dataKey={s.nom} stroke={s.couleur} strokeWidth={s.pointille ? 2 : 3}
                  strokeDasharray={s.pointille ? '5 5' : undefined} dot={{ r: 3 }} connectNulls={false} isAnimationActive={false} />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

export function LegendeCourbes({ series }: { series: SerieCourbe[] }) {
  return (
    <ul className="eq-legende">
      {series.map((s) => (
        <li key={s.nom}>
          <span className="eq-legende__trait" style={{ borderTopColor: s.couleur, borderTopStyle: s.pointille ? 'dashed' : 'solid' }} />
          {s.nom}
        </li>
      ))}
    </ul>
  );
}

export function useChargement<T>(charger: () => Promise<{ data: T }>): { donnees: T | null; erreur: boolean; recharger: () => void } {
  const [donnees, setDonnees] = React.useState<T | null>(null);
  const [erreur, setErreur] = React.useState(false);
  const [tour, setTour] = React.useState(0);
  React.useEffect(() => {
    let actif = true;
    setErreur(false);
    charger()
      .then((r) => { if (actif) setDonnees(r.data); })
      .catch(() => { if (actif) setErreur(true); });
    return () => { actif = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tour]);
  return { donnees, erreur, recharger: () => setTour((t) => t + 1) };
}
