# Mesure de l'analyse des avis — état au 4 décembre 2026

204 avis, moteur à règles actuel (aucune règle modifiée). Pour le détail complet, relancez
`python -m evaluation.analyse_avis.evaluer`. Lisez d'abord les limites du `README.md` : les étiquettes viennent d'une
seule source et n'ont pas encore été validées par l'équipe.

## En une phrase

**Le sentiment est fiable (89 %). La criticité ne l'est pas (55 %)** : elle classe « critique » 42 % de tous les avis,
ce qui noie les vrais cas graves.

| | exactitude | F1 macro |
|---|---|---|
| Sentiment | 89,2 % | 88,2 % |
| Criticité | 55,4 % | 51,6 % |

Ce qui va bien : 25 avis vraiment critiques sur 27 sont bien détectés (rappel 93 %), et le moteur résiste aux fautes
(sentiment juste à 96 %) et aux abréviations (92 %).

## Criticité : la matrice de confusion dit tout

| attendu ↓ / prédit → | faible | moyenne | élevée | critique |
|---|---|---|---|---|
| **faible** (79) | 61 | 14 | 2 | 2 |
| **moyenne** (31) | 2 | 19 | 7 | 3 |
| **élevée** (67) | 3 | 0 | **8** | **56** |
| **critique** (27) | 0 | 0 | 2 | 25 |

86 avis sortent « critique », mais seulement 25 le sont selon le guide (précision 29 %). Pour un manager, cela veut
dire 2 alertes critiques sur 3 qui n'en sont pas.

## Les 6 erreurs typiques

**1. Toute plainte avec une note de 1 ou 2 devient « critique ».** (56 avis)
`compute_criticite` : texte négatif + note ≤ 2 ⇒ critique, sans regarder s'il y a un préjudice. « le vigile laisse les
gens doubler la file » (2/5) est classé au même niveau que « carte avalée par le GAB ».
→ *Question de définition* avant d'être un bug : l'équipe doit trancher ce que « critique » veut dire.

**2. Les mots d'urgence et de préjudice font monter la criticité même quand le client remercie.** (4 avis)
*Corrigé le 5 décembre 2026 pour les deux remerciements nets (A183, A185) : criticité 55,4 % → 56,4 %, sans aucune
régression. A184 et A186 restent surestimés, car leur texte contient aussi un mot négatif (« perdu », « par erreur »).*
« agent très efficace, il a réglé le problème de sécurité de mon compte immédiatement » (4/5, positif) → **critique**.
« remboursement reçu rapidement, bravo » → élevée. Le renfort par mots-clés ignore le sentiment et ne sait pas qu'un
problème est résolu. C'est le défaut le plus net : un remerciement ne devrait jamais déclencher une alerte.

**3. La note masque les discordances qu'on veut justement détecter.** (4 avis sur 10 discordances)
Quand le lexique trouve peu de mots connus, le sentiment est déduit de la note. Résultat : « on m'a débité deux fois,
je veux mon argent » (5/5) → sentiment **positif**, aucune discordance signalée. Idem pour « c'est gâté chez vous »
(5/5) et « personne ne décroche au 1213, c'est fatigant » (5/5).

**4. L'ironie est lue au premier degré.** (5 avis sur 6)
« Bravo, 3h d'attente, vraiment bravo » → positif. Les mots « bravo, super, génial, parfait » l'emportent. La
criticité reste juste ici grâce à la note basse.

**5. Les expressions burkinabè négatives sont inconnues du lexique.**
« gâté », « fatiguer / fatigant », « exagérer », « ça sonne dans le vide », « petit petit ». Elles ne sont rattrapées
que par la note, donc invisibles en cas de discordance (voir 3).

**6. Une note de 3 donne « moyenne » même pour un avis sans rien à signaler.** (12 avis)
« RAS », « ça va », « je suis venu pour un changement de puce » → moyenne. De petites erreurs, mais elles gonflent le
travail à traiter.

Erreurs mineures : formes plurielles absentes (« sympas »), « X mais Y » mal pondéré (« bon accueil, mais la clim ne
marche pas » → négatif, à cause de l'expression « ne marche pas » qui compte triple).

## Décisions à prendre (aucune règle n'a été modifiée)

1. **Définir « critique »** (préjudice ? ou toute plainte notée 1-2 ?). C'est le levier n° 1 : tout le reste en dépend.
2. Faire valider les étiquettes par deux membres de l'équipe sur un échantillon (voir README).
3. Ensuite seulement, par ordre d'impact : neutraliser le renfort urgence/préjudice quand le texte est positif (2) ; ne
   plus laisser la note décider seule du sentiment quand on cherche une discordance (3) ; enrichir le lexique local (5).

Chaque changement de règle devra être remesuré avec ce jeu, en publiant les chiffres avant et après dans la PR.
