import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import YamChatPanel from './YamChatPanel';
import { SOURCES_YAM_3D } from './YamPicture3D';

const etat = vi.hoisted(() => ({ messages: [] as unknown[], loading: false }));
vi.mock('./useYamChat', () => ({
  MAX_QUESTION_LENGTH: 500,
  useYamChat: () => ({ messages: etat.messages, loading: etat.loading, send: () => undefined, retry: () => undefined, reset: () => undefined }),
}));

const rendre = () => renderToStaticMarkup(<YamChatPanel open onClose={() => undefined} />);

beforeEach(() => {
  etat.messages = [];
  etat.loading = false;
});

describe('panneau YAM : présence', () => {
  it('accueil : rendu 3D détourné AU-DESSUS du texte de bienvenue conservé, avec ses suggestions et son avertissement', () => {
    const html = rendre();
    const image = html.indexOf('/yam/yam-3d-face');
    expect(image).toBeGreaterThan(-1);
    expect(image).toBeLessThan(html.indexOf('Bonjour, je suis'));
    expect(html).toContain(`<source type="image/webp" srcSet="${SOURCES_YAM_3D.webp} 1x, ${SOURCES_YAM_3D.webp2x} 2x"`);
    expect(html).toContain(`src="${SOURCES_YAM_3D.png}"`);
    expect(html).toContain('alt="YAM"');
    expect(html).toContain('loading="lazy"');
    expect(html).toMatch(/width="84"[^>]*height="123"|height="123"[^>]*width="84"/);
    expect(html).toContain('Périmètre :');
    // questions suggérées au vouvoiement
    expect(html).toContain('Faites-moi un résumé de la période');
    expect(html).not.toMatch(/Fais-moi|Donne-moi|Montre-moi/);
  });

  it('accueil : un seul YAM à l’écran et le bloc est groupé pour être centré', () => {
    const html = rendre();
    // l'en-tête garde son avatar ; la bulle de bienvenue n'en remet pas un sous le grand portrait
    expect((html.match(/class="yam-avatar"/g) || []).length).toBe(1);
    expect(html).toContain('class="yam-accueil"');
    expect(html).toContain('yam-row--sans-avatar');
  });

  it('accueil : les suggestions lient leur signe double au mot qui le précède', () => {
    const html = rendre();
    expect(html).toContain('Y a-t-il des alertes critiques\u202f?');
    expect(html).not.toContain('Y a-t-il des alertes critiques ?');
  });

  it('une seule mention du caractère automatique des réponses, en une phrase', () => {
    const html = rendre();
    expect(html).toContain('Réponses générées par IA, à vérifier avant d’agir.');
    expect((html.match(/générées par IA/g) || []).length).toBe(1);
    // la garantie « YAM n’agit pas seul » est dite une fois, dans l’accueil
    expect(html).toContain('aucune action n’est engagée sans vous');
  });

  it('dès qu’il y a un échange, le rendu 3D disparaît (pas de grande image dans une conversation)', () => {
    etat.messages = [{ id: 'u1', role: 'user', text: 'Bonjour' }];
    expect(rendre()).not.toContain('/yam/yam-3d-face');
  });

  it('attente : mascotte « réflexion » décorative + « YAM analyse vos avis… », indicateurs existants conservés', () => {
    etat.messages = [{ id: 'u1', role: 'user', text: 'Q' }];
    etat.loading = true;
    const html = rendre();
    expect(html).toContain('YAM analyse vos avis…');
    expect(html).toContain('data-yam-state="reflexion"');
    // Le repère d'état est posé sur l'avatar officiel (image), plus sur une mascotte dessinée : toujours décoratif.
    expect(html).toMatch(/<span[^>]*aria-hidden="true"[^>]*data-yam-state="reflexion"|<span[^>]*data-yam-state="reflexion"[^>]*aria-hidden="true"/);
    expect(html).not.toContain('<svg data-yam');
    expect(html).toContain('YAM réfléchit');
    expect(html).toContain('role="status" aria-live="polite"');
    expect(html).toContain('yam-dots');
  });

  it('erreur : mascotte « alerte » devant le message, texte et bouton Réessayer inchangés', () => {
    etat.messages = [{ id: 'e1', role: 'error', text: 'Impossible de joindre YAM. Vérifiez votre connexion internet, puis réessayez.', retryQuestion: 'Q' }];
    const html = rendre();
    expect(html).toContain('data-yam-state="alerte"');
    expect(html.indexOf('data-yam-state="alerte"')).toBeLessThan(html.indexOf('Impossible de joindre YAM.'));
    expect(html).toContain('Impossible de joindre YAM. Vérifiez votre connexion internet, puis réessayez.');
    expect(html).toContain('Réessayer');
    expect(html).toContain('role="alert"');
  });
});
