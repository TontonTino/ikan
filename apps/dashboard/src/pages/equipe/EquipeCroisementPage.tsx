import React, { useMemo, useState } from 'react';
import { equipeApi } from '../../services/api';
import PageTitle from '../../components/ui/PageTitle';
import Card from '../../components/ui/Card';
import Alert from '../../components/ui/Alert';
import Button from '../../components/ui/Button';
import EmptyState from '../../components/ui/EmptyState';
import Skeleton from '../../components/ui/Skeleton';
import { THEME_LABELS } from '../../utils/themeLabels';
import { CourbesSixMois, LegendeCourbes, MentionAnonymat, note, tonMoral, useChargement } from './equipeUi';
import type { EquipeCroisementUnite } from './types';
import './equipe.css';

const LECTURE: Record<NonNullable<EquipeCroisementUnite['quadrant']>, string> = {
  a_valoriser: 'Équipe en forme et clients satisfaits : à valoriser.',
  outils_ou_offre: 'L’équipe va bien mais les clients sont mécontents : le problème vient plutôt des outils, du réseau ou de l’offre.',
  a_surveiller: 'Le moral baisse alors que les clients sont encore satisfaits : la qualité de service risque de suivre. Agir maintenant.',
  priorite: 'Équipe fatiguée et clients mécontents : priorité absolue.',
};

// Bornes de la carte (sur 5) et lignes de partage : satisfaction 3,6 ; moral 3,5.
const X0 = 2.8, X1 = 4.4, Y0 = 2.7, Y1 = 4.2, XM = 3.6, YM = 3.5;
const W = 640, H = 420, G = 56, D = 20, HAUT = 20, BAS = 46;
const px = (v: number) => G + ((v - X0) / (X1 - X0)) * (W - G - D);
const py = (v: number) => HAUT + ((Y1 - v) / (Y1 - Y0)) * (H - HAUT - BAS);
const court = (nom: string) => nom.replace(/^Boutiques\s+/, '').replace(/^Service client,\s*/, '');

type Boite = { x0: number; y0: number; x1: number; y1: number };
const chevauche = (a: Boite, b: Boite) => a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1;

/**
 * Place l'étiquette de chaque zone là où elle ne touche ni une autre étiquette, ni un autre point, ni le bord :
 * à droite d'abord, puis à gauche, dessous, dessus (deux zones voisines ne se superposent plus).
 */
function placerEtiquettes(points: { id: string; x: number; y: number; texte: string }[]) {
  const largeur = (t: string) => t.length * 7.1 + 4;
  const pastilles: Boite[] = points.map((p) => ({ x0: p.x - 10, y0: p.y - 10, x1: p.x + 10, y1: p.y + 10 }));
  const posees: Boite[] = [];
  const resultat: Record<string, { x: number; y: number; ancre: 'start' | 'end' | 'middle' }> = {};
  for (const p of [...points].sort((a, b) => a.y - b.y || a.x - b.x)) {
    const l = largeur(p.texte);
    const candidats: { x: number; y: number; ancre: 'start' | 'end' | 'middle'; boite: Boite }[] = [
      { x: p.x + 14, y: p.y + 4, ancre: 'start', boite: { x0: p.x + 12, y0: p.y - 9, x1: p.x + 14 + l, y1: p.y + 8 } },
      { x: p.x - 14, y: p.y + 4, ancre: 'end', boite: { x0: p.x - 14 - l, y0: p.y - 9, x1: p.x - 12, y1: p.y + 8 } },
      { x: p.x, y: p.y + 26, ancre: 'middle', boite: { x0: p.x - l / 2, y0: p.y + 13, x1: p.x + l / 2, y1: p.y + 30 } },
      { x: p.x, y: p.y - 16, ancre: 'middle', boite: { x0: p.x - l / 2, y0: p.y - 29, x1: p.x + l / 2, y1: p.y - 12 } },
    ];
    const dedans = (b: Boite) => b.x0 >= G && b.x1 <= W - D + 40 && b.y0 >= HAUT - 4 && b.y1 <= H - BAS;
    const libre = (b: Boite, soi: number) => !posees.some((o) => chevauche(o, b)) && !pastilles.some((o, i) => i !== soi && chevauche(o, b));
    const i = points.indexOf(p);
    const choix = candidats.find((c) => dedans(c.boite) && libre(c.boite, i)) ?? candidats.find((c) => dedans(c.boite)) ?? candidats[0];
    posees.push(choix.boite);
    resultat[p.id] = { x: choix.x, y: choix.y, ancre: choix.ancre };
  }
  return resultat;
}

