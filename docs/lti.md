# Activité LTI en autonomie

Le module optionnel training_elearning_lti dépend de training_elearning et du socle training_lti du dépôt Training Management. Voir docs/lti.md dans ce dépôt pour les clés et l’administration. L’adaptateur tutoré et la vente sont facultatifs.

Pour passer de la version 20.0.1.1.0 ou 20.0.1.1.1 au socle partagé, arrêter les écritures, sauvegarder base, fichiers et configuration, puis installer training_lti et mettre à jour training_elearning_lti dans la même opération Odoo. Ne pas désinstaller l’ancien module. Prévoir la réouverture des lancements en attente. Vérifier après migration les liens, plans figés, clés publiques et possibilités de restauration.

Au moment de publier, vérifier les prérequis, les consignes et la solution de repli. Suspendre un outil déjà publié doit empêcher son ouverture sans empêcher l’activation d’une place achetée. Tester une nouvelle inscription puis le retour depuis l’atelier. L’ouverture seule ne valide aucune compétence. Le lecteur SCORM conserve ses restrictions.
