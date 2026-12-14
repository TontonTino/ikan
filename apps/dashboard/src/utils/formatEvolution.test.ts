import { describe, expect, it } from 'vitest';
import { ESPACE_INSECABLE, evolutionNulle, formaterEvolution } from './formatNombre';

describe('formaterEvolution : évolutions brutes de l’API au format français', () => {
  it('réécrit virgule, signe moins typographique et espace insécable', () => {
    expect(formaterEvolution('-12.5 pts')).toBe(`−12,5${ESPACE_INSECABLE}pts`);
    expect(formaterEvolution('+100.0%')).toBe(`+100,0${ESPACE_INSECABLE}%`);
  });
  it('une évolution nulle se lit « stable »', () => {
    expect(formaterEvolution('+0.0 pts')).toBe('stable');
    expect(evolutionNulle('0%')).toBe(true);
  });
  it('laisse intactes les valeurs déjà françaises ou libres', () => {
    expect(formaterEvolution(`+16,7 pts`)).toBe('+16,7 pts');
    expect(formaterEvolution('0,0 % · stable')).toBe('0,0 % · stable');
  });
});
