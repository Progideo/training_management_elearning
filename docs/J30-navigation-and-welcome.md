# J30 · Navigation et page d’accueil du parcours

- **Lien direct.** Sous une activité, le lien suivant porte le nom de l’activité et l’ouvre. Une activité interactive démarre ou reprend dans son lecteur, par un envoi `POST` : lire une page ne crée jamais de tentative.
- **Lecteur.** « Suivant » complète « Quitter le module ». Il attend la fin des enregistrements, puis demande au serveur l’adresse de la suite (`/my/learning-interactive/attempt/<id>/next`). Si la suite est verrouillée, un message le dit. Le bouton est mis en valeur quand l’activité est terminée. Nécessite `training_interactive` 20.0.1.2.9.
- **Variantes.** `learning_variant` sur une activité signifie que l’apprenant suit celle-ci ou la précédente. La navigation mène alors à la page du chapitre, puis saute tout le groupe.
- **Sommaire.** Modules du parcours, chapitres, activités, en `<details>` natifs. Sans parcours, les chapitres seuls. Pour un autre module ouvert, seuls les titres des chapitres sont donnés, sans progression.
- **Page d’accueil.** Champs `welcome_*` du parcours, modifiables même après des inscriptions, car ils ne changent ni le contenu ni les obligations. `{prenom}` est remplacé par le premier mot du nom de l’utilisateur. Sans titre, pas de page d’accueil. Elle s’affiche tant que rien n’est commencé, puis reste accessible depuis le sommaire. L’illustration n’est servie qu’à l’apprenant inscrit.
