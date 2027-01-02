# J31 · Remarques des apprenants à l’auteur

- **Bouton « Une remarque ? ».** Sur les pages d’un cours (`/my/learning/…`), dans le lecteur des activités interactives, et dans les examens blancs, y compris pendant l’examen. Le chronomètre continue, la fenêtre le dit. Pas de bouton sur la page d’accueil d’un parcours ni en aperçu.
- **Ce qui est enregistré.** La remarque, son type facultatif, l’apprenant, le cours, l’activité, la version du contenu et l’étape affichée. Le serveur déduit cours, activité et version de l’adresse de la page, après avoir vérifié l’inscription. Un accès expiré permet encore d’écrire.
- **Étape.** Un contenu SCORM 1.2 annonce son étape avec `cmi.core.lesson_location` (200 caractères au plus). Ce texte n’est joint qu’à la remarque : il ne déclenche aucune sauvegarde et ne change pas le résultat. Une valeur seulement numérique est ignorée. En examen, l’étape est le numéro et le titre de la question. Nécessite `training_interactive` 20.0.1.2.10.
- **Auteur.** Champ `learning_author_id` du cours, un contact avec une adresse de courriel. Sans auteur, le courriel va à l’adresse de la société. « Répondre » s’adresse à l’apprenant. Si le courriel échoue, la remarque reste dans Odoo.
- **Suivi.** Apprentissage autonome, Suivi, « Remarques des apprenants » : Nouvelle, À traiter, Traitée, et une note interne. Le texte de l’apprenant ne se modifie pas. L’apprenant ne relit pas ses remarques dans Odoo.

Recette : choisir un auteur sur un cours ; envoyer une remarque depuis la page du cours, une mission à l’exercice 2, puis un examen en cours ; vérifier les trois lignes, leur étape et les courriels reçus ; répondre à l’un d’eux. Avec un compte non inscrit, l’envoi depuis l’adresse du cours est refusé.
