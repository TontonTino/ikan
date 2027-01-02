import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuthStore } from '../stores/authStore';
import { AlertTriangleIcon, LockIcon, MailIcon, ShieldCheckIcon } from '../components/common/Icons';
import { userFacingError } from '../utils/userFacingError';
import MotDePasseOublie from './MotDePasseOublie';
import EntreeDemo from './EntreeDemo';
import LoginBrandAnimation from '../components/LoginBrandAnimation';
import IkanLogo from '../components/common/IkanLogo';
import { useRolesDemo, type RoleDemo } from '../services/demo';
import './LoginPage.css';

/*
 * Page de connexion — un seul message, un seul geste.
 * À gauche, la marque raconte le produit (un QR est scanné, l'avis devient information) ; à droite, rien que le formulaire.
 * Sur téléphone, la marque se réduit à une fine bande : on tape son e-mail tout de suite.
 */

function IconeOeil({ barre }: { barre: boolean }) {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z" />
      <circle cx="12" cy="12" r="3" />
      {barre && <path d="M3 3l18 18" />}
    </svg>
  );
}

export default function LoginPage() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const user = useAuthStore((s) => s.user);
  const login = useAuthStore((s) => s.login);
  const entrerDemo = useAuthStore((s) => s.entrerDemo);
  const rolesDemo = useRolesDemo();
  const enDemo = rolesDemo.length > 0;
  const navigate = useNavigate();

  useEffect(() => {
    if (user) {
      navigate('/', { replace: true });
    }
  }, [user, navigate]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      await login(email.trim(), password);
      navigate('/');
    } catch (err: any) {
      const status = err?.response?.status;

      if (err.code === 'ECONNABORTED' || err.message?.includes('timeout')) {
        setError('Le serveur met du temps à répondre (réveil en cours). Veuillez réessayer.');
      } else if (!err.response) {
        setError('Impossible de joindre le serveur. Veuillez vérifier votre connexion ou réessayer.');
      } else if (status === 500 || status === 503) {
        setError('Le service de connexion est momentanément indisponible. Réessayez dans quelques instants.');
      } else {
        setError(status === 401 || status === 400 ? 'E-mail ou mot de passe incorrect' : userFacingError(err, 'Connexion impossible. Veuillez réessayer.'));
      }
    } finally {
      setLoading(false);
    }
  };

  const handleEntreeDemo = async (role: RoleDemo) => {
    setError('');
    try {
      await entrerDemo(role);
      navigate('/');
    } catch (err: any) {
      setError(
        !err?.response
          ? 'Impossible de joindre le serveur. Veuillez vérifier votre connexion ou réessayer.'
          : userFacingError(err, 'La démonstration est momentanément indisponible. Réessayez dans quelques instants.'),
      );
    }
  };

  return (
    <div className="login">
      <aside className="login__marque">
        <div className="login__logo"><IkanLogo variant="light" size={32} /></div>
        <div className="login__recit">
          <LoginBrandAnimation />
          <span className="login__trait" aria-hidden="true" />
          <p className="login__devise">Collecter. Analyser. Agir.</p>
          <p className="login__promesse">La voix de vos clients, transformée en décisions.</p>
        </div>
      </aside>

      <main className="login__panneau">
        <div className="login__zone">
          <h1 className="login__titre">{enDemo ? 'Découvrir IKAN AI' : 'Connexion'}</h1>
          <p className="login__soustitre">{enDemo ? 'Une démonstration complète, sans compte' : 'Accédez à votre espace de gestion'}</p>

          <EntreeDemo roles={rolesDemo} onEntrer={handleEntreeDemo} desactive={loading} />

          <form onSubmit={handleSubmit}>
            <div className="login__champ">
              <label htmlFor="login-email">Adresse e-mail</label>
              <div className="login__saisie">
                <span className="login__icone" aria-hidden="true"><MailIcon size={18} /></span>
                <input
                  id="login-email"
                  type="email"
                  autoComplete="username"
                  inputMode="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  required
                  placeholder="prenom.nom@entreprise.com"
                />
              </div>
            </div>

            <div className="login__champ">
              <label htmlFor="login-password">Mot de passe</label>
              <div className="login__saisie">
                <span className="login__icone" aria-hidden="true"><LockIcon size={18} /></span>
                <input
                  id="login-password"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
                <button
                  type="button"
                  className="login__oeil"
                  aria-label={showPassword ? 'Masquer le mot de passe' : 'Afficher le mot de passe'}
                  aria-pressed={showPassword}
                  onClick={() => setShowPassword(!showPassword)}
                >
                  <IconeOeil barre={showPassword} />
                </button>
              </div>
              <MotDePasseOublie />
            </div>

            {error && (
              <div className="login__erreur" role="alert">
                <AlertTriangleIcon size={16} />
                <span>{error}</span>
              </div>
            )}

            <button type="submit" className="login__bouton" disabled={loading}>
              {loading && <span className="login__roue" aria-hidden="true" />}
              {loading ? 'Connexion en cours…' : 'Se connecter'}
            </button>
          </form>

          <p className="login__confiance">
            <ShieldCheckIcon size={16} />
            Connexion sécurisée · Données hébergées sur AWS
          </p>
        </div>

        <p className="login__pied">© {new Date().getFullYear()} IKAN AI</p>
      </main>
    </div>
  );
}