function Carte({ unites, choisie, onChoisir }: { unites: EquipeCroisementUnite[]; choisie: string | null; onChoisir: (id: string) => void }) {
  const points = unites.filter((u) => u.moral[u.moral.length - 1] != null && u.satisfaction[u.satisfaction.length - 1] != null);
  const coord = (u: EquipeCroisementUnite) => ({
    x: px(Math.min(X1, Math.max(X0, u.satisfaction[u.satisfaction.length - 1] as number))),
    y: py(Math.min(Y1, Math.max(Y0, u.moral[u.moral.length - 1] as number))),
  });
  const etiquettes = placerEtiquettes(points.map((u) => ({ id: u.id, ...coord(u), texte: court(u.nom) })));
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="eq-quadrant" role="group" aria-label="Carte des zones : moral des équipes et satisfaction des clients">
      <rect x={G} y={py(YM)} width={px(XM) - G} height={H - BAS - py(YM)} fill="var(--color-critique-fond)" />
      <rect x={px(XM)} y={HAUT} width={W - D - px(XM)} height={py(YM) - HAUT} fill="var(--color-bon-fond)" />
      <line x1={px(XM)} x2={px(XM)} y1={HAUT} y2={H - BAS} stroke="var(--color-trait)" />
      <line x1={G} x2={W - D} y1={py(YM)} y2={py(YM)} stroke="var(--color-trait)" />
      <g fontSize="12" fill="var(--color-text-2)" fontWeight="600">
        <text x={G + 8} y={HAUT + 16}>Outils ou offre en cause</text>
        <text x={W - D - 8} y={HAUT + 16} textAnchor="end">À valoriser</text>
        <text x={G + 8} y={H - BAS - 10}>Priorité absolue</text>
        <text x={W - D - 8} y={H - BAS - 10} textAnchor="end">À surveiller</text>
      </g>
      <g fontSize="12" fill="var(--color-text-2)">
        {[3, 3.5, 4].map((v) => <text key={`x${v}`} x={px(v)} y={H - BAS + 18} textAnchor="middle">{note(v)}</text>)}
        {[3, 3.5, 4].map((v) => <text key={`y${v}`} x={G - 8} y={py(v) + 4} textAnchor="end">{note(v)}</text>)}
        <text x={(G + W - D) / 2} y={H - 6} textAnchor="middle">Satisfaction des clients (sur 5)</text>
        <text x={14} y={HAUT + 4} transform={`rotate(-90 14 ${HAUT + 4})`} textAnchor="end">Moral des équipes</text>
      </g>
      {points.map((u) => {
        const m = u.moral[u.moral.length - 1] as number;
        const s = u.satisfaction[u.satisfaction.length - 1] as number;
        const { x, y } = coord(u);
        const actif = u.id === choisie;
        const etiquette = etiquettes[u.id];
        const ton = tonMoral(m);
        return (
          <g key={u.id} className="eq-point" tabIndex={0} role="button" aria-pressed={actif} aria-label={`${u.nom} : moral ${note(m)}, satisfaction ${note(s)}`}
             onClick={() => onChoisir(u.id)} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onChoisir(u.id); } }}>
            <circle cx={x} cy={y} r={actif ? 11 : 8} stroke="var(--color-surface)" strokeWidth={2}
                    fill={actif ? 'var(--color-accent)' : ton === 'bon' ? 'var(--color-marque)' : ton === 'surveiller' ? 'var(--dataviz-attention)' : 'var(--color-critique-texte)'} />
            <text x={etiquette.x} y={etiquette.y} textAnchor={etiquette.ancre} fontSize="13"
                  fontWeight={actif ? 700 : 600} fill="var(--color-encre)">{court(u.nom)}</text>
          </g>
        );
      })}
    </svg>
  );
}

function Detail({ u, mois }: { u: EquipeCroisementUnite; mois: { cle: string; libelle: string }[] }) {
  const series = [
    { nom: 'Moral des équipes', valeurs: u.moral, couleur: 'var(--color-marque)' },
    { nom: 'Satisfaction des clients', valeurs: u.satisfaction, couleur: 'var(--color-accent)' },
  ];
  const libelleClient = u.clients ? (THEME_LABELS[u.clients.theme] ?? u.clients.theme) : null;
  return (
    <Card title={u.nom} subtitle={`Agences rattachées : ${u.agences.join(', ') || 'aucune'}`}>
      <CourbesSixMois mois={mois} series={series} hauteur={200} />
      <LegendeCourbes series={series} />
      {(u.employes || u.clients) && (
        <>
          <h3 className="eq-groupe">Ce que disent les deux côtés, sur 3 mois</h3>
          <div className="eq-meme">
            <div><b>Employés :</b> {u.employes ? u.employes.theme : 'pas assez de commentaires'}<br />
              {u.employes && <span className="eq-idee__meta">{u.employes.mentions} commentaires sur {u.employes.reponses} réponses</span>}</div>
            <span className="eq-meme__egal" aria-hidden="true">↔</span>
            <div><b>Clients :</b> {libelleClient ?? 'pas assez d’avis'}<br />
              {u.clients && <span className="eq-idee__meta">{u.clients.mentions} avis sur {u.clients.avis}</span>}</div>
          </div>
        </>
      )}
      {u.quadrant && <p className="eq-verdict">{LECTURE[u.quadrant]}</p>}
    </Card>
  );
}

export default function EquipeCroisementPage() {
  const { donnees: c, erreur, recharger } = useChargement(() => equipeApi.croisement());
  const [choisie, setChoisie] = useState<string | null>(null);
  const parDefaut = useMemo(() => c?.unites.find((u) => u.quadrant === 'priorite')?.id ?? c?.unites[0]?.id ?? null, [c]);
  const courante = c?.unites.find((u) => u.id === (choisie ?? parDefaut));

  if (erreur) {
    return <Alert tone="critical" title="Le croisement n'a pas pu être chargé." action={<Button variant="secondary" onClick={recharger}>Réessayer</Button>} />;
  }
  if (!c) return <Skeleton variant="rect" width="100%" height={480} />;
  return (
    <div className="eq-page">
      <PageTitle title="Clients et équipes"
                 description="Le moral de chaque zone, à côté de la satisfaction des clients de ses agences. Un écart est un signal à vérifier, pas une preuve." />
      {c.unites.length === 0 ? (
        <EmptyState title="Aucune unité n'est rattachée à des agences" message="Rattachez les zones de boutiques à leurs agences pour croiser les deux écoutes." />
      ) : (
        <div className="eq-grille">
          <Card title="Carte des zones" subtitle="Ce mois-ci. Cliquez un point pour voir la zone.">
            <Carte unites={c.unites} choisie={courante?.id ?? null} onChoisir={setChoisie} />
            <MentionAnonymat seuil={c.seuil} />
          </Card>
          {courante && <Detail u={courante} mois={c.mois} />}
        </div>
      )}
    </div>
  );
}
