/**
 * Ponctuation française à l'affichage.
 *
 * En français, « ? », « ! », « ; » et « : » sont précédés d'une espace fine insécable. Une espace
 * ordinaire laisse le navigateur couper la ligne juste avant le signe : dans une suggestion étroite,
 * « Quels sont les problèmes récurrents ? » rejette son point d'interrogation seul sur la ligne
 * suivante. L'espace fine insécable (U+202F) corrige la typographie et le retour à la ligne d'un coup.
 *
 * À n'appliquer qu'au texte affiché : les chaînes envoyées à l'API gardent leurs espaces ordinaires.
 */
const SIGNES_DOUBLES = /\u0020([?!;:])/g;

export function ponctuationFrancaise(texte: string): string {
  return texte.replace(SIGNES_DOUBLES, '\u202f$1');
}
