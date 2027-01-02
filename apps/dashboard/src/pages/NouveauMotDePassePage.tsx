import React, { useState } from 'react';
import { useAuthStore } from '../stores/authStore';
import { authApi } from '../services/api';
import { userFacingError } from '../utils/userFacingError';
import { AlertTriangleIcon, KeyIcon, LockIcon, ShieldCheckIcon } from '../components/common/Icons';
import IkanLogo from '../components/common/IkanLogo';
import './LoginPage.css';

/*
 * AD-04 — premier passage après une création ou une réinitialisation par un administrateur, un CX Manager ou la RH.
 * Le mot de passe reçu est temporaire : tant que la personne n'en a pas choisi un, le serveur refuse tout le reste, et
 * l'application n'affiche que cet écran (App.tsx, ProtectedRoute). Même mise en page que la connexion : on reste « à l'entrée ».
 */

export const LONGUEUR_MIN = 8;

/** Contrôles locaux, mêmes règles que le serveur (au moins 8 caractères hors espaces de bord, différent du temporaire). */
export function erreurNouveauMotDePasse(temporaire: string, nouveau: string, confirmation: string): string | null {
  if (nouveau.trim().length < LONGUEUR_MIN) return `Le nouveau mot de passe doit contenir au moins ${LONGUEUR_MIN} caractères.`;
  if (nouveau.trim() === temporaire.trim()) return 'Choisissez un mot de passe différent du mot de passe temporaire.';
  if (nouveau !== confirmation) return 'La confirmation ne correspond pas au nouveau mot de passe.';
  return null;
}

export default function NouveauMotDePassePage() {
  const user = useAuthStore((s) => s.user);
  const fetchMe = useAuthStore((s) => s.fetchMe);
  const logout = useAuthStore((s) => s.logout);
  const [temporaire, setTemporaire] = useState('');
  const [nouveau, setNouveau] = useState('');
  const [confirmation, setConfirmation] = useState('');
  const [erreur, setErreur] = useState('');
  const [envoi, setEnvoi] = useState(false);

  const valider = async (e: React.FormEvent) => {
    e.preventDefault();
    const locale = erreurNouveauMotDePasse(temporaire, nouveau, confirmation);
    setErreur(locale ?? '');
    if (locale) return;
    setEnvoi(true);
    try {
      await authApi.changerMotDePasse(temporaire, nouveau);
      await fetchMe();      // le serveur a retiré l'obligation : l'application s'ouvre normalement
    } catch (err) {
      setErreur(userFacingError(err, 'Impossible d’enregistrer le mot de passe. Réessayez.', undefined, {
        400: 'Le mot de passe temporaire est incorrect.',
      }));
      setEnvoi(false);
    }
  };

  return (
    <div className="login">
      <aside className="login__marque login__marque--compact">
        <div className="login__logo"><IkanLogo variant="light" size={32} /></div>
        <div className="login__recit">
          <span className="login__trait" aria-hidden="true" />
          <p className="login__devise">Collecter — Analyser — Agir</p>
          <p className="login__promesse">Un mot de passe que vous seul connaissez protège les avis de vos clients.</p>
        </div>
      </aside>

      <main className="login__panneau">
        <div className="login__zone">
          <h1 className="login__titre">Choisissez votre mot de passe</h1>
          <p className="login__soustitre">
            {user?.prenom ? `Bienvenue, ${user.prenom}. ` : ''}Le mot de passe que vous avez reçu est temporaire : remplacez-le pour accéder à votre espace.
          </p>

          <form onSubmit={valider} noValidate>
            <div className="login__champ">
              <label htmlFor="nmdp-temporaire">Mot de passe temporaire</label>
              <div className="login__saisie">
                <span className="login__icone" aria-hidden="true"><LockIcon size={18} /></span>
                <input id="nmdp-temporaire" type="password" autoComplete="current-password" required value={temporaire}
                  onChange={(e) => setTemporaire(e.target.value)} />
              </div>
            </div>

            <div className="login__champ">
              <label htmlFor="nmdp-nouveau">Nouveau mot de passe</label>
              <div className="login__saisie">
                <span className="login__icone" aria-hidden="true"><KeyIcon size={18} /></span>
                <input id="nmdp-nouveau" type="password" autoComplete="new-password" required minLength={LONGUEUR_MIN} value={nouveau}
                  onChange={(e) => setNouveau(e.target.value)} aria-describedby="nmdp-regle" />
              </div>
              <p id="nmdp-regle" className="login__regle">Au moins {LONGUEUR_MIN} caractères, différent de votre adresse e-mail.</p>
            </div>

            <div className="login__champ">
              <label htmlFor="nmdp-confirmation">Confirmation</label>
              <div className="login__saisie">
                <span className="login__icone" aria-hidden="true"><KeyIcon size={18} /></span>
                <input id="nmdp-confirmation" type="password" autoComplete="new-password" required value={confirmation}
                  onChange={(e) => setConfirmation(e.target.value)} />
              </div>
            </div>

            {erreur && (
              <div className="login__erreur" role="alert">
                <AlertTriangleIcon size={16} />
                <span>{erreur}</span>
              </div>
            )}

            <button type="submit" className="login__bouton" disabled={envoi}>
              {envoi && <span className="login__roue" aria-hidden="true" />}
              {envoi ? 'Enregistrement…' : 'Enregistrer et continuer'}
            </button>
          </form>

          <button type="button" className="login__lien" onClick={() => { void logout(); }}>
            Se déconnecter
          </button>

          <p className="login__confiance">
            <ShieldCheckIcon size={16} />
            Le mot de passe temporaire ne fonctionnera plus ensuite
          </p>
        </div>

        <p className="login__pied">© {new Date().getFullYear()} IKAN AI</p>
      </main>
    </div>
  );
}
